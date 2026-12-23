function computePrice(units, rate) {
  return Math.round(units * rate * 100) / 100;
}

module.exports = { computePrice };
