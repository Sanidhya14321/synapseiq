# Demo runbook

## 90-second judging walkthrough

Start with this line: “A retail analyst can use a newly published dataset right away, and the same MCP client loses access as soon as the dataset is withdrawn.”

From the project root, after `make setup`:

```sh
bash automation/judge_demo.sh .synapseiq/judging-run 8150
```

Use a fresh state path on each run. The command starts and stops its own three loopback services. It sends an ordinary natural-language request to the Ask Synapse API with the default tool transport. The receipt ties the generated connector's discovery and execution requests to the answer's correlation ID and checks every returned row against the source fixture. No cloud credential or model API key is required. The [recorded walkthrough](judge.html) and [JSON receipt](returns-receipt.json) are the screen-share fallback.

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:15 | Before publication and unauthenticated refusal | “This is a local fixture. The sponsor CLI generated the MCP connector. SynapseIQ controls which data it can expose.” |
| 0:15–0:45 | Publish the dataset. Ask “Show return_id, region and refund_amount from curated.returns_nov”. Open both roles' results. | “The retail analyst sees four returns totaling 450. The South analyst sees three totaling 330. Both answers come from the generated connector and match the source rows.” |
| 0:45–1:05 | Withdraw the dataset and repeat the question in the same conversation. | “The answer now asks for clarification. The generated connector discovered the catalog and never sent a query for the withdrawn data.” |
| 1:05–1:30 | Show the pipeline approval and the Correlation ID trace. | “The generated connector also carried the pipeline request. SynapseIQ required approval, and the reviewer declined. Each event is in the receipt.” |

To verify the exact checked-in connector, run `bash automation/build_synapse_connector.sh --check` with Node.js 20 or newer. The script runs the sponsor CLI in local Auto mode on the backend's real discovery and execution routes and diffs the generated source. Azure Synapse is the target data platform. The fixture demonstration and its latency are local measurements.

## Five-minute product demo

Start the stack and have two browser sessions available for test users. Run the evaluation before presenting and retain the JSON result. In fixture mode, state up front that warehouse data, jobs and model scoring are simulated. In Azure, run the live harness on an authorized synthetic workspace and use its timings.

| Time | Demonstration |
| --- | --- |
| 0:00–0:30 | Show the sources in Synapse and describe the analyst’s wait for a new data product. The proposal’s two-to-three-day example is illustrative until a pilot supplies a baseline. |
| 0:30–1:30 | Publish a dataset via the fixture event (`python -m automation.fixture_catalog publish returns_nov`). Open the activity feed and ask about November returns. Expand the answer’s sources and SQL. |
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

## Re-recording the demo video and deck

**Product walkthrough** (`docs/demo/media/synapseiq-demo.mp4` and `.gif`, about 2½ min). It covers sign-up, the sample, connecting a database, provenance, the Synapse-built server, adding a table from a question (it creates and drops `archive.payouts` through `SYNAPSEIQ_ADMIN_DB_URL`), saving an answer as a tool, Synapse activity, "Did you mean", inviting a teammate and creating an AI-tool token. Voice: `python3 automation/narrate.py voice` before recording and `mix` after. `docs/demo/media/for-synapse.{mp4,gif}` is the 30-second cut from the "Ask about a table" caption to the end of "Synapse activity":

```sh
S=.synapseiq/demo-$(date +%s); make app STATE=$S PORT_BASE=8400 &   # fresh accounts store
node automation/record_product.cjs postgresql://reader@127.0.0.1:55432/yourdb .synapseiq/video
ffmpeg -i .synapseiq/video/*.webm -c:v libx264 -crf 23 -pix_fmt yuv420p -movflags +faststart docs/demo/media/synapseiq-demo.mp4
ffmpeg -i .synapseiq/video/*.webm -vf "fps=8,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer" docs/demo/media/synapseiq-demo.gif
```

**Per-audience clips** (`docs/demo/media/for-{owner,business,analyst,developer}.{mp4,gif,png}`). Run `node automation/record_audiences.cjs <postgres-url> .synapseiq/audiences` on a fresh `make app`, then encode each `<scene>/<scene>.webm` with the same two ffmpeg commands (GIF at `fps=7,scale=880:-1`). `SCENES=owner,analyst` records a subset; the owner scene must run first, because it invites the others.

The recorder blurs the MCP configuration, because it contains local paths. Use a database without real personal data.

**Governance story** (protected release blocked, then approved by a second reviewer). The video needs Playwright's ffmpeg (`npx playwright install ffmpeg` in `ui/.state/browser`). Converting to MP4/GIF needs any ffmpeg, for example `imageio-ffmpeg`.

```sh
S=.synapseiq/demo-video-$(date +%s); mkdir -p $S/video
DEMO_VIDEO_DIR=$PWD/$S/video .venv/curator/bin/python -m automation.dev --state $S/stack --port-base 8190 --exec \
  bash -c ".venv/curator/bin/python -m automation.record_demo && node automation/record_demo.cjs"
# concatenate the clips listed in $S/video/clips.txt with ffmpeg (-an, so there is no audio) into docs/demo/media/
python automation/build_deck.py   # needs python-pptx
```
