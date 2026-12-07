import test from "node:test";
import assert from "node:assert/strict";
import {answerSnapshot, answerChange} from "../../ui/web/ui.js";

const turn = (rows, extra = {}) => ({result: {rows, sql: "SELECT region, SUM(net_amount) AS net FROM curated.order_facts GROUP BY region", source_run_id: "run-1", sources: ["curated.order_facts"], ...extra.result}, ...extra.turn});
const base = turn([{region: "North", net: 100}, {region: "South", net: 50}]);

test("unchanged answer reports no change", () => {
  assert.equal(answerChange(answerSnapshot(base), base).changed, false);
});

test("new values under the same definition and query are attributed to data", () => {
  const change = answerChange(answerSnapshot(base), turn([{region: "North", net: 120}, {region: "South", net: 50}]));
  assert.deepEqual(change.deltas, [{key: "North", measure: "net", before: 100, after: 120, change: 20}]);
  assert.deepEqual(change.reasons.map(r => r.kind), ["data"]);
});

test("a release change is attributed to the definition, rows added and removed are listed", () => {
  const before = answerSnapshot(turn(base.result.rows, {turn: {release: {revision: "r1"}}}));
  const change = answerChange(before, turn([{region: "North", net: 90}, {region: "West", net: 5}], {turn: {release: {revision: "r2"}}}));
  assert.equal(change.reasons[0].text, "Metric definition changed: reviewed release r1 → r2.");
  assert.deepEqual([change.added, change.removed], [["West"], ["South"]]);
});

test("fewer sources means access changed; glossary versions are compared", () => {
  const before = answerSnapshot(turn(base.result.rows, {turn: {definitions_used: [{term: "net sales", version: 1}]}}));
  const change = answerChange(before, turn(base.result.rows, {result: {sources: []}, turn: {definitions_used: [{term: "net sales", version: 2}]}}));
  assert.deepEqual(change.reasons.map(r => r.kind), ["definition", "access"]);
});
