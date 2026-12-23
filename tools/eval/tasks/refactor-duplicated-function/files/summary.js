function formatMoney(cents, currency = "USD") {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const whole = Math.floor(abs / 100);
  const frac = String(abs % 100).padStart(2, "0");
  return `${sign}${currency} ${whole}.${frac}`;
}

function totalLine(items) {
  const total = items.reduce((sum, item) => sum + item.cents, 0);
  return formatMoney(total);
}

module.exports = { formatMoney, totalLine };
