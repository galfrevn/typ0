"""Submit one operator-reviewed engineering brief on stdin. Output is untrusted text."""

import http.client
import json
import os
import re
import stat
import sys
from contextlib import closing
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spend

MODEL = "deepseek/deepseek-v4.1-flash-1214"
PROVIDER = "baidu"
CONTEXT = 1048576
OUTPUT = 65536
PRICES = {"prompt": 0.04, "completion": 0.16, "request": 0}
# Reserve the entire context in both directions at the higher rate.
BOUND = CONTEXT * 2 * 160


def call(route, body=None, key=None):
    conn = http.client.HTTPSConnection("openrouter.ai", timeout=480)
    try:
        headers = {"Accept": "application/json"}
        if body is not None:
            headers.update({"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        conn.request("GET" if body is None else "POST", "/api/v1/" + route, body, headers)
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        raw = response.read(2**21 + 1)
        if len(raw) > 2**21:
            raise ValueError("Oversized response")
        return json.loads(raw.decode("utf-8"), parse_float=Decimal)
    finally:
        conn.close()


def quote():
    data = call("models/" + MODEL + "/endpoints")["data"]
    if data["id"] != MODEL:
        raise ValueError("Unexpected model")
    endpoint, = [e for e in data["endpoints"] if e["tag"] == PROVIDER]
    price = endpoint["pricing"]
    if (endpoint["model_id"] != MODEL or endpoint["status"] != 0
            or endpoint["context_length"] != CONTEXT or endpoint["service_tier"] is not None
            or "max_tokens" not in endpoint["supported_parameters"]
            or set(price) - {"prompt", "completion", "input_cache_read", "discount", "request"}
            or Decimal(price.get("request", 0)) != 0):
        raise ValueError("Unverified route")
    for field in ("prompt", "completion", "input_cache_read"):
        limit = PRICES["completion" if field == "completion" else "prompt"]
        if not 0 <= Decimal(price[field]) * 1000000 <= Decimal(str(limit)):
            raise ValueError("Unverified price")
    print(MODEL, PROVIDER, price["prompt"], price["completion"], "USD/token", file=sys.stderr)


def credential(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid()
                or info.st_size > 65536):
            raise PermissionError("Expected a private credential file")
        key, = re.findall(rb'"(sk-or-v1-[a-f0-9]{64})"', stream.read(65537))
        return key.decode("ascii")


_PRIVATE_OCTET = rb"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
_PRIVATE_V4 = re.compile(
    (rb"(?<!\d)(?:10(?:\.%s){3}|172\.(?:1[6-9]|2\d|3[01])(?:\.%s){2}"
     rb"|192\.168(?:\.%s){2}|169\.254(?:\.%s){2})(?!\d)")
    % ((_PRIVATE_OCTET,) * 4)
)
_PRIVATE_V6 = re.compile(rb"(?i)(?<![0-9a-f:])(?:f[cd][0-9a-f]{2}|fe[89ab][0-9a-f]):")
_BEARER = re.compile(rb"(?i)Bearer\s{1,8}[A-Za-z0-9._~+/-]{24,}={0,2}")
_URLUSER = re.compile(
    rb"[A-Za-z][A-Za-z0-9+.-]{0,30}://[^/\s:@?#\[\]${}<>]{0,64}"
    rb"(?::[^/\s@?#\[\]${}<>]{0,64})?@"
)
_TOKEN = re.compile(
    rb"(?<![A-Za-z0-9_-])(?:"
    rb"gh[pousr]_[A-Za-z0-9]{36,}"
    rb"|github_pat_[A-Za-z0-9_]{20,}"
    rb"|xox[baprs]-[0-9A-Za-z-]{10,}"
    rb"|xapp-[0-9A-Za-z-]{10,}"
    rb"|AKIA[0-9A-Z]{16}"
    rb"|ASIA[0-9A-Z]{16}"
    rb")(?![A-Za-z0-9_-])"
)
_HOMEPATH = re.compile(
    rb"(?:/(?:home|Users)/[A-Za-z0-9._-]{1,64}(?![A-Za-z0-9._-])"
    rb"|[A-Za-z]:[\\/]Users[\\/][A-Za-z0-9._-]{1,64}(?![A-Za-z0-9._-]))"
)


def _review_brief(data):
    # Limited preflight for obvious embedded secrets and private addresses.
    if b"\x00" in data:
        raise ValueError("Invalid brief")
    if ((b"." in data and _PRIVATE_V4.search(data))
            or (b":" in data and _PRIVATE_V6.search(data))
            or _BEARER.search(data)
            or (b"://" in data and b"@" in data and _URLUSER.search(data))
            or ((b"g" in data or b"xox" in data or b"xapp" in data
                 or b"AKIA" in data or b"ASIA" in data) and _TOKEN.search(data))
            or ((b"/" in data or b"\\" in data) and _HOMEPATH.search(data))):
        raise ValueError("Invalid brief")


def dispatch(request, path):
    prompt = sys.stdin.buffer.read(65537)
    _review_brief(prompt)
    if not 0 < len(prompt) <= 65536 or b"sk-or-" in prompt or b"PRIVATE KEY" in prompt:
        raise ValueError("Invalid brief")
    body = json.dumps(dict(
        model=MODEL, max_tokens=OUTPUT, stream=False, reasoning={"effort": "low", "exclude": True},
        provider=dict(only=[PROVIDER], allow_fallbacks=False, max_price=PRICES,
                      require_parameters=True, data_collection="deny"),
        messages=[{"role": "user", "content": prompt.decode("utf-8")}],
    )).encode()
    quote()
    key = credential(path)
    with closing(spend.connect(spend.location())) as db:
        spend.reserve(db, request, "development", PROVIDER, MODEL, BOUND)
        result = call("chat/completions", body, key)
        usage = result["usage"]
        amount = usage["cost"]
        if (result["model"] != MODEL or result["provider"].lower() != PROVIDER
                or type(amount) not in (Decimal, int) or not Decimal(amount).is_finite()
                or amount < 0 or not usage["prompt_tokens"] or not usage["completion_tokens"]
                or not result["id"].startswith("gen-")):
            raise ValueError("Unverified receipt")
        charge = int((Decimal(amount) * spend.USD).to_integral_value(rounding=ROUND_CEILING))
        spend.settle(db, request, result["id"], charge)
        print(request, charge, "nanodollars", file=sys.stderr)
    choice, = result["choices"]
    if choice["finish_reason"] != "stop":
        raise RuntimeError("Incomplete output")
    sys.stdout.write(choice["message"]["content"])


if __name__ == "__main__":
    try:
        if len(sys.argv) != 3:
            sys.exit("Usage: dispatch.py REQUEST_ID PRIVATE_FILE < reviewed-brief")
        dispatch(*sys.argv[1:])
    except Exception as error:
        # Do not emit request headers, response bodies or arbitrary exception text.
        reason = str(error) if type(error) is RuntimeError else type(error).__name__
        sys.exit(f"Dispatch failed ({reason}). Inspect the ledger before any retry.")
