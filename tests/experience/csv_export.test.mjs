import test from "node:test";
import assert from "node:assert/strict";
import {toCsv} from "../../ui/web/ui.js";

test("csv quotes, neutralises formulas, keeps negative numbers", () => {
  const out = toCsv([{region: "South, East", note: "=HYPERLINK(\"x\")", delta: -4.5}, {region: "West", extra: "@cmd"}]);
  assert.equal(out, 'region,note,delta,extra\r\n"South, East","\'=HYPERLINK(""x"")",-4.5,\r\nWest,,,\'@cmd\r\n');
});

test("array rows get positional headers", () => {
  assert.equal(toCsv([["a", 1]]), "column_1,column_2\r\na,1\r\n");
});
