# Claude Code prompt for SynapseIQ context, end-to-end verification, and scoring

You are auditing the SynapseIQ repository after implementing or receiving an implementation of [SYNAPSEIQ_CLAUDE_BUILD_BRIEF.md](SYNAPSEIQ_CLAUDE_BUILD_BRIEF.md). Run the verification yourself, fix reproducible in-scope defects when safe, and deliver a score backed by new receipts. A planning reply, a list of commands for the user to run, or a rating based on the README alone does not complete this task.

## 1. Context to carry forward

SynapseIQ provides governed analytics and model operations through a web workspace and Ask Synapse. Microsoft Azure Synapse is a data and compute platform. **2nd Brain Labs Synapse CLI** generates the connector that normal Ask Synapse uses to discover and execute backend tools. These are two different parts of the project.

- The supplied event score was **68/100, #39**, with **24/25 originality and practical value**, **28/30 technical execution**, **16/20 demo and clarity**, and **0/25 sponsor integration**. The event score applied to the submitted snapshot.
- Commit `4118a3f` put the **2nd Brain Labs-generated MCP connector in the default Ask Synapse path**. GitHub CI passed for that commit. A normal Ask run traced generated discovery and execution to the answer's correlation ID, showed different retail and South analyst results, and showed a pipeline request stopping for approval. Reproduce these claims against the actual checkout. [Commit](https://github.com/Sanidhya14321/synapseiq/commit/4118a3fa9331b15a8e312693d807c9ea43c1a1de) · [Historical CI](https://github.com/Sanidhya14321/synapseiq/actions/runs/47621052366)
- In an earlier review of the 59 submitted rows, **Rehearsal scored 95**, **Shortage Bridge 94**, and **Barnaby 92**. Those were reviewer estimates based on accessible source, decks and sampled demos. Rehearsal made its private trial and approval boundary clear. Shortage Bridge tied actual generated calls to an independent SQL oracle and a no-key replay. Barnaby made a dynamic workflow easy to follow. Competitor benchmark counts are team-reported and use different tasks. [Submission roster](https://docs.google.com/spreadsheets/d/1T8fk1kASiCfYSI44Mz1RvxTnHwIYpGeQ5t-WxuotzFk/edit?gid=54449153#gid=54449153)
- Our proposed improvement is a **pre-publication rehearsal and release gate for an analytics definition**. A plausible incorrect net revenue definition should fail independent verification before it changes an analyst's results. An approved corrected revision should go live through the normal product and sponsor path. Two roles must get the right scoped answers, and rollback must restore a known prior state. Read the build brief for the feature contract and precise acceptance cases.
- The prior forecast was **97/100** if the full build met the release gates, with **96+** as the target. This assignment must produce a new measured score. Treat 97 as a forecast and the public rankings as context. The period in which judges accept updates and actual placement are determined by the organizers.
- Historical fixture runs recorded **96/96** executions across automatic, typed and SQL modes, **24/24** alternate comparisons, **20/20** policy requests blocked, and **8/8** approval cases covered. These are comparison baselines, with different denominators. They do not transfer to a future commit or to live Azure without rerunning the matching checks.

## 2. Identify exactly what is under test

Read `CLAUDE.md`, any applicable `AGENTS.md`, the build brief, `Makefile`, service contracts, `docs/configuration.md`, `docs/deployment.md`, and the current demo/runbooks. Record the commit, dirty paths, tool and runtime versions, active profiles, enabled providers, and whether each run includes uncommitted changes. Preserve existing edits. Use private, fresh state and unique ports for test runs. If you fix implementation during the audit, identify the initial and final revisions or working-tree digests and rerun the affected tests plus the final gates.

Create a coverage inventory from the current README claims, active UI affordances, API/CLI contracts, integrations, and the build brief. Map each feature to its normal entry point, required role, actual provider, data origin, test IDs, and evidence. Mark features missing from the checkout as missing. A Python module, disabled control, mock call, or generated artifact on disk is not a functioning normal product path. Do not silently omit features that require a tenant, a key, a supported operating system, or deployment.

Look for work already in progress. Reuse the release oracle, suite, fixture builder, judge runner and receipt checker that exist. Avoid rewriting planned work during verification. Where a feature is incomplete, distinguish small repairable defects from unfinished implementation. In-scope local repairs are authorized by this prompt. External publication, production writes, paid resource creation, and sending notifications to real recipients need separate authorization.

## 3. What “real data locally” means

Keep **application runtime**, **data origin**, and **provider implementation** as three separate fields in every result. Use the highest available proof level for each feature and preserve the lower-level evidence.

| Run | What to execute | What the evidence supports |
| --- | --- | --- |
| **A · Local with bundled synthetic data** | Real browser, HTTP, MCP, policy, journal, SQLite query execution and Curator processes. The default launcher uses fixture identities, a deterministic planner, synthetic rows and simulated scoring/jobs. | Reproducible end-to-end behavior for the local fixture profile. A real SQLite query across these processes is genuine execution. The data and designated provider implementations are fixtures. |
| **B · Local with authorized real records** | The same installed local services, backed by an approved, locally staged extract of genuine order and refund records. Run ordinary Ask from two roles against that input and verify calculations from the raw extract. | Evidence that local query paths and tested policies handle actual record values. Fixture identities or a stub model in this run still count as fixture implementations. |
| **C · Live sandbox** | Use an explicitly authorized non-production Azure/Entra workspace and the actual providers. Start with the existing read-only probe, then separately run only approved synthetic mutation exercises. | Provider-level evidence for the exact workspace, identity, datasets and operations observed. A live Azure service can hold synthetic data. Real cloud infrastructure and real business records are separate claims. |

### Run B · Authorized real records on the local stack

Use real input only when the user has supplied or authorized it for local testing, or has explicitly permitted a suitable licensed public dataset. The assignment includes no private source by default. If none is available, complete A, record B as blocked, and report the smallest useful input request. Do not label generated data, example CSVs, or fixture rows as genuine records.

**Input to request when needed:** a local path to an approved read-only extract, its origin and data-use scope, and a field mapping for order ID, region or scope key, order timestamp, order amount, refund event ID, refund order ID, refund timestamp and refund amount. Request currency and timezone rules as needed. Include only a bounded, de-identified subset. A stable pseudonymous order key is sufficient. A separate file for customers is necessary only when a specific authorized test requires customer attributes.

1. Stage the extract outside Git, in a temporary or ignored private location. Keep it out of model prompts, browser screenshots, CI uploads, generated MCP input scanning and judge artifacts. Use the in-process deterministic local planner for the sensitive-data run. Report source classification, input digest, schema mapping, period, row counts and validation summaries. Use an independent scoped SQL reference in a local SQLite database, Postgres sandbox, or other approved SQL engine. Do not emit unsanitized expected or observed record values. The user-facing report should contain only approved aggregates or pass/fail comparisons.
2. Validate the mapping before running. Check keys and joins, one currency or an approved conversion rule, timestamp boundaries, multiple refunds for one order, missing refunds, duplicates, and unexpected scope values. Follow the source's actual business semantics. A cancellation, chargeback or adjustment only counts as a refund when the input definition says so. Preserve counts through conversion and explicitly reject or document any excluded rows.
3. Inspect the current fixture adapter before selecting an import path. At the time this prompt was authored, `backend/adapters.py` read an optional JSON catalog at `SYNAPSEIQ_FIXTURE_CATALOG`; it did **not** treat arbitrary CSV as a catalog. An approved real extract can be normalized into the existing typed catalog/seed format with the production and oracle calculations kept independent. If necessary, implement a narrow local-only converter using that schema. Keep known catalog names and required relationship columns. Use a fresh fixture database and an exact opt-in path. Refuse to load an unrecognized format or an empty normalized input.
4. Important launcher detail: the checked-in `automation/dev.py --exec` enters an isolated mode that clears `SYNAPSEIQ_FIXTURE_CATALOG` and `EVAL_SUITE_PATH`. That isolation protects bundled benchmarks. Use an existing, explicitly supported custom-data harness if present. Otherwise use a **separate loopback launcher invocation without `--exec`** against fresh state and run the dataset-specific checker from a separate process with matching URLs, or implement a similarly explicit isolated custom-data entry point. Check the effective child inputs and observable dataset fingerprint. Merely exporting a variable before the bundled acceptance command does not prove ingestion.
5. Independently build the expected query cases for this dataset and run normal authenticated Ask under at least a broader authorized test role and a role restricted to one valid scope in the extract. Compare exact permitted results, including net cents, refund grain, correct source revision and absence of cross-scope rows. Change one approved record in a second temporary copy or select a second immutable version, re-run, and show a correctly changed value and a new input digest. Never write back to the original extract. This sensitivity control catches a fixture fallback, stale data and hard-coded answers.
6. For the protected release, use the same read or rehearsal workflow with changes applied only to disposable local state. If the real extract cannot support the release schema or roles, continue verified queries and mark the release feature as fixture-proven only. Use synthetic inputs for mutating jobs, approval sends, demonstration exports, and any test that would otherwise disclose sensitive data.

### Run C · Live providers only in an authorized sandbox

Use the repo's operator documentation after confirming the target workspace, identities, read scope, approved write scope, and expected cloud cost. Supply only token-file paths to the tooling. The known live variables include `LIVE_WORKSPACE_ID`, the relevant backend/chat/Curator URLs, and delegated token files. Verify each deployment/provider is actually used by observing output and a request trace.

- `make live-check` is the current preflight and basic readiness probe. A healthy endpoint and populated tool manifest do not prove live query correctness or that a pipeline completed.
- The current integrated command is `.venv/curator/bin/python -m tests.e2e.live_verify --exercise /path/to/reviewed-exercise.json --policy --output /approved/private/path/live-evidence.json`. It can **mutate** its workspace by uploading a test blob, starting jobs and publishing or rolling back a view. Run it only against the explicitly authorized synthetic sandbox with `LIVE_ALLOW_SYNTHETIC_MUTATIONS` equal to that exact workspace and a reviewed exercise manifest. Do not set that switch simply to get a test to pass.
- Live Azure ML, Purview, Fabric, Teams, ServiceNow, and Power BI Desktop evidence requires the actual configured service, supported client, or approved test tenant. Record adapter or export checks that ran locally. Count a real provider test only if the provider action and its read-back were observed. For example, a valid PBIP archive passes a local export check. A successful refresh in Power BI Desktop is a separate check.
- User-owned scheduled reports in live mode may fail closed with `delegation_unavailable` while delegated credential refresh is unavailable. Verify the current contract and report the observed result. A simulated scheduled report and a live tenant's delivered subscription are different claims.

## 4. Run the local audit in this order

1. Capture the starting state and get the environment healthy. Prefer existing dependencies; use the repo’s setup when a tool is missing. Use the current Node/Chrome/Playwright setup from `CLAUDE.md`, `Makefile`, `ui/README.md`, and `tests/experience/web_smoke.cjs`. Check backend readiness and Curator/chat health. Check the ports and profiles used by the tests.
2. Run unit/adapter tests, connector regeneration parity, and standard fixture acceptance. Preserve the results of every command, including skips, errors and exit codes. Treat syntax checks and Azure template compilation as their own layers. Never use old CI to represent the current dirty checkout.
3. Run a normal browser E2E on a separate disposable local stack. Use separate browser contexts for retail analyst, South analyst, reviewer, operator and any authorized federated role exercised. Assert what they can see and do, and what stays hidden. Capture at least a success, a refusal, and a post-withdrawal or restored state.
4. Run the proposed protected release proof against another fresh stack. Use `make judge-proof` only when the target actually exists and verify its arguments. If the tree only has `automation/judge_demo.sh`, run it for the existing sponsor and data publication/withdrawal proof, then mark the unreproduced parts of the protected release as missing or blocked. The old walkthrough is not evidence of private pre-publication evaluation.
5. Run authorized B and C when available. Re-run the mandatory local gates on final code after fixes. Repeat the critical protected release sequence from two fresh state directories and hash or normalize nondeterministic receipt fields when comparing runs.

Example baseline and browser commands for the repository as inspected. Adjust only after reading the actual targets and reserve different state/ports for overlapping runs.

```sh
mkdir -p .synapseiq
verification_root="$(mktemp -d "$PWD/.synapseiq/verification.XXXXXX")"
make setup
bash automation/build_synapse_connector.sh --check
make fixture-acceptance STATE="$verification_root/fixture" PORT_BASE=8180

mkdir -p "$verification_root/screens"
SYNAPSEIQ_WEB_SCREENSHOTS="$verification_root/screens" \
  .venv/curator/bin/python -m automation.dev \
  --state "$verification_root/browser" --port-base 8210 --exec make test-web

git diff --check
```

`make fixture-acceptance` already runs `make test` on the checked-in branch. If the target no longer includes it, run it separately. Create no acceptance leaf directory before a runner that expects a new path. Preserve the failed run's logs and choose a fresh state path to retry. Do not override port collisions by stopping someone else's service. Keep run evidence untracked until sanitized.

### Feature-by-feature end-to-end checks

| Product surface | Required observation |
| --- | --- |
| **Startup and roles** | Clean startup and readiness, fixture sign-in, unauthorized session refused, role-scoped UI and API, workspace isolation, and persistence or invalidation on refresh/restart as appropriate. |
| **Catalog and sponsor connector** | Generator output matches a real pinned build. Ordinary Ask triggers observed generated discovery and execution with the effective caller, matching correlation IDs and the actual tool selected. Catalog publication and withdrawal change what a fresh Ask can reach. An explicit native MCP mode, if tested, is a separate run. |
| **Ask and analytics** | Correct rows and statuses for representative single-table, join, aggregate, relative/absolute period and independent wording cases. Cover automatic, typed and SQL modes as supported. Compare rows to an independent reference, and assert grain, ordering when promised, provenance, policy scope and clarification for unsupported input. |
| **Access and query policy** | Use existing policy suite plus regular authenticated E2E requests. Show a permitted positive control and restrictive controls for another workspace, row region, PII, disabled or withdrawn tool, and unauthorized exports. Inspect actual returned fields rather than the visible UI alone. |
| **Reviewer and release workflows** | Show the valid-looking wrong aggregate runs in private preview, fails the independent evaluation and leaves the active view/answers unchanged. Show corrected rehearsal, named approval, one atomic promotion, full vs South read, and restoration. Exercise stale proposal, duplicate decision/retry, and rollback after a newer release. |
| **Models, jobs and approvals** | Check inline prediction against the documented fixture or real model response. Attempt a costly action, prove nothing executes without approval, approve or decline from the authorized identity, verify a job terminal result and stable IDs on retry. Report fixture scoring or job stubs as such. |
| **Feedback, saved answers and examples** | Check opt-in feedback, saved and pinned answers, eligibility to publish example queries, reuse under current scope, and no access to results withdrawn or revoked after saving. Verify recommendation and answer controls against current code rather than assumptions. |
| **Subscriptions, alerts and scan limits** | Test subscription creation, due run, actual result persistence, one alert per condition/version as specified, duplicate runner handling and resumption or suspension after scope is lost. Verify the expected scan-budget refusal and a permitted query. A real delivery result requires the configured destination and approved test recipient. |
| **Export, activity and audit** | Download CSV and PBIP through normal UI/API where enabled. Parse/inspect generated output, check policy and formula handling, and tie activity or audit records to the action. For any real-user extract, use approved sanitized aggregate evidence. |
| **Containers and external integrations** | Record container build/start checks separately from application checks; handle live auth/provider dependencies as Run C. Test available Teams/ServiceNow/Fabric/Purview/Power BI paths only at the proof level observed. Every documented integration gets a coverage row. |
| **Docs and judge package** | Run the exact quickstart on fresh state. Follow repo links and offline replay in a browser. Verify that the release and benchmark claims match the current receipts, including commit, data origin and suite count. |

Reuse the 12 stable oracle cases in the build brief when present. Distinguish **distinct cases** from **executions across modes, roles or repeats**. A correct aggregate attributed to a different tool/revision cannot satisfy protected-artifact coverage. Count failure controls separately from ordinary successful queries.

## 5. Evidence and scoring

Write a concise Markdown verification report and a machine-readable test inventory. Prefer `eval/results/<date>-<commit>/README.md` for a sanitized report if consistent with the repo. Keep private run data under the ignored local state path. Each test record should include:

```text
id, feature, required_profile, status, command_or_entry_point, expected,
observed, evidence_path, git_revision_or_digest, data_origin, data_digest,
runtime_profile, actual_provider, actor_scope, correlation_id, active_revision
```

Use **PASS**, **FAIL**, **BLOCKED**, **UNIMPLEMENTED**, and **NOT APPLICABLE**. PASS requires a run with the right provider and data level for the claim. BLOCKED means a required prerequisite genuinely prevented the run. NOT APPLICABLE needs a contract-based reason, such as a feature outside the enabled product profile. Retain failed runs and say which fixes changed the result. A rerun after a fix is a new observation.

Report three separate views:

1. **Hackathon score /100** using the unchanged build-brief rubric. Name the commit and cut of the product being scored. Break down originality/value **/25**, sponsor integration **/25**, technical execution **/30**, and demo/clarity **/20**. Cite fresh evidence and points lost for each category. Score fixture-scoped claims on valid fixture proof. Award partial or zero for claims relying on unverified providers or absent features. Do not renormalize the denominator around missing tests. A comparison to 68, the previous 97 forecast, or the top-two estimates is useful context rather than a substitute for scoring.
2. **Coverage by proof level.** Give counts for planned, passed, failed, blocked and unimplemented checks for A, B and C. Report both completed/required and passed/executed if useful. State explicitly which features passed with genuine real records, which used only synthetic rows, and which were verified against live providers. Keep those classifications even when a run passes.
3. **Release verdict.** Give **ready**, **ready for fixture demo**, or **hold**, with the exact reasons. Required security or isolation failures, unreviewed publication, incorrect required money totals, a hidden sponsor bypass, failed rollback, or an existing acceptance regression block a release-ready claim regardless of score. A deck or screenshot proves presentation only. A high fixture score does not establish a live deployment.

Close with observed score, test totals, paths to the report and receipts, commands actually run, fixes applied, and the shortest remaining gap list. For blocked real-data or live checks, identify the exact approved input or credential scope needed without asking users to paste secrets into chat. Finish the full useful local audit before handing back control.
