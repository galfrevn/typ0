const { total } = require("./order");
const { computePrice } = require("./pricing");

function line(order) {
  return `${computePrice(order.units, order.rate).toFixed(2)} -> ${total(order).toFixed(2)}`;
}

module.exports = { line };
