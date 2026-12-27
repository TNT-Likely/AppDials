// Node 22.18+ · node --test web/src/insights/rules.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { dailyChange, portfolioChange } from "./rules.ts";

function series(values) {
  return values.map((value, index) => ({
    date: new Date(Date.UTC(2026, 11, 25 + index)).toISOString().slice(0, 10), value,
  }));
}

test("align calendar days across years and retain real zeros", () => {
  const rows = series([10, 10, 10, 10, 10, 10, 10, 0, 0, 15, 10, 10, 10, 10]);
  const result = dailyChange(rows.reverse(), 7);
  assert.equal(result.change.net, -15);
  assert.equal(result.change.aligned, 2);
  assert.equal(result.change.lead.key, "2027-01-01");
  assert.equal(result.reference, "2026-12-25");
});

test("a gap in either period suspends comparison even with older history", () => {
  const rows = series([...Array(31).fill(10), ...Array(30).fill(30)]);
  rows[2].value = null;
  rows.splice(40, 1);
  const result = dailyChange(rows, 30);
  assert.equal(result.covered, 29);
  assert.equal(result.priorCovered, 29);
  assert.equal(result.change, null);
  assert.equal(dailyChange([], 7), null);
});

test("suppress small changes, admit absolute growth from zero and the exact threshold", () => {
  const compare = (before, after) => dailyChange(series([
    ...Array(89).fill(0), before, ...Array(89).fill(0), after,
  ]), 90).change;
  assert.equal(compare(0, 9), null);
  assert.equal(compare(0, 10).net, 10);
  assert.equal(compare(100, 119), null);
  assert.equal(compare(100, 120).net, 20);
});

test("portfolio uses only comparable pairs and preserves offsetting moves", () => {
  const ranking = {
    window: { days: 7, end: "2026-12-20" },
    rows: [
      { key: "a", value: 160, previous: 100 },
      { key: "b", value: 40, previous: 100 },
      { key: "new", value: 500, previous: null },
      { key: "late", value: 700, previous: 50 },
    ],
    excluded: [{ key: "gap" }],
  };
  const result = portfolioChange(ranking, new Set(["late"]));
  assert.equal(result.compared, 2);
  assert.equal(result.total, 5);
  assert.equal(result.net, 0);
  assert.equal(result.lead.key, "a");
  assert.equal(result.rest, -60);
  assert.equal(portfolioChange(ranking, new Set(["late", "a"])), null);
  assert.equal(portfolioChange({ ...ranking, window: null }, new Set()), null);
});
