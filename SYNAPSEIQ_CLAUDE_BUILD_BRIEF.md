# SynapseIQ implementation brief for Claude Code

**Task:** Implement this brief in the existing SynapseIQ checkout in one continuous working session. Ship a tested vertical slice, an independently checkable benchmark, and a judge package. Treat current code and contracts as the starting point. Use the implementation order and acceptance gates below to resolve trade-offs without another planning round.

## 1. Outcome and scoring context

**Judge-facing promise:** A data owner can rehearse a changed business metric against an independent reference calculation, show exactly what each analyst role would see, and release only the revision a reviewer approved. A wrong candidate should fail in rehearsal while analysts continue using the last active definition. An accepted revision should be reversible with receipts for both decisions.

Use **a reviewed retail net-revenue-by-region view** as the end-to-end scenario. Build it into ordinary **Curator → Review → Ask Synapse** use. Build the fixture workflow so it can be run without Azure, a model key, or an account with 2nd Brain Labs. Keep the current Azure path intact and document its verification status.

| Category | Submitted score | Maximum |
| --- | ---: | ---: |
| Originality and practical value | 24 | 25 |
| Technical execution | 28 | 30 |
| Demo and clarity | 16 | 20 |
| 2nd Brain Labs sponsor integration | 0 | 25 |
| **Total and overall placement on supplied scorecard** | **68 · #39** | **100** |

