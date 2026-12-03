# Five-minute demo

Start the stack and have two browser sessions available for test users. Run the evaluation before presenting and retain the JSON result. In fixture mode, state up front that Azure data, jobs and model scoring are simulated. In Azure, run the live harness on an authorized synthetic workspace and use its timings.

| Time | Demonstration |
| --- | --- |
| 0:00–0:30 | Show the sources in Synapse and describe the analyst’s wait for a new data product. The proposal’s two-to-three-day example is illustrative until a pilot supplies a baseline. |
| 0:30–1:30 | Publish a dataset via `pl_ingest_returns` in Azure or the fixture event. Open the activity feed and ask about November returns. Expand the answer’s sources and SQL. |
| 1:30–2:15 | Use the South analyst, compare visible rows, and attempt a customer-email query. Show the policy decision and the recorded correlation. |
| 2:15–3:15 | Score the synthetic return-risk model. Open the drift job’s approval, decide as the reviewer, and resume as the original requester. Observe the stable job ID and the terminal result. |
| 3:15–4:15 | Opt in two related net-revenue questions and correct them. Start an on-demand Curator run from the admin surface, review the proposed view, publish, and open the stored baseline and candidate results. |
| 4:15–5:00 | Show the architecture and the test environment for any metric used. Explain how declined approvals and an accuracy regression affect the workflow. |

Use a clean fixture state for rehearsal with `.venv/curator/bin/python -m automation.dev --state .synapseiq/rehearsal`. The local integration run seeds two opted-in questions and exercises publication and rollback. Persist evaluation reports before a demonstration. A prerecorded backup from a real authorized sandbox and five timed rehearsals remain event preparation work.

## Fixture controls

- Sign in as `analyst`, `south`, `operator`, `reviewer` or `federated` using the fixture password. Use separate sessions when the approver differs from the requester.
- Invoke `.venv/curator/bin/python -m automation.fixture_catalog publish returns_nov` to make the fixture tool discoverable. Follow with `Describe curated.returns_nov`. The same command with `remove` drops the fixture tool.
- Use `/contribute on` before the Curator questions, then `/admin` to review. Use `/compare retail warehouse | Count orders` after signing in as `federated`.
- Use the [measured offline replay](offline-replay.md) if the stack is unavailable during the presentation.
