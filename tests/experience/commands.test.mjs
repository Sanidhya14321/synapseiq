import test from "node:test";
import assert from "node:assert/strict";
import {parseCommand} from "../../ui/web/commands.js";

const kind = q => parseCommand(q)?.kind ?? null;

test("explicit workspace commands are recognised in natural and slash forms", () => {
  for (const [q, k] of [["help", "help"], ["What can you do?", "help"], ["/knowledge", "knowledge"],
    ["What do you know about this workspace?", "knowledge"], ["show the glossary", "knowledge"],
    ["show approvals", "approvals"], ["What's pending?", "approvals"], ["what's protected", "protected"],
    ["what can I see", "access"], ["who has access", "members"], ["export as csv", "export"],
    ["Download this as CSV", "export"], ["please save this as a tool", "save-tool"], ["pin this", "pin"],
    ["summarize this chat", "summarize"], ["download conversation", "download-conversation"],
    ["new conversation", "new"], ["show my conversations", "conversations"], ["show jobs", "jobs"],
    ["create a token for Claude", "token"], ["go to evaluation", "go"], ["go to knowledge", "go"], ["open the data catalog page", "go"]]) {
    assert.equal(kind(q), k, q);
  }
});

test("dataset building and ML preparation", () => {
  for (const [q, k] of [["Combine customer from Chinook with population from World Bank", "dataset"],
    ["merge invoices from store A and store B into one table", "dataset"], ["create a new dataset from customer and invoice", "dataset"],
    ["Prepare this dataset for ML predicting lifetime value", "prepare"], ["preprocess the whole database", "prepare"],
    ["clean the data for a machine learning model", "prepare"], ["upload a csv", "upload"], ["show my datasets", "datasets"],
    ["download the table as csv", "download-table"], ["go to datasets", "go"]]) {
    assert.equal(kind(q), k, q);
  }
  assert.equal(parseCommand("combine customer from Chinook with population").text, "combine customer from Chinook with population");
  for (const q of ["Total revenue by country and genre", "How many customers joined in 2024", "show customers from Brazil"]) assert.equal(kind(q), null, q);
});

test("arguments: invite role, schedule cadence, style, page", () => {
  assert.deepEqual(parseCommand("Invite leo@chinook.example as an owner"), {kind: "invite", email: "leo@chinook.example", role: "owner", confirm: true});
  assert.equal(parseCommand("invite a@b.co").role, "analyst");
  assert.equal(parseCommand("schedule this daily").cadence, "daily");
  assert.equal(parseCommand("answer as table").style, "table");
  assert.equal(parseCommand("answer in sentences").style, "text");
  assert.equal(parseCommand("take me to integrations").page, "integrations");
});

test("data questions are never captured", () => {
  for (const q of ["Show revenue by country", "show orders pending approval by region", "Total payouts by artist",
    "How many customers per country", "Show the email addresses of customers in Brazil", "Delete all invoices from 2021",
    "open invoices by month", "export revenue by year", "/tool run_readonly_sql {}"]) {
    assert.equal(kind(q), null, q);
  }
  assert.equal(kind("/frobnicate"), "unknown");
});
