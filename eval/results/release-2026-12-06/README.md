# Protected release receipt, 6 December 2026

`receipt.json` was produced by `make judge-proof STATE=.synapseiq/judge-proof-2 PORT_BASE=8150`.

- **Commit:** `bc58b0a`, the code that ran.
- **Environment:** fixture profile, Python 3.12.16, macOS.
- **Dirty paths:** only the concurrent demo drafts listed in `environment.dirty_paths`. They are not part of the release path.
- **Re-check offline:** `python -m eval.check_receipt eval/results/release-2026-12-06/receipt.json`. It needs no network, stack or key.

| Step | Result |
|---|---|
| Direct activation of the protected view without a release | refused by the backend, 403 `release_required` |
| Gross-as-net candidate (`sum(order_amount)`), private rehearsal | **blocked**, 3/11 cases pass. R03: *North is 40.00 higher than net revenue (142.50 observed, 102.50 expected); South is 10.15 higher (97.15 observed, 87.00 expected)* |
| Approving the blocked candidate | 409 `rehearsal_required`; active revision unchanged |
| Corrected candidate (`sum(net_amount)`), private rehearsal | **11/11** cases pass for the full-analyst and South roles (R07 South on a North-only seed returns no rows) |
| Approval by the stager (`steward`) | 403 `separation_of_duties` |
| Approval by `reviewer` | published; revision `absent:0` → `v1:2cc0e8c2ed750c39` (compare-and-set against the rehearsal's base) |
| Replaying the same decision | idempotent, same revision |
| Ordinary Ask as `analyst` (twice) and `south` (R12) | `query_v_net_by_region` via the Synapse-generated server (`transport_trace`). Rows equal the oracle exactly: South 555.00, North 430.00, West 460.00; South only for `south`. The answer names the release and rehearsal IDs. |
| Rollback by `reviewer` | restored the prior revision (`absent:2`); later Ask answers are not served by the release |

Each rehearsal took about 0.7–0.8 s, including starting a disposable side backend. The full story took 3.0 s; Ask latency was about 24 ms. All numbers come from the synthetic fixture profile. A live Azure release would need a provisioned deployment, and the backend refuses rehearsal outside the fixture profile.
