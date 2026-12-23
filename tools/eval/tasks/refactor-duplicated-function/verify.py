import os
import re
import subprocess
import sys

ROOT = os.getcwd()
money = os.path.join(ROOT, "money.js")
if not os.path.isfile(money):
    sys.exit("money.js is missing")

pattern = re.compile(r"(?:function\s+formatMoney\b|(?:const|let|var)\s+formatMoney\s*=)")
definitions = []
for name in sorted(os.listdir(ROOT)):
    if not name.endswith(".js"):
        continue
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        if pattern.search(handle.read()):
            definitions.append(name)
if definitions != ["money.js"]:
    sys.exit(f"formatMoney should be defined only in money.js, found in {definitions}")

script = r'''
const assert = require("assert");
const money = require("./money");
const invoice = require("./invoice");
const summary = require("./summary");
assert.strictEqual(money.formatMoney(-5, "EUR"), "-EUR 0.05");
assert.strictEqual(invoice.formatMoney(1234), "USD 12.34");
assert.strictEqual(summary.formatMoney(5), "USD 0.05");
assert.strictEqual(invoice.invoiceLine({ name: "A", cents: 999 }), "A: USD 9.99");
assert.strictEqual(summary.totalLine([{ cents: 100 }, { cents: 250 }]), "USD 3.50");
console.log("ok");
'''
proc = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)
if proc.returncode != 0:
    sys.exit("behavior checks failed:\n" + proc.stdout + proc.stderr)
print("ok")
