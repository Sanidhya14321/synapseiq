# Verification audit: 6 December 2026, commit 37467d9

**What was tested**
- **Code:** HEAD `37467d9`, plus `automation/release_edges.py`, which this audit added and which was uncommitted at run time.
- **Dirty paths:** only concurrent Codex drafts. They are not on any tested path except A16, which runs `automation/judge_demo.sh` deliberately.
- **Runtime:** Python 3.12.16, Node 22.23.4, Apple `container` 1.7.1, macOS.
- **Profile:** every executed run used the fixture profile with synthetic data. That means real HTTP, MCP and SQLite execution, Curator and browser, with stub scoring and jobs and a deterministic planner.
- **Raw evidence:** stored under the untracked local state directory `.synapseiq/verification.VVXG7K/`. The inventory is [`inventory.json`](inventory.json).

## Results by proof level

| Level | Planned | Pass | Fail | Blocked | Unimplemented |
|---|---:|---:|---:|---:|---:|
| A · local, synthetic | 24 | 21 | 0 | 2 (native-MCP separate run, CI on new commits) | 1 (judge.html release replay) |
| B · local, authorized real records | 1 | 0 | 0 | 1 (no approved extract) | 0 |
| C · live sandbox | 3 | 0 | 0 | 3 (no authorized workspace or tenant) | 0 |

**Run A:**
- **Unit tests:** curator 25, backend 42, experience 29 (+2 skipped), azure 20.
- **Connector parity:** passes against the generator pinned at 0.1.9.
- **End-to-end:** 15 passed.
- **Held-out evaluation:** 96/96 executions (32 per mode).
- **Policy red team:** 20/20 blocked, with a passing positive control.
- **Approvals:** 8/8 held.
- **Browser E2E:** passed across five roles plus mobile.
- **`make judge-proof`:** 13/13 on two fresh stacks, with identical normalized outcomes.
- **Release edge cases:** 7/7 (stale, re-rehearsal, newer release, superseded rollback, restore).
- **Sponsor publication/withdrawal proof:** passed.

Every passing check used synthetic rows only. No check used real records or a live provider.

## Release verdict: **ready for fixture demo**

Not **ready** overall:
1. The new commits are unpushed, so CI hasn't run on them.
2. Live Azure, real-record and external-integration checks are blocked.
3. The no-key `judge.html` replay still shows only the earlier returns story.

No security, isolation, money-total, rollback or acceptance regression was observed.

## Hackathon score (build-brief rubric), cut = commit 37467d9

| Category | Score | Evidence / points lost |
|---|---:|---|
| Originality and value | 24/25 | A pre-publication rehearsal gate for a metric definition, with an independent oracle (A08–A14). −1: single artifact and metric. |
| Sponsor integration | 22/25 | The generated MCP server is the default Ask path, carries the rehearsal reads, and is traced per answer (A12, A16). Parity is checked (A02). −3: the generated surface is two generic tools; nothing is public until pushed; no live-provider trace. |
| Technical execution | 27/30 | Server-side release guard with compare-and-set, separation of duties, rollback, reproducible receipts and forgery detection; all gates green. −3: no live, Postgres or real-record run; native-MCP mode not rerun. |
| Demo and clarity | 16/20 | README section, contract table, results index and offline checker. −4: the no-key judge.html replay of the release story is missing; no updated deck or video. |
| **Total** | **89/100** | Below the 96 target and the 97 forecast. Previous event score: 68. |

**Shortest path to the remaining points:**
- Push the commits and get CI green.
- Add the release story to `judge.html`, rendered from the committed receipt.
- Run B with an approved extract.
- Run C on an authorized sandbox.

## Re-run on `c9ef331` (6 December 2026, evening)

- `make test`: green.
- `make fixture-acceptance PORT_BASE=8160`: green (end-to-end 15, browser, evaluation, policy 20/20, approvals).
- `make judge-proof PORT_BASE=8170`: 13/13; receipt verified offline.
- CI is green on `main`, which closes gap 1 above.

The demo video and deck were added afterwards, which partly addresses the demo gap. Gaps 2 and 3 remain: live, real-record and `judge.html` release replay.
