const valid = (v) => typeof v === "string" && /^(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}$/.test(v);

function compare(a, b) {
  const x = a.split(".").map(Number);
  const y = b.split(".").map(Number);
  return x[0] - y[0] || x[1] - y[1] || x[2] - y[2];
}

function choose(preferred, installed) {
  const versions = Object.keys(installed).filter(valid).sort(compare);
  return (valid(preferred) && versions.find((v) => compare(v, preferred) >= 0)) || versions.at(-1);
}

module.exports = { valid, compare, choose };
