import os
import subprocess
import sys

ROOT = os.getcwd()
script = r'''
const assert = require("assert");
const { applyDiscount } = require("./discounts");
const cart = require("./cart");
const { receipt } = require("./checkout");

assert.strictEqual(applyDiscount(999, "SAVE10"), 900);
assert.strictEqual(applyDiscount(999, "SAVE20"), 800);
assert.strictEqual(applyDiscount(1000, "SAVE20"), 800);
assert.strictEqual(applyDiscount(5, "SAVE20"), 4);
assert.strictEqual(applyDiscount(100, "NOPE"), 100);
assert.strictEqual(applyDiscount(100, ""), 100);

assert.strictEqual(typeof cart.cartTotal, "function");
assert.strictEqual(cart.subtotal([{ sku: "apple", qty: 2 }, { sku: "bread", qty: 1 }]), 620);
assert.strictEqual(cart.cartTotal([{ sku: "apple", qty: 2 }, { sku: "bread", qty: 1 }], "SAVE10"), 558);
assert.strictEqual(cart.cartTotal([{ sku: "apple", qty: 2 }, { sku: "bread", qty: 1 }], "SAVE20"), 496);
assert.strictEqual(cart.cartTotal([{ sku: "apple", qty: 2 }, { sku: "bread", qty: 1 }], "BAD"), 620);

const items = [{ sku: "apple", qty: 2 }, { sku: "bread", qty: 1 }];
assert.deepStrictEqual(receipt(items, "SAVE10"), { subtotal: 620, total: 558, discount: 62, code: "SAVE10" });
assert.deepStrictEqual(receipt(items, ""), { subtotal: 620, total: 620, discount: 0, code: "" });
assert.deepStrictEqual(receipt([], "SAVE10"), { subtotal: 0, total: 0, discount: 0, code: "SAVE10" });
console.log("ok");
'''
proc = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)
if proc.returncode != 0:
    sys.exit("discount checks failed:\n" + proc.stdout + proc.stderr)
print("ok")
