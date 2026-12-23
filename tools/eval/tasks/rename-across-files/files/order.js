const { computePrice } = require("./pricing");

function total(order) {
  return computePrice(order.units, order.rate) + (order.shipping || 0);
}

module.exports = { total };