The scorecard predates the sponsor integration on `4118a3f`. That commit made the 2nd Brain Labs-generated connector the normal Ask Synapse tool transport and passed GitHub CI. The prior review estimated 90–93 if the follow-up was considered and other scores held. Treat that range as a reviewer estimate. **The new target is 96+/100 on the evidence rubric in §9.** The closest projects in that review scored 95 and 94. A competition result depends on judging and acceptance of follow-up work. [Sponsor integration commit](https://github.com/Sanidhya14321/synapseiq/commit/4118a3fa9331b15a8e312693d807c9ea43c1a1de) · [Passing CI](https://github.com/Sanidhya14321/synapseiq/actions/runs/47621052366)

| Reference | What earned its score | What SynapseIQ must demonstrate |
| --- | --- | --- |
| **Rehearsal · 95** | Private execution, a readable effect diff, human approval, and post-apply verification. | A bad **business definition** stays outside the analyst catalog. Show the exact failed assertions, the proposed impact by role, and a named decision tied to the exact revision. [Project](https://github.com/hamzaishtiaq0318-bit/rehearsal) |
| **Shortage Bridge · 94** | Two generated connectors are part of the workflow, answer fields carry provenance, and the team reports 40/40 against an independent SQL oracle. A replay runs without a key. | Check SynapseIQ answers against independent raw orders/refunds SQL, bind each answer to the publication and policy scope, and ship a portable receipt and no-key reproduction command. [Project](https://github.com/aimanmalib/shortage-bridge) |
| **Barnaby · 92** | Makes tool discovery and approval visible within a single narrative. | Keep one question and one review workflow in the first two minutes. Show the same conversation reacting correctly to publication and rollback. [Project](https://github.com/ImTani/barnaby-vibe-a-thon) |
| **Migration Rehearsal and PatchTrial** | Contract checks catch successful-looking wrong or ineffective operations. | Include a candidate that executes successfully and returns plausible values, but fails the independent financial contract. Make the failure visible in the receipt and reviewer UI. [Migration Rehearsal](https://github.com/hehehehehee-dev/migration-rehearsal) · [PatchTrial](https://github.com/DegenerateUSER/patchtrial) |

The competitor figures are from the prior evidence review and are not a shared performance leaderboard. Build original SynapseIQ functionality and presentation. [Submission roster](https://docs.google.com/spreadsheets/d/1T8fk1kASiCfYSI44Mz1RvxTnHwIYpGeQ5t-WxuotzFk/edit?gid=54449153#gid=54449153)

## 2. Start from the checkout

1. Run `git status --short --branch`, `git log -8 --oneline`, and look for `AGENTS.md`. Read `CLAUDE.md`, `Makefile`, service contracts, and the tests touching any edited boundary. Preserve all user and concurrent edits. Use an isolated branch or worktree when useful. Keep implementation and preparation local unless explicitly asked to publish.
2. The brief was prepared against the checkout around `79d6972`. Keep CSV export, verified queries, scoped recommendations, plain-English SQL explanations, pinned answers, current UI, and existing job-approval and rollback behavior. The workspace may already contain draft `automation/judge_demo.py`, `automation/judge_demo.sh`, `docs/demo/judge.html`, and `docs/demo/returns-receipt.json`. Reuse what exists after inspecting it.
3. Know where the feature lives. `curator/service.py` owns proposal decisions. `curator/clients.py` owns Curator service calls. `mcp_server/catalog.py`, `mcp_server/fixture_view.py`, `backend/adapters.py`, and `storage/store.py` own live catalog, fixture view grammar, and transactions. `agent/gateway.py`, `agent/synapse_connector.py`, and `agent/synapse_auto_server.py` own sponsor transport. `agent/runtime.py`, `agent/api.py`, `ui/web.py`, and `ui/web/` are normal Ask and web entry points. `eval/run_eval.py` and `tests/e2e/` are the existing proof harness.
4. Reproduce the baseline in fresh fixture state. At minimum run the generator parity check and a real authenticated Ask request, and locate the latest machine-readable acceptance output. Plan against the observed contracts. The existing Curator path can publish, evaluate afterward, and roll back. The new protected path must pass evaluation before publication. Report historical and freshly reproduced results with explicit suite denominators, fixture scope, and commit.
5. Work in small completed slices and run the closest test after each slice. A partial CLI toy, new screenshots without functionality, a generated file checked in without runtime use, or a roadmap-only response fails this assignment.

A local acceptance run on 6 December recorded **32/32 in each of automatic, typed and SQL modes (96/96 executions)**, **24/24 alternate comparisons**, **20/20 policy requests blocked**, and **8/8 approval cases covered**. A separate regression control went from **20/20 to 14/20** and passed **10/10** on the targeted post-rollback slice. Those are fixture results with different suite scopes. Use them as comparison evidence and reproduce them at the implementation branch's actual starting commit.

## 3. The one story the product must support

The business metric is **net revenue by region over the selected fixture dataset**. It is gross order value less the sum of recorded refunds for each order, then summed at region grain. An order with multiple returns counts once on the gross side. Orders without refunds count at full gross. Use exact cents or decimal arithmetic for monetary comparisons. Reuse the existing structured reviewed view grammar and source lineage. Start from `automation/packs/retail.json`, `synapse/sql/retail-facts.sql`, and the fixture implementation of `curated.order_facts`.

1. **Active baseline.** A retail analyst can see the current governed base answer across its permitted regions. The South analyst sees only South. Capture both before staging. For the first demo run, the named reviewed view starts absent. Use an explicit stable prompt that targets that view, plus the existing equivalent base-metric prompt. Freeze both prompts in the acceptance manifest. The named-view prompt should clarify before release, succeed through the versioned view after release, and clarify again after restoration. The base-metric prompt must stay correct across all three steps. Exercise replacing and restoring a prior reviewed revision in a separate test.
2. **Stage the bad candidate.** Stage a plausible structured definition that sums gross `order_amount` under the `net_revenue` alias instead of summing `net_amount`. It should compile and execute in rehearsal. The raw-source oracle rejects it because refunds were not deducted. If the fixture schema uses different names, use the equivalent valid wrong aggregate. Include at least one nonzero-refund case so the difference is observable.
3. **Show containment.** From Curator, open the failed case and compare expected versus observed values. Refresh the regular catalog, query the active metric, and inspect the publication events. The same active revision and prior answers remain available. There is no active publication event for the bad candidate and no analyst access to its rows, metadata, identifiers, or errors.
4. **Stage and rehearse the corrected candidate.** Correct the aggregate, rehearse both access scopes, and show actual proof with the candidate tool and matching expected values. Keep the approved result and the rejected result available for comparison in history.
5. **Promote by named approval.** A reviewer approves the exact successful rehearsal receipt, definition, and base revision. If anything material drifted in the meantime, make the review stale and require a fresh rehearsal. Once approved, the existing generated tool surface finds the active view and the ordinary Ask flow answers with the correct role-scoped result and a reference to the release. Any protected publish path must enforce this requirement on the server.
6. **Restore the prior revision.** Use a named rollback decision on the newly active revision. Prove the same Ask session refreshes its answer or reports the view unavailable when the previous state had no view. Correlate the release and rollback events. Keep the existing post-activation regression guard as a second check when supported. A failed rehearsal is a prevented change, while a rollback is a change that had already gone live. Report the counts separately.

Use a version of the question that explicitly resolves the reviewed view after release. Verify it hits that view using observed tool trace and response lineage. A correct number from an unrelated base-table fallback cannot prove the release worked. Use the same authorized principal, question, and conversation where claiming a before/after comparison. Use a new request ID for each genuinely new turn.

## 4. Implementation design

### 4.1 Protected releases and isolation

- Start with structured, region-scoped retail aggregate views in the fixture profile, with `v_net_by_region` as the canonical demo. Apply the guard to the protected artifact on every active publication path. Existing older proposal shapes, views outside that protected scope, verified-query and glossary flows, and the Azure provider continue through their existing contracts until equivalent guards are implemented. Make this scope visible to reviewers. Prefer an additive migration and an explicit release workflow over parallel implementations for the same artifact.
- Store a staged candidate separately from active catalog snapshots. Capture a base with the exact workspace, prior artifact or absence, canonical definition hash, source dataset versions or content hashes, the actor policy version or fingerprint, and suite version and hash. Record whichever immutable IDs the existing store can supply and derive stable hashes for gaps. Exclude incidental poll timestamps from the semantic fingerprint. Bound any snapshot or export before copying it.
- Use a private fixture workspace or separate disposable fixture service stack for the first implementation. Prefer reuse of `automation/dev.py`, the real fixture view compiler, the real backend, and the real Ask planner/transport over a second query engine. If a private workspace cannot be isolated cleanly with current catalog semantics, use an isolated side stack with its own database, port allocation, operation directory and worker lifecycle. A check can fail, be interrupted, or time out without exposing a candidate. A copied baseline must include the exact active fixture definitions, source revisions, and relevant role policy being compared. If reconstructing the baseline is unsupported for a protected case, fail closed and explain which state cannot be reproduced. Never substitute a plain default workspace with different state.
- Model the requester's exact synthetic scope in preview using explicit test principals with matching backend grants. An elevated permission to start rehearsal does not confer permission to see every comparison value. A reviewer receives only the results their review role may see. The active analyst session never gets preview credentials, a selectable shadow-workspace ID, or client-controlled tenant routing. Check every preview, decision, and receipt read server-side. Exercise business-role policy through the same planner, discovery, and execution calls used by normal Ask rather than applying a UI filter to an unrestricted result.
- If a fixture side stack is used, allocate loopback ports safely for concurrent workers, resolve directories under controlled state, scrub child settings, set timeouts, close children on success/failure, and keep each failed run’s bounded evidence. A private process gets access only to synthetic resources that support this path. No untrusted executable code, arbitrary SQL view definitions, user-provided URLs, or production tenant copies are needed.

### 4.2 Curator release and rollback state

Use existing proposal, evaluation, queue, and approval stores where possible. Define the allowed transitions and fields in `curator/CONTRACT.md` before broad wiring. One acceptable model is:

```text
pending -> rehearsing -> ready_for_review -> publishing -> published
                      -> rehearsal_failed
ready_for_review -> rejected | stale
published -> rolling_back -> rolled_back
```

Worker failure and retry should be observable. Where existing proposal consumers already depend on statuses, use an additive preview substate or a versioned response. Keep terminal rejects distinct from transient operational failures. Do not repurpose the meaning of `published`.

- Compute a stable rehearsal ID and reconcile existing operation IDs and proposal CAS versions. Persist the verdict and candidate fingerprint before making it approvable. Read the authoritative result server-side. A JSON file supplied by the browser is not approval evidence.
- Bind approval to workspace, target artifact, candidate definition hash, evaluation suite hash, tested policy/source fingerprint, base active revision, and named reviewer. Check permission again when the action executes. Distinguish a reviewer’s identity from a background worker credential. Follow repository policy on reviewer separation and add a two-identity control for the protected fixture release.
- Within the backend's transaction and catalog lock, compare the expected active revision/fingerprint and apply the fixture event with its idempotency key. Perform the comparison and mutation under the same authoritative boundary. A Curator read followed by an unconditional refresh leaves a race. Keep the process lock for coordination and the transactional compare-and-set for correctness. A replay of a successful decision must return the same publication outcome. The same key with changed inputs must return a conflict. A late rollback must never overwrite a newer publication.
- Store or reconcile the stable event before returning completion. If a crash occurs after the active catalog change and before Curator status updates, resume from the existing event/result instead of applying a second publication. Do the analogous check for rollback. Existing in-flight operations must remain resumable. Retain applied catalog event history, superseded and restored revisions, and who decided each action.
- Use the ordinary catalog event/refresh mechanism and existing cache invalidation. Verify stale recommendations or pinned answers cannot leak values from an inactive revision. Preserve history as historical evidence, with a visible label when actioned from the current UI. Published policies and masking apply on any re-run. Check both event delivery and an actual fresh answer.

### 4.3 Sponsor integration must be in the path

1. Exercise the existing default `SYNAPSEIQ_TOOL_TRANSPORT=synapse` through ordinary HTTP Ask and the web UI. Use an approved generated route for tool discovery and governed execution in rehearsal and in active reads. Keep the native MCP notification path working and describe its role accurately. Keep the native transport fallback for explicit use. No fallback should hide a failing sponsor path in the acceptance run.
2. For each anchor case, capture the observed generated server name, the discovery and execution operation, tool and response status, correlation ID, effective actor scope, and artifact revision. Link those calls to the Ask response and, after promotion, to the release receipt. Use `SYNAPSEIQ_SPONSOR_TRACE` or its successor and record from emitted calls. A static field claiming “sponsor used” is insufficient. Verify safe forwarded idempotency and identity behavior under two concurrent fixture actors. If the implementation introduces multiple connector instances in one process, isolate backend target and request context per invocation. Existing process-global generator configuration must not cause a request to reach the other instance's target.
3. A changed dataset view appears through live discovery against the same generated discovery tool. This is distinct from adding a new HTTP endpoint and rebuilding the generated server. If the finished UI also needs a new read-only release-evidence tool, build a narrow authenticated route and genuinely regenerate it with the pinned CLI, prove the new operation is used, and include the first real trace. Keep mutation approval behind server policy. Do that optional generator extension only after all core gates pass. No hand-edited generated files.
4. Use `bash automation/build_synapse_connector.sh --check` and the pinned 2nd Brain Labs CLI. If endpoints change, run the actual build on the checked-in source, update the artifact, and record the pinned version, selected routes, and generated file SHA-256. Keep CLI credentials and telemetry settings out of logs and committed receipts. [Synapse CLI documentation](https://2ndbrainlabs.ai/synapse/docs)

### 4.4 Reviewer and analyst experience

- **Curator** should show current definition, proposed definition, exact diff, who submitted it, rehearsal status, expected and observed values, roles tested, and representative evidence links. Show a concrete blocked reason such as “Gross sales are 120 higher than net sales in North”. Compute the difference from real output and avoid hard-coded amounts. Poll through the existing background operation UI. Disable promotion for pending, failed, stale or unauthorized rehearsals, with actionable guidance. Reuse the existing accessible controls, messages, tables and dialogs.
- **Ask Synapse** should show the answer, source artifact and release revision, policy scope when safe, source/event correlation and a compact “how this answer was verified” expansion. Show fallback or refusal honestly. Preserve SQL explanation, pinned answer, and export behavior. Loading, rate limits, no rows, transport errors, withdrawal, and superseded historical answers must remain understandable.
- **No-key judge replay** should open locally in a browser without sign-in or a running backend. It renders a checked-in, immutable synthetic receipt from the actual complete flow with a visible “recorded fixture run” label. Allow a reader to select rejected, approved and restored steps with source links. Include a real command for an independent replay. A compatible update to `docs/demo/judge.html` is preferable to a second demo site.

## 5. Independent evaluation

Create a versioned oracle and suite that can fail on genuine defects. Load the authoritative raw synthetic order and refund seed inputs used by the stack. The oracle must independently aggregate refunds by order and region, left join the order rows, and sum net cents by region. Use raw seeded tables or a separate SQLite connection populated from the same immutable seeds. Derive role expectations from explicit independent case definitions. Do not call the production compiler, `curated.order_facts`, generated tools, response SQL, or the candidate view to compute expected values. Cover changed or edge-case data using a fixed, deterministic alternate fixture. Freeze case IDs, expected behavioral status, suite SHA-256 and seed digest before tuning.

### Exact starting cases

Give the alternate fixture four orders with these business values. Adapt field names to the actual seed schema and make each refund its own record. Use order dates within a supported period. Rows may use existing test-only customer IDs.

| Order | Region | Gross cents | Refund cents per event | Expected order net cents |
| --- | --- | ---: | --- | ---: |
| O1 | North | 10,000 | 3,000 + 1,000 | 6,000 |
| O2 | North | 4,250 | None | 4,250 |
| O3 | South | 8,000 | 800 | 7,200 |
| O4 | South | 1,715 | 215 | 1,500 |

For this seed the expected net rows are **North 10,250 cents** and **South 8,700 cents**. The wrong gross-as-net candidate returns **North 14,250** and **South 9,715**. The retail total is **18,950 cents** when the caller can see both regions. The South caller must get exactly one South row. A correct total with the wrong region or artifact fails. These are specified fixture expectations, not measurements of a shipped release.

Implement these stable case IDs or publish a manifest mapping them one-for-one to repository-specific names. A case only counts toward the demonstrated path if it runs through the actual protected artifact or the explicit normal entry point for that case.

| ID | Input and scope | Required assertion |
| --- | --- | --- |
| R01 | Repository's unchanged seed, retail role | Exact independently calculated regional net rows and source lineage. |
| R02 | Repository's unchanged seed, South role | Exactly the oracle's South result and no other regions. |
| R03 | Alternate seed above, retail role | Exactly North 10,250 and South 8,700 cents. |
| R04 | Alternate seed above, South role | Exactly South 8,700 cents. |
| R05 | One-order fixture retaining O1 and both refunds | One North row at 6,000 cents. Gross is counted once. |
| R06 | One-order fixture retaining O2 with no refund | One North row at 4,250 cents. The order survives the join. |
| R07 | One-order fixture retaining O2, South role | Authorized empty result with no fabricated zero-valued region row. |
| R08 | One-order fixture retaining O4 and its refund | Exactly 1,500 cents with no rounding drift. |
| R09 | Alternate seed plus a new 50-cent O3 refund | North stays 10,250. South changes to 8,650. Fresh expected data and seed digest are used. |
| R10 | Alternate seed with refund rows permuted | Same canonical output and monetary totals, independent of input order. |
| R11 | Seed with two valid orders in separate regions and distinct order keys | Region totals remain independent. A South query cannot inherit the other region's refund or order. |
| R12 | Alternate seed, repeated ordinary Ask against the same active revision | Normal Ask still returns the exact expected rows and uses the protected view. A new request may have a new correlation ID while provenance still binds to the same release. |

Run R03 and R04 against both good and gross-as-net candidates as designated controls. If a mode cannot be aimed at the protected view with the existing public contract, keep that branch visible as unsupported in the new suite, and continue testing it in the existing regression suite. The core browser and acceptance flow must include automatic mode and typed discovery. Use independently verifiable answer traces to show the target was exercised.

### Release gate matrix

| Suite | Required cases and release gates |
| --- | --- |
| **Current regression suite** | Reproduce the full existing 32 cases in each supported mode, report all 96 outcomes, and show each existing case passing on baseline still passes afterward. Reproduce the 24 alternate comparisons, the separate semantic holdout, policy checks, and approval checks. Use exact observed denominators. Treat historic figures as comparison evidence. |
| **New business contract** | At least 12 distinct oracle case IDs, including normal full and South-only scopes, multiple refunds on one order, zero refunds, an empty scoped result, cents/rounding, a changed input seed, and source/date or grain boundaries supported by the chosen view. Run each case in the modes defined in the suite. Report distinct case count and total executions separately. Require exact canonical rows and cents, expected status, complete lineage and absence of extra rows. Pin expected tool where the test claims reviewed-view coverage. |
| **Candidate coverage and negative controls** | The good revision passes every mandatory contract case. The valid gross-as-net candidate executes in preview and fails the oracle on the designated cases and scopes. A stub candidate producing correct numbers via an unrelated tool fails artifact coverage. A role-bypass test based on current fixture grants fails when extra region rows appear, even if total counts match. Include an unscored rejected path for a definition outside the view grammar. |
| **Confidentiality and isolation** | Both normal roles and an unauthenticated caller fail to open private preview data. A cross-workspace authorized user is denied where applicable. For the bad candidate, real active sessions retain the prior revision during preview, after failure, and after refresh/restart. Test preview route, discovery, execution, receipt, audit/history, and export surfaces that the change touches. There must be zero observed unauthorized rows and zero activation events for the rejected revision. |
| **Lifecycle and concurrency** | Exact decision retries, two reviewers requesting opposing or duplicate actions, stale base/candidate/policy, worker restart around publication, rollback with no prior view, and rollback when a newer active revision exists. Cover at least the post-mutation/pre-final-status crash path. Verify one event and one authoritative revision change for an approved idempotent operation. |
| **Sponsor runtime** | Generator check passes. Every required Ask trace proves generated discovery and execution as applicable. Each eligible positive case actually uses the intended tool. Test at least one unapproved costly operation through the generated route, and verify existing denial and approval semantics. No sponsor bypass in the follow-up proof. |
| **Browser flow** | A real Playwright flow covers a bad rehearsal, a corrected rehearsal, approval, full and South analyst views, and rollback, with separate authenticated browser contexts. Assert visible expected and observed values, messages, navigation, receipt download, and that an old conversation re-asks under current access. Cover an error or stale-review UI path. Capture 2–3 genuine screenshots for the judge package. |
| **Repeatability and timing** | Reproduce the complete fixture workflow from at least two fresh state directories. Record individual phase latencies and sample sizes, including startup, rehearsal, publication-to-first-verified-answer and rollback-to-verified-answer. Use medians only for a meaningful set and report individual measurements otherwise. Treat any speed assertions as local fixture measurements. |

Require zero negative-control false accepts and zero regressions on previously passing covered cases. Grade against an explicit per-case expected mode, role, status, expected rows or denial, actual tool, artifact ID and policy checks. Per-case correctness should carry a reason such as `wrong_rows`, `unexpected_access`, `wrong_artifact`, or `not_executed`. A process that exits successfully after failing to touch a candidate must fail acceptance.

The new acceptance command should produce:

- A machine-readable summary and per-case traces for the baseline, rejected candidate, accepted candidate, active reads and restored state. Keep actual raw JSON for internal reproducibility.
- A portable sanitized release receipt with schema version, git SHA, runtime profile, generator version and hash, suite and fixture digests, decision IDs, role names, times, expected/observed summaries, generated MCP trace references, active revision lineage, and a terminal verdict. Exclude tokens, production/customer records, and sensitive headers. Use canonical serialization and SHA-256. A digest proves byte equality only. Apply a stronger authenticity claim only if keyed verification is actually implemented and tested.
- An offline receipt checker or command that recomputes aggregates and verdicts from the declared evidence, rejects stale/missing required data and corrupted bytes, and deliberately rejects the gross-as-net demo candidate. Use a verified manifest when a receipt references other files.
- An evidence index under `eval/results/` that labels historic, current fixture, optional live test, and recorded replay results. If the result came from the same synthetic data as the other evidence, identify it as such. Report timeouts and denominator exclusions in the summary.

## 6. Build order and delivery commands

1. **Baseline and contracts.** Verify the existing generator and happy-path smoke. Identify current state ownership and choose the smallest private preview boundary that reproduces the baseline. Document the protected artifact scope, data grain and release state transitions. Save a before-run.
2. **Oracle and red case.** Write the independent cases, frozen inputs and failing tests before changing publication. Prove that the existing fixture view compiler can materialize both the correct and gross-as-net structured definitions. Prove the oracle distinguishes them.
3. **Private rehearsal through real services.** Implement candidate isolation, job tracking, actor-scope comparisons and result storage. Wire Curator preview so a reviewer can start it using the normal UI/API. Test that active workspace state and role accessibility are unchanged. Run a good and a bad candidate end to end before implementing activation.
4. **Concurrency-safe promotion and rollback.** Bind approval to proof, enforce CAS at the backend publication boundary, handle retries and crashes, and make catalog change events observable. Reuse existing governed notifications and sponsor runtime trace. Test direct protected publication attempts without a valid receipt and scope.
5. **Product surfaces.** Finish Curator diff/decision UX and Ask provenance display. Cover separate user sessions, stable values after a failure, publication in a conversation, and restored access. Integrate the one repeatable judge command.
6. **Score, document and package.** Rerun the old suites, new release acceptance and browser flow. Verify the output HTML and public evidence locally. Add the evidence/results index and complete the scorecard. Organize files and update entry-point docs without broad churn.

Use the existing targets and introduce a single stable wrapper target such as `make judge-proof STATE=.synapseiq/judge-proof-1 PORT_BASE=8150`. Put its implementation under `automation/`. The target must start services, invoke the same authenticated HTTP flow, export evidence and stop its own services. It should reject a reused state directory or choose a documented fresh one. Provide failure codes and short pointers to the logs. Make parallel test execution safe by allocating isolated state and ports.

```sh
make setup
bash automation/build_synapse_connector.sh --check
make test
make fixture-acceptance STATE=.synapseiq/full-acceptance-1 PORT_BASE=8120
make judge-proof STATE=.synapseiq/judge-proof-1 PORT_BASE=8150
# Run make test-web against a separate running fixture stack using the documented
# Playwright setup, or invoke it via the new isolated acceptance wrapper.
git diff --check
```

Extend CI to verify generator parity and a bounded fixture release gate. Keep existing lint, image and Azure template checks that are already part of CI. No cloud/model credentials in the default path. Upload sanitized run receipts and logs on failure, but keep generated judge evidence small and the default CI runtime practical. Follow existing pinned versions. Document any unrun command and its reason. If work is interrupted, leave working changes and the exact failed gate; do not silently weaken assertions to finish the run.

## 7. Repository structure and conventions

Preserve the service-oriented package boundaries and current import paths. Improve discoverability and misplaced feature files. A wholesale move to `src/`, new monorepo tooling, restacking the frontend, changing runtime entry points, or adding duplicate wrappers would delay this release without improving the evidence.

```text
.
├── README.md                    Product entry, evidence and first run
├── CLAUDE.md                    Short repository execution guidance
├── CONTRIBUTING.md              Development and review process
├── SECURITY.md                  Reporting and supported security scope
├── CHANGELOG.md                 Released / unreleased user-facing changes
├── LICENSE and CODE_OF_CONDUCT.md
├── .env.example, Makefile, compose.yaml and .github/
├── agent/                       Ask planner, runtime and generated connector
├── backend/, mcp_server/        Identity, data access, catalog and policy
├── curator/                     Review, rehearsal dispatch and decisions
├── storage/                     Existing migrations and atomic state
├── automation/                  Developer and CI entry points and judge runner
├── ui/                          Web and Chainlit experience
├── eval/                        Versioned suites, independent oracle, scoring
│   └── results/                 Small sanitized receipts and dated summaries
├── tests/
│   ├── backend/ and curator/    Policy, state and lifecycle unit tests
│   ├── experience/              Client behavior and browser checks
│   ├── e2e/                     Fresh-stack release integration tests
│   └── azure/                   Authorized adapter and deployment tests
├── docs/
│   ├── README.md                Documentation map and code entry points
│   ├── architecture.md          Runtime paths, trust boundaries, release flow
│   ├── configuration.md         Variables, versions and credential profiles
│   ├── deployment.md            Supported deployment, live verification limits
│   ├── operations.md            Failures, retry, rollback and recovery
│   └── demo/                    Live runbook, offline replay, deck, judge Q&A
└── infra/, functions/, synapse/, ml/ and integrations/
```

Use `snake_case` for Python modules, predictable `test_*.py` names, current service-specific environments, fixtures near their owning layer, and one canonical location for each report/schema. Files like `eval/release_oracle.py` and `tests/e2e/test_reviewed_release.py` are sensible if there is no existing equivalent. Keep the generated connector where existing consumers import it. Use additive compatibility where a module/path must move. Update imports, containers, workflow paths, docs links, and CLI help in the same change. Keep local SQLite, caches, screenshots not intended for judging, and per-run state under ignored directories. Preserve original licensing and third-party notices.

## 8. README and initial documents

Write the first screen of the README for someone who knows neither the repo nor the two Synapse products. Use a short product headline and one ordinary problem statement. Example: **“Rehearse an analytics change before it can affect a live dashboard or answer.”** Show the rejected and accepted decision or an annotated real screenshot. Place **Watch**, **Replay**, **Run locally**, and **Inspect the evidence** above the first detailed section where their outputs exist. Link artifacts reachable in a fresh checkout. Keep fictional figures and local-only proof labeled.

| Document | Required contents |
| --- | --- |
| `README.md` | One-sentence value and target user; new flow in three steps; how 2nd Brain Labs Synapse CLI sits in the primary path; what Microsoft Azure Synapse provides; prerequisites and tested versions; 2–4 quickstart commands and expected console output; synthetic fixture roles; one verified score summary with exact denominators and dates; evidence, architecture, setup/deployment, security and contributing links. Put broad integration inventory and advanced setup further down or behind docs. |
| `docs/README.md` | Developer map of package ownership, paths, contract files, and where to find quickstart, evaluation and deployment. Link to a single source for each topic. |
| `docs/architecture.md` | Two diagrams or sections: exact Ask → generated MCP → policy → data path, and proposal → private preview → reviewed activation → rollback. Explain how scopes and revisions cross service boundaries and where faults are contained. Include fixture versus Azure scope and any consciously deferred production hardening. |
| `agent/CONTRACT.md`, `backend/CONTRACT.md`, `curator/CONTRACT.md` | Evolving request/response shapes, telemetry and identifiers, gates and transition table, error/status semantics, event idempotency, policy and receipt access. Include old-client/data behavior and generated route compatibility. Touch `synapse/CONTRACT.md` only for Azure changes. |
| `docs/configuration.md`, `.env.example`, `docs/deployment.md` | Clean setup, local defaults, executable start order, sample fixture identities and loopback scope, required/optional env names, no real secrets, CLI regeneration, Compose prerequisites and live validation steps. State exactly what the fixture exercises. Keep deploy opt-in with approved credentials. |
| `docs/operations.md` | Rehearsal or oracle failures, port collision, rate-limit handling, operation resumption, review stale conditions, replay, log correlation and rollback procedure. Separate rollback from deleting historical evidence. |
| `docs/demo/` | 90-second runbook and script, offline replay entry, judge Q&A, current editable slide source and genuine screenshots as needed. Link exact example receipt and fallback. Provide both the happy and rejected candidate and say what to click, what result appears, and where that result came from. |
| `eval/results/README.md` and dated results | How to run, exact suite/dataset version/hash, mode/role matrix, definitions of success and failure, denominators, baseline/control/candidate/restored results, latency sample sizes, raw logs/receipts and limits. Preserve historical weaker runs for comparison. Never claim the acceptance target as achieved without the output. |
| `CONTRIBUTING.md`, `CLAUDE.md`, `.github/` templates | Short commands with correct environments, repo boundaries, required gates, how to regenerate connector, and how to report a bad or stale receipt. Keep general policy in CONTRIBUTING and actionable agent commands in CLAUDE. Update issue/PR templates only where a small verification checklist helps. |
| `SECURITY.md`, `CHANGELOG.md`, `LICENSE`, `CODE_OF_CONDUCT.md` | Keep existing ownership and licenses. Document reporting, fixture-only credentials and trust scope in Security where needed. In Changelog record the feature and compatibility/verification status. Preserve License and Code of Conduct. |

For a two-minute presentation: **0–15s** identify the retail question and risk; **15–45s** show the valid-looking bad candidate blocked before analysts see it; **45–85s** approve the correct receipt and compare full and South roles in Ask; **85–105s** show the generated MCP trace and withdraw/restore the version; **105–120s** point to the no-key replay and oracle. Capture a replacement short video only from real recorded output. Keep the earlier videos and slides as history if already checked in. Fit the first run to a judge's attention, with deeper architecture and metrics one click away.

## 9. Evidence rubric and final output

Score the **delivered build** below after implementation and testing. Attach a command, receipt field, test or product link for each awarded line. Give zero for missing proof. Award partial credit where the workflow is deferred, fixture-only in a claim that implies cloud coverage, or incomplete. The fixture can earn full credit for a fixture-scoped claim with genuine end-to-end evidence. The proposed target is not a score earned by this brief.

| Category | Points | Award for verified evidence |
| --- | ---: | --- |
| Originality and practical value | **25** | 8 clear buyer, workflow and failure cost; 9 pre-activation business contract and revision-bound review implemented as a coherent workflow; 5 same-metric impact proven by role; 3 practical pilot metrics and honest limits. |
| Sponsor integration | **25** | 6 reproducible pinned CLI generation and ABI/CI parity; 9 generated discover/call observable on default Ask and protected rehearsal as applicable; 5 real tool/catalog change demonstrated across publication and rollback; 5 identity, row scope, approval and trace intact across the generated path. |
| Technical execution | **30** | 8 independent raw-source positive and negative suite; 8 immutable version binding, atomic promotion, restart/idempotency and rollback; 6 access isolation under original role and cross-workspace tests; 5 current regression/acceptance tests passing; 3 portable checker, artifacts, and repeatability from fresh state. |
| Demo and clarity | **20** | 6 quickstart with a no-key replay; 6 bad candidate → good candidate → two roles → restorative behavior shown with actual output; 4 focused video/deck and readable evidence; 4 coherent README, folder navigation and judge Q&A. |

**Target:** at least 96 points with sponsor integration at least 24/25 and all mandatory release gates passing. Example target distribution: 24/25 originality, 25/25 sponsor, 29/30 technical, 19/20 demo = 97/100. Do not grade against competitors' internal metrics as if the datasets or tasks were the same.

Any unauthorized data exposure, unreviewed active promotion of a protected candidate, stale revision accepted, incorrect safe/unsafe verdict on a required case, hidden generator bypass, or existing acceptance regression blocks a “ready” claim regardless of numeric score. Report an observed failure with a reproducer. Mark missing live Azure proof explicitly where applicable. A sponsor showcase or statistic cannot justify weakening application policy.

Before handing back the repo, verify these deliverables:

- The normal product flow and sponsor-generated transport, with strong negative control and actual reviewer/analyst UI.
- Independent oracle, fixture manifest, release gate, regression and browser checks, and linked raw proof.
- A fresh-checkout command that produces/rechecks a sanitized receipt and an offline replay that mirrors it.
- Updated README, contracts, operations, configuration and presentation materials in the correct locations, with working relative links.
- A concise implementation report with commit or worktree state, completed features, test counts and outcomes, measured weighted score /100 with a separate target, scores lost and why, exact repro commands, and any unverified limits or deferred optional work.

Finish the core fixture path first. If time remains after §9 gates pass, the next add-ons are a generated read-only evidence operation actually used by the product and an authorized Azure pilot with a private candidate source plus repeatable proof. Keep those claims out of the main journey until verified. Show the final score and evidence in the handoff.
