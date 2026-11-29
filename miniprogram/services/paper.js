function policy(input = {}) {
  const result = {};
  for (const key of ['fee_bps', 'slippage_bps']) {
    const value = input[key] === undefined || input[key] === '' ? 0 : input[key];
    if (typeof value === 'boolean' || !Number.isFinite(Number(value)) || Number(value) < 0 || Number(value) > 1000)
      throw new Error('费用与单边滑点须在 0 至 1000 基点之间');
    result[key] = Number(value);
  }
  return result;
}
// Same two-sided fills and fees as research_ledger.paper_return; no orders are sent.
function returns(direction, entry, exit, input) {
  const p = policy(input);
  if (![0, 1, -1].includes(direction) || ![entry, exit].every(value => Number.isFinite(value) && value > 0)) throw new Error('纸上收益参数无效');
  if (!direction) return {gross_return_pct: 0, net_return_pct: 0, entry_fill: null, exit_fill: null, cost_pct: 0};
  const slip = p.slippage_bps / 10000, fee = p.fee_bps / 10000;
  const entryFill = entry * (1 + direction * slip), exitFill = exit * (1 - direction * slip);
  const gross = direction * (exit / entry - 1) * 100;
  const net = (direction * (exitFill / entryFill - 1) - fee * (1 + exitFill / entryFill)) * 100;
  return {gross_return_pct: gross, net_return_pct: net, entry_fill: entryFill, exit_fill: exitFill, cost_pct: gross - net};
}
function statistics(rows) {
  const mean = list => list.length ? list.reduce((sum, value) => sum + value, 0) / list.length : null;
  const evaluated = rows.filter(row => row.status === 'evaluated');
  const directional = evaluated.filter(row => typeof row.hit === 'boolean');
  const scores = evaluated.filter(row => typeof row.up_probability === 'number' && Number.isFinite(row.up_probability));
  const calibration = Array.from({length: 10}, (_, index) => {
    const sample = scores.filter(row => Math.min(9, Math.floor(row.up_probability * 10)) === index);
    return {low: index / 10, high: (index + 1) / 10, count: sample.length,
      predicted: mean(sample.map(row => row.up_probability)), actual: mean(sample.map(row => row.actual_pct > 0 ? 1 : 0))};
  });
  return {total: rows.length, pending: rows.filter(row => row.status === 'pending').length, missing: rows.filter(row => row.status === 'missing').length,
    evaluated: directional.length, resolved: evaluated.length, hit_rate: mean(directional.map(row => row.hit ? 100 : 0)),
    trades: directional.filter(row => row.paper).length,
    gross_return_pct: mean(directional.filter(row => row.paper).map(row => row.paper.gross_return_pct)),
    net_return_pct: mean(directional.filter(row => row.paper).map(row => row.paper.net_return_pct)),
    probability_samples: scores.length, brier: mean(scores.map(row => (row.up_probability - (row.actual_pct > 0 ? 1 : 0)) ** 2)),
    baseline_brier: scores.length ? 0.25 : null, calibration};
}
module.exports = {policy, returns, statistics};
