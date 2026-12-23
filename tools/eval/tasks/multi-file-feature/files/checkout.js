const { subtotal } = require("./cart");

function receipt(items, code) {
  const sub = subtotal(items);
  const total = sub;
  return {
    subtotal: sub,
    total: total,
    discount: sub - total,
    code: code || "",
  };
}

module.exports = { receipt };
