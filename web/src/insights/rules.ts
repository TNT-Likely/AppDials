import type { Ranking } from "../portfolio/types";

interface Pair {
  key: string;
  current: number;
  previous: number;
}

// Require both a meaningful volume difference and a relative move.
// From a zero baseline only the absolute floor applies.
function material(change: number, previous: number) {
  return Math.abs(change) >= 10 && Math.abs(change) * 5 >= previous;
}

function movement(pairs: Pair[], includeOffsets = false) {
  const previous = pairs.reduce((sum, pair) => sum + pair.previous, 0);
  const current = pairs.reduce((sum, pair) => sum + pair.current, 0);
  const net = current - previous;
  const significant = material(net, previous);
  if (!significant && !includeOffsets) return null;

  // Opposing moves can make a share of net change exceed 100%.
  const aligned = significant
    ? pairs.filter(pair => Math.sign(pair.current - pair.previous) === Math.sign(net))
    : pairs.filter(pair => material(pair.current - pair.previous, pair.previous));
  if (!aligned.length) return null;
  const lead = aligned.reduce((best, pair) =>
    Math.abs(pair.current - pair.previous) > Math.abs(best.current - best.previous) ? pair : best);
  return { net, lead, aligned: aligned.length, rest: net - (lead.current - lead.previous) };
}

export function dailyChange(rows: { date: string; value: number | null }[], days: number) {
  const values = new Map<string, number>();
  let end = "";
  for (const row of rows) {
    if (row.value == null || !Number.isFinite(row.value)) continue;
    values.set(row.date, row.value);
    if (row.date > end) end = row.date;
  }
  if (!end) return null;
  const last = Date.parse(end);
  const dateAt = (offset: number) => new Date(last - offset * 86400000).toISOString().slice(0, 10);
  const pairs: Pair[] = [];
  let covered = 0;
  let priorCovered = 0;
  for (let offset = days - 1; offset >= 0; offset--) {
    const key = dateAt(offset);
    const current = values.get(key);
    const previous = values.get(dateAt(offset + days));
    if (current != null) covered++;
    if (previous != null) priorCovered++;
    if (current != null && previous != null) pairs.push({ key, current, previous });
  }
  const change = pairs.length === days ? movement(pairs) : null;
  const reference = change
    ? new Date(Date.parse(change.lead.key) - days * 86400000).toISOString().slice(0, 10)
    : null;
  return { end, covered, priorCovered, change, reference };
}

export function portfolioChange(rank: Ranking, delayed: Set<string>) {
  if (rank.window?.days !== 7) return null;
  const pairs = rank.rows.flatMap(row =>
    row.previous == null || delayed.has(row.key) ? [] :
      [{ key: row.key, current: row.value, previous: row.previous }]);
  if (pairs.length < 2) return null;
  const change = movement(pairs, true);
  if (!change) return null;
  return { ...change, end: rank.window.end, compared: pairs.length, total: rank.rows.length + rank.excluded.length };
}
