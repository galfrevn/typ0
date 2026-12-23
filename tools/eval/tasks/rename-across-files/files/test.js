const assert = require("assert");
const { computePrice } = require("./pricing");

assert.strictEqual(computePrice(2, 1.5), 3);
console.log("test ok");
