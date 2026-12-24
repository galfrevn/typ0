#!/usr/bin/env python3
"""Actual CLI device-login/cache/inference/refresh/logout with a local fake issuer.

Requires a fixture-only binary compiled with -DTYP0_AUTH_TEST_ISSUER.
Production binaries ignore TYP0_TEST_AUTH_ISSUER. Never use real credentials here.
Pass --manual to approve the fake code in the connected browser instead of urllib.
"""
import argparse
import base64
import hashlib
import json
import os
import secrets
import stat
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from provider_e2e import responses_text_sse
from connect_cli_e2e import LoginTerminal

CODE = "FIXTURE-1234"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
ACCOUNT = "fixture-account"
CLIENT = "app_EMoamEEZ73f0CkXaXp7hrann"
ANSWER = "FIXTURE_CODEX_INFERENCE_OK"


class Fixture:
    def __init__(self, mode="normal"):
        self.mode = mode
        self.exchange_started = threading.Event()
        self.release_exchange = threading.Event()
        self.approved = False
        self.csrf = secrets.token_urlsafe(24)
        self.errors = []
        self.model_lists = 0
        self.pending = self.exchanges = self.refreshes = self.inferences = 0
        self.access = "fixture-access-token-1"
        self.refresh = "fixture-refresh-token-1"
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def send(self, status, data, content_type="application/json"):
                body = data.encode() if isinstance(data, str) else json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.startswith("/v1/models"):
                    outer.model_lists += 1
                    assert self.headers.get("Accept") == "application/json"
                    assert self.headers.get("Authorization") == "Bearer " + outer.access
                    assert self.headers.get("ChatGPT-Account-Id") == ACCOUNT
                    self.send(200, {"models": [
                        {"slug": "fixture-codex-model", "display_name": "Account model", "visibility": "list"},
                        {"slug": "hidden-model", "display_name": "Hidden", "visibility": "hide"}]})
                    return
                if self.path != "/codex/device":
                    self.send(404, {})
                    return
                self.send(200, f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>typ0 OAuth test fixture</title>
<h1>Approve synthetic device login</h1>
<p>This local fixture cannot sign in to OpenAI. Use only the fake code printed by the test CLI.</p>
<form action="/approve" method="post">
<input type="hidden" name="csrf" value="{outer.csrf}">
<label for="code">Fake device code (required)</label>
<input id="code" name="code" type="text" required autocomplete="one-time-code"
autocorrect="off" autocapitalize="none" spellcheck="false">
<button type="submit">Approve fake login</button></form></html>""",
                          "text/html; charset=utf-8")

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
                try:
                    body = json.loads(raw) if "application/json" in self.headers.get(
                        "Content-Type", "") else {
                            k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}
                    if self.path == "/approve":
                        assert body.get("csrf") == outer.csrf and body.get("code") == CODE
                        outer.approved = True
                        self.send(200, "<!doctype html><html lang=en><title>Approved</title>"
                                  "<h1>Fake login approved</h1><p>Return to the CLI.</p></html>",
                                  "text/html; charset=utf-8")
                    elif self.path == "/api/accounts/deviceauth/usercode":
                        assert body == {"client_id": CLIENT}
                        self.send(200, {"device_auth_id": "fixture-device-id",
                                       "user_code": CODE, "interval": "1"})
                    elif self.path == "/api/accounts/deviceauth/token":
                        assert body == {"device_auth_id": "fixture-device-id", "user_code": CODE}
                        if outer.mode == "denied":
                            self.send(403, {"error": "access_denied"})
                        elif outer.mode == "expired":
                            self.send(400, {"error": "expired_token"})
                        elif not outer.approved:
                            outer.pending += 1
                            self.send(403, {"error": "authorization_pending"})
                        else:
                            self.send(200, {"authorization_code": "fixture-authorization-code",
                                           "code_verifier": VERIFIER, "code_challenge": CHALLENGE})
                    elif self.path == "/oauth/token":
                        assert body.get("client_id") == CLIENT
                        if body.get("grant_type") == "authorization_code":
                            assert body.get("code") == "fixture-authorization-code"
                            assert body.get("code_verifier") == VERIFIER
                            assert body.get("redirect_uri") == outer.base + "/deviceauth/callback"
                            outer.exchanges += 1
                            if outer.mode == "slow-exchange":
                                outer.exchange_started.set()
                                outer.release_exchange.wait(10)
                        elif body.get("grant_type") == "refresh_token":
                            assert body.get("refresh_token") == outer.refresh
                            outer.refreshes += 1
                            outer.access = "fixture-access-token-2"
                            outer.refresh = "fixture-refresh-token-2"
                        else:
                            raise AssertionError("unsupported grant")
                        self.send(200, {"access_token": outer.access,
                                       "refresh_token": outer.refresh,
                                       "account_id": ACCOUNT, "expires_in": 3600})
                    elif self.path == "/v1/responses":
                        assert self.headers.get("Authorization") == "Bearer " + outer.access
                        assert self.headers.get("ChatGPT-Account-Id") == ACCOUNT
                        assert body["stream"] is True and body["store"] is False
                        assert body.get("instructions") and body.get("input")
                        assert "providerOptions" not in body
                        outer.inferences += 1
                        self.send(200, responses_text_sse(ANSWER), "text/event-stream")
                    else:
                        raise AssertionError("unexpected route: " + self.path)
                except Exception as error:
                    outer.errors.append(repr(error) + " at " + self.path)
                    self.send(400, {"error": {"message": "fixture assertion failed"}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = "http://127.0.0.1:%d" % self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.release_exchange.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True)
    parser.add_argument("--manual", action="store_true")
    args = parser.parse_args()
    binary = os.path.abspath(args.binary)
    tmp_root = "/tmp/opencode" if os.path.isdir("/tmp/opencode") else None
    with tempfile.TemporaryDirectory(prefix="typ0-oauth-", dir=tmp_root) as root, Fixture() as fixture:
        home, work = os.path.join(root, "home"), os.path.join(root, "work")
        os.mkdir(home, 0o700)
        os.mkdir(work, 0o700)
        env = {"HOME": home, "PWD": work, "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
               "TERM": "xterm-256color", "LANG": "C.UTF-8", "TYP0_PROVIDER": "codex",
               "TYP0_TEST_AUTH_ISSUER": fixture.base, "TYP0_BASE_URL": fixture.base + "/v1",
               "TYP0_MODEL": "fixture-codex-model"}

        def run(*command):
            return subprocess.run([binary, *command], env=env, cwd=work,
                                  text=True, capture_output=True, timeout=45)

        def check_answer():
            result = run("ask", "--json", "say hello")
            assert result.returncode == 0, (result.stdout, result.stderr)
            answer = json.loads(result.stdout)
            assert answer["ok"] is True and ANSWER in answer["final_output"], answer

        before = run("ask", "hello")
        assert before.returncode != 0 and fixture.inferences == 0
        login = LoginTerminal(['codex'], home, env=env, binary=binary)
        try:
            login.until(CODE.encode())
            assert (fixture.base + "/codex/device").encode() in login.output
            print(json.dumps({"verification_url": fixture.base + "/codex/device",
                              "fake_code": CODE, "manual": args.manual}), flush=True)
            if not args.manual:
                data = urllib.parse.urlencode({"csrf": fixture.csrf, "code": CODE}).encode()
                with urllib.request.urlopen(fixture.base + "/approve", data=data) as response:
                    assert response.status == 200
            login.until(b"Choose model", timeout=180 if args.manual else 30)
            login.send(b"\r")
            assert login.finish() == 0, bytes(login.output)
        finally:
            login.close()
        cache = os.path.join(home, ".typ0", "codex-auth.json")
        assert stat.S_IMODE(os.stat(cache).st_mode) == 0o600
        check_answer()
        with open(cache, encoding="utf-8") as file:
            credentials = json.load(file)
        credentials["expires_at"] = 1
        with open(cache, "w", encoding="utf-8") as file:
            json.dump(credentials, file)
        check_answer()
        with open(cache, encoding="utf-8") as file:
            assert json.load(file)["tokens"]["refresh_token"] == "fixture-refresh-token-2"
        assert run("logout", "codex").returncode == 0
        assert not os.path.exists(cache)
        assert run("ask", "hello").returncode != 0
        assert fixture.exchanges == 1 and fixture.refreshes == 1 and fixture.inferences == 2
        assert not fixture.errors, fixture.errors
        print("PASS native CLI login -> private cache -> Codex inference -> refresh rotation -> logout",
              flush=True)
        print(json.dumps({"exchanges": fixture.exchanges, "refreshes": fixture.refreshes,
                          "inferences": fixture.inferences, "pending_polls": fixture.pending}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
