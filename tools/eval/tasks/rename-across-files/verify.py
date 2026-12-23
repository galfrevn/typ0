import os
import subprocess
import sys

ROOT = os.getcwd()
for name in sorted(os.listdir(ROOT)):
    if not name.endswith(".js"):
        continue
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        if "computePrice" in handle.read():
            sys.exit(f"{name} still mentions computePrice")

script = r'''
const assert = require("assert");
const pricing = require("./pricing");
const order = require("./order");
const report = require("./report");
assert.strictEqual(typeof pricing.calculateTotal, "function");
assert.strictEqual("computePrice" in pricing, false);
assert.strictEqual(pricing.calculateTotal(3, 2.5), 7.5);
assert.strictEqual(order.total({ units: 2, rate: 1.25, shipping: 1 }), 3.5);
assert.strictEqual(report.line({ units: 4, rate: 3, shipping: 0 }), "12.00 -> 12.00");
console.log("ok");
'''
proc = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)
if proc.returncode != 0:
    sys.exit("module checks failed:\n" + proc.stdout + proc.stderr)

proc = subprocess.run(["node", "test.js"], cwd=ROOT, capture_output=True, text=True)
if proc.returncode != 0:
    sys.exit("test.js failed:\n" + proc.stdout + proc.stderr)
print("ok")
