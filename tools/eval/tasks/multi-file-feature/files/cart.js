const { CATALOG } = require("./products");

function subtotal(items) {
  let total = 0;
  for (const item of items) {
    const price = CATALOG[item.sku];
    if (price === undefined) throw new Error(`unknown sku: ${item.sku}`);
    total += price * item.qty;
  }
  return total;
}

module.exports = { subtotal };
