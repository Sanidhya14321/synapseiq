# Channel adapters

The adapters format or deliver an existing, authorized action. Agent 4 owns
scheduled orchestration and the selection of authorized publication and delivery
requests. Agent 2 owns execution policy and the persistence of approval
decisions. The Chainlit process can start with all external channels disabled.

## Microsoft Teams

Set `SYNAPSEIQ_TEAMS_CONNECTION`, `SYNAPSEIQ_TEAMS_CLIENT_ID` and
`SYNAPSEIQ_TEAMS_CLIENT_SECRET` for the Azure Bot app and OAuth connection.
Register its Bot Service messaging endpoint at
`https://<chat-host>/api/teams/messages` and enable the Teams channel. Configure
the bot OAuth connection to return a delegated SynapseIQ API token for the
same tenant and audience used by browser sign-in. Add the registered bot to a
Teams app with `personal` scope and the app's approved Entra resource binding.
Microsoft's Teams SDK authenticates the activity transport. SynapseIQ checks
that the user assertion's object ID and tenant match the personal activity.
Shared chats do not receive governed query results.

In an authorized test tenant, install the app privately and open a personal
conversation, sign in, ask `/catalog` and request a query. Then sign in as an
approver and exercise a governed approval card. Validate the resulting audit
record and correlation ID in the governed backend. Teams processing has been
compiled and Adaptive Card payloads have fixture coverage. No test tenant
install or external message delivery has been performed.
[Teams SDK SSO setup](https://learn.microsoft.com/microsoftteams/platform/bots/how-to/authentication/bot-sso-code)

## Power BI

The authenticated browser export packages governed rows, a PBIR table,
an embedded semantic model, and `provenance.json`. Open the ZIP in Power BI
Desktop by extracting it and opening `SynapseIQ.pbip`, then select **Refresh**.
Validate an extracted report with:

```sh
npm exec --yes --package=@microsoft/powerbi-report-authoring-cli -- powerbi-report-author validate /path/to/SynapseIQ.pbip
```

For an authorized server publication, Agent 4 can call
`POST /api/channels/powerbi/{publication_id}`. The body has `workspace_id`,
`correlation_id`, `template`, and `title`. Keep the same canonical UUID and
body on retries. Enable the endpoint by injecting `SYNAPSEIQ_POWERBI_MAPPINGS_JSON`,
`SYNAPSEIQ_CHANNEL_DELIVERY_AUDIENCE`, `SYNAPSEIQ_CHANNEL_DELIVERY_OID` and
`SYNAPSEIQ_CHAT_STATE`. The bearer must be a v2 Entra application token issued
to that delivery identity with the `ChannelDelivery` app role. The chat workload
obtains a separate Power BI audience token. Mapping shape:

```json
{
  "workspace-id": {
    "returns": {
      "source_workspace": "<guid>",
      "report": "<guid>",
      "target_workspace": "<guid>",
      "model": "<guid>"
    }
  }
}
```

The mapping binds an approved template to one existing governed semantic model.
The adapter uses Power BI Clone Report in Group, which supports template
rebinding. It does not copy arbitrary chat rows into a hosted report. It lists
the target for the publication marker before cloning. An ambiguous write yields
`unconfirmed`, and retries reconcile the marker without resubmitting a clone.
Prerequisites include application permission in the Power BI tenant and write
or build access as required for the two workspaces and model.

After authorized staging credentials and a safe template are configured, send
one POST with a new test UUID and repeat with the same body. Verify both
responses name the same report ID, workspace, actor and correlation, then
confirm the report and semantic model in the staging workspace. A transport
double covered ambiguous acknowledgement and replay. No Power BI Service report
has been published. PBIP metadata passed Microsoft's CLI validator. Opening the
report and refreshing the semantic model in Windows Power BI Desktop remain a
live compatibility check.
[Power BI Desktop projects](https://learn.microsoft.com/power-bi/developer/projects/projects-overview)
[Power BI Clone Report in Group](https://learn.microsoft.com/en-us/rest/api/power-bi/reports/clone-report-in-group)

## ServiceNow

Enable `POST /api/servicenow/decision` with
`SYNAPSEIQ_SERVICENOW_INSTANCE`, `SYNAPSEIQ_SERVICENOW_APPROVAL_TABLE`, and
`SYNAPSEIQ_SERVICENOW_TOKEN`. Use an HTTPS instance origin and a server-side
credential scoped to reading the approval table. A reviewing user's caller
sends their delegated SynapseIQ API bearer and JSON `{"sys_id":"<32 hex>"}`.
Wire the connector from the ServiceNow approval flow after its human decision.
The approver record supplies `u_workspace_id`, `u_approval_id`,
`u_approver_oid` and `u_correlation_id`. The adapter reads these values and
the terminal `approved` or `rejected` state from the authoritative Table API,
validates the delegated actor, then asks the governed backend to record the
decision. The original requester resumes from their own checkpoint. No
ServiceNow credentials enter the checkpoint.

With a sandbox instance and a pending fixture or staging approval, run the
callback once under the wrong actor (403) and once under the assigned approver.
Repeat the assigned action, then resume under the original requester and
verify the corresponding job or decline. ServiceNow transport was verified
against a synthetic response. A live instance has not been exercised.

## Scheduled insights

Agent 4 calls its authenticated `POST /v1/schedule` with workflow `digest` or
`anomaly`. SynapseIQ renders the persisted results in workspace activity.
`integrations.teams.digest_card(record)` accepts the Agent 4 digest response and
returns the Teams Adaptive Card for an authorized delivery orchestrator. Cards
carry the workspace and source run ID. No channel delivery is triggered by
opening activity. Test a live schedule by letting the configured Synapse trigger
run once, confirm the same run ID in Curator activity and Chainlit, then verify
delivery through the authorized channel handler if enabled.

Personal Teams commands include `/workspaces`, `/workspace <id> | <question>`,
`/compare <id> <id> | <question>`, `/activity [workspace]`, and
`/approval <id> [workspace]`. Requesters can check an externally recorded
decision on their original Teams card.

## Repeatable authorized staging checks

After configuring the channel and its credentials above, run these commands
from the repository root against the staging chat origin. Store bearer tokens
in protected files and pass their paths as shown.

```sh
export SYNAPSEIQ_STAGING_CHAT_ORIGIN=https://staging-chat.example
.venv/chat/bin/python -m integrations.staging_check teams

.venv/chat/bin/python -m integrations.staging_check servicenow \
  --sys-id "$SERVICENOW_APPROVAL_SYS_ID" --approval-id "$GOVERNED_APPROVAL_ID" \
  --correlation-id "$CORRELATION_ID" --decision approved \
  --approver-token-file "$APPROVER_TOKEN_FILE" --ineligible-token-file "$OTHER_USER_TOKEN_FILE"

.venv/chat/bin/python -m integrations.staging_check powerbi \
  --workspace "$WORKSPACE_ID" --template "$REPORT_TEMPLATE" --title "$REPORT_TITLE" \
  --publication-id "$PUBLICATION_ID" --correlation-id "$CORRELATION_ID" \
  --delivery-token-file "$CHANNEL_DELIVERY_TOKEN_FILE"
```

- **Teams.** The command confirms that the configured bot endpoint rejects
  an unauthenticated activity. Complete SSO and delivery by installing the
  registered personal app in the authorized Teams tenant, signing in as an
  authorized analyst, running `/workspaces` and a governed count, and recording
  the workspace and correlation shown in the answer. Check a governed approval
  with the fixture or staging operator and approver IDs.
- **ServiceNow.** Choose a pending governed staging approval for a disposable
  operation and an already decided ServiceNow approval assigned to its
  authorized reviewer. Supply two tenant-issued API access tokens with the
  delegated backend audience, one for the assigned reviewer and one for a
  different user. The checker verifies rejection of the other user and exact
  decision replay. Resume from the original requester’s card only after
  checking the mapped approval and correlation.
- **Power BI.** Use a delivery identity token bearing the configured
  `ChannelDelivery` role and a mapped staging report and semantic model. The
  check creates a staging clone on its first successful attempt and verifies
  the same report ID on replay. Reuse the same publication UUID after an
  indeterminate result and reconcile in the target staging workspace.
