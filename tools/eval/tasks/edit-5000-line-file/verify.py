import os
import subprocess
import sys

ROOT = os.getcwd()
path = os.path.join(ROOT, "catalog.js")
with open(path, encoding="utf-8") as handle:
    lines = handle.read().splitlines()
if len(lines) != 5000:
    sys.exit(f"catalog.js has {len(lines)} lines, want 5000")

script = r'''
const assert = require("assert");
const prices = require("./catalog.js");
assert.strictEqual(Object.keys(prices).length, 4998);
for (let i = 1; i <= 4998; i++) {
  const sku = "SKU" + String(i).padStart(4, "0");
  const want = i === 4321 ? 987 : ((i * 37) % 500) + 10;
  assert.strictEqual(prices[sku], want, sku);
}
console.log("ok");
'''
proc = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)
if proc.returncode != 0:
    sys.exit("catalog checks failed:\n" + proc.stdout + proc.stderr)
print("ok")
