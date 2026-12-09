import test from "node:test";
import assert from "node:assert/strict";
import {narrate, summarize, toMarkdown, shape} from "../../ui/web/narrate.js";

const turn = rows => ({status: "success", result: {rows}});

test("ranked categories name the top, the runners-up, the lowest and the share", () => {
  const text = narrate(turn([{billing_country: "USA", revenue: 523.06}, {billing_country: "Canada", revenue: 303.96},
    {billing_country: "France", revenue: 195.1}, {billing_country: "Brazil", revenue: 190.1}]));
  assert.match(text, /^USA has the highest revenue at 523\.06, followed by Canada \(303\.96\) and France \(195\.10\)\./);
  assert.match(text, /lowest is Brazil at 190\.10/);
  assert.match(text, /USA accounts for 43% of the total/);
  assert.match(text, /add up to 1,212\.22/);
});

test("a time series reads as a trend with peak and change", () => {
  const text = narrate(turn([{invoice_date_year: "2021-01-01", revenue: 449.46}, {invoice_date_year: "2022-01-01", revenue: 481.45},
    {invoice_date_year: "2025-01-01", revenue: 450.58}]));
  assert.match(text, /^From 2021 to 2025, revenue went from 449\.46 to 450\.58 \(up 0\.2%\)\. The highest was 2022 at 481\.45/);
});

test("a single number, empty results, rate metrics are not summed", () => {
  assert.equal(narrate(turn([{average_invoice_total: 5.6519}])), "The average invoice total is 5.65.");
  assert.equal(narrate(turn([])), "No rows matched this question with your access.");
  assert.doesNotMatch(narrate(turn([{region: "N", return_rate: 0.1}, {region: "S", return_rate: 0.3}])), /add up/);
});

test("id plus title rows keep the id as a label", () => {
  const rows = [{support_rep_id: 3, title: "Agent", revenue: 833.04}, {support_rep_id: 4, title: "Agent", revenue: 775.4}];
  assert.match(narrate(turn(rows)), /Agent/);
  assert.deepEqual(shape([{support_rep_id: 3, revenue: 8}, {support_rep_id: 4, revenue: 7}]),
    {keys: ["support_rep_id", "revenue"], labels: ["support_rep_id"], metrics: ["revenue"]});
});

test("summary counts answered, declined and pending turns; markdown escapes pipes", () => {
  const turns = [{question: "Revenue by country", turn: turn([{c: "A|B", revenue: 2}, {c: "C", revenue: 1}])},
    {question: "Delete all invoices", turn: {status: "clarification", answer: "SynapseIQ only reads data: no. More."}},
    {question: "Retrain", turn: {status: "approval_required"}}];
  const s = summarize(turns);
  assert.equal(s.headline, "3 questions asked, 1 answered, 2 need attention.");
  assert.match(s.findings[0].text, /^A\|B has the highest revenue/);
  assert.match(toMarkdown(turns), /\| A\\\|B \| 2 \|/);
});

test("identifier columns are labels, not the measure", () => {
  const text = narrate({result:{rows:[{employee_id:3,title:"Agent",revenue:833.04},{employee_id:4,title:"Agent",revenue:775.4}]}});
  assert.match(text, /^Agent #3 has the highest revenue at 833.04/);
});
