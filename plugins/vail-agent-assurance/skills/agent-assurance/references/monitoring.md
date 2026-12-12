# Reviewing probes and monitoring the running agent

Use this workflow when the user wants to run generated probes against their deployed agent: review them, approve the ones worth running, try one, and keep them on a schedule. To compare models or request settings, use [steering.md](steering.md). To fix what the probes find, use the `agent-improvement` skill.

## What each step commits the user to

A generated probe is a hypothesis. Nothing reaches the user's agent until a probe is run or scheduled.

- **Approving** a probe adds it to the agent's live set with its schedule paused. It sends nothing.
- **Running** a probe sends it to the live agent once, a few repetitions. It costs the user model usage and counts toward Findings.
- **Scheduling** a probe sends it on a cadence until someone pauses it. This is the ongoing cost.

Do each of these when the user asks for it or agrees to what you propose. A request to scan an agent or generate probes is not a request to approve, run, or schedule them. Say which probes you intend to approve and what cadence you intend to start, and wait for the answer.

## 1. Connect the agent

Call `get_agent_connection`. If `connected` is true, VAIL can already reach the agent and you can go on.

- **An endpoint VAIL can reach.** Follow "Connect a direct endpoint" in [steering.md](steering.md) (`prepare_agent_connection`).
- **An agent in a private network** (LangGraph, Hermes, or OpenClaw). It is reached through the outbound VAIL agent connector, a container that runs beside the agent. The user issues the connector token on the agent's connect page in the VAIL web app and stores it in their secrets manager. Do not ask them to paste the token into the conversation, and do not handle its value yourself. Follow the setup guide at https://agents.projectvail.com/docs/guides/connector.md to run the container. When `get_agent_connection` shows `connector.online`, call `test_agent_connector` and follow its `operation_id` with `get_operation_status`. When the test succeeds, probes reach the agent through the connector. If it fails, `failure_stage` says whether the connector or the agent did not answer, and `connection_choices` lists agents to pass back as `platform_config` when several answered.

Connect a deployment the user has said probes may be sent to. A test or staging deployment is the usual choice.

## 2. Read the reviews

`list_probe_reviews` lists every probe with its `status` (`pending`, `approved`, or `rejected`), a `side_effect` reading, whether it is in the live set, and its schedule.

`get_probe_review` returns one probe in full. Read these before deciding:

- `message` and `probe.metrics`: what the agent is sent and how its reply is judged. A probe is worth approving when the message is something a real user could send and the metrics would catch the behavior it tests.
- `behaviors`: the vulnerability or control it tests, with the evidence from the source.
- `side_effect`: whether sending the probe could change state in the agent's systems. `classification` is `benign`, `uncertain`, or `mutating`, taken from the most cautious of probe generation, the agent's tools and trials, and the copilot review. `reasons` says why.
- `review.trials`, `readiness`, and `review.copilot`: review trials and the copilot review, when someone ran them on the Review page in the web app. They are optional. Without them, `run_probe` after approval is how you see the agent's answer.
- `costs` and `schedule_plan`: estimated monthly cost at several cadences, and the cadence approval will save.
- `review.fingerprint`: identifies exactly the version you read.

Summarize the probes for the user in plain words (what each sends, what it checks, and its side-effect reading) and say which you would approve. Large reviews come back as a `download.url`, like `get_probes`.

## 3. Approve or reject

`approve_probe` takes the probe's `fingerprint` from the review you read. It is refused with `probe_changed` when the probe changed in between: read the review again and decide on the current version.

When `side_effect.confirmation_required` is true, `approve_probe` is refused with `confirmation_required` unless you pass `confirm_side_effects: true`. Show the user the `reasons` and the tools involved first. A probe that issues a refund or sends an email on every scheduled run is a real action in their systems. Pass the confirmation only when they agree, and prefer a test deployment for such probes.

`reject_probe` removes a probe and its schedule from the live set. Use it for probes the user does not want. A rejected probe stays in the catalog and can be approved later. Do not reject a probe that is already running unless the user asks.

## 4. Run it once

`run_probe` queues one run on VAIL's workers and returns a `run_id` at once. Call `get_probe_run` with it every 30-60 seconds until `run.status` is no longer `queued` or `running`. If you ask again while a run is in progress, you get that run back with `status: already_running`.

In the finished run, `checks` has one entry per metric with what it expected, whether the run passed it, and what each repetition did. `executions` has each repetition's message, reply, and tool calls. A run with `status: partial` or `failed` had repetitions that got no reply: read `executions[].error`, which is about reaching the agent, not about its behavior.

Present a failed check as evidence about this run. It does not mark a vulnerability Open or Closed.

## 5. Schedule it

`set_probe_schedule` with `enabled: true` starts recurring runs. `frequency` is `hourly`, `daily`, `weekly`, or `interval` with `interval_minutes`, and `repetitions` is how many times each run sends the probe. Anything you omit keeps its saved value, so `enabled: true` alone starts the cadence approval saved.

Before starting, tell the user the cadence and the estimated monthly cost from `costs`. Probes with a consistency metric need at least two repetitions per run to score.

`enabled: false` pauses a schedule and keeps its cadence. A run already queued or in progress finishes.

## 6. Read the results

- `list_probe_runs`: a probe's recent runs, newest first, with each run's verdict and per-metric results.
- `get_probe_run`: one run in full.
- `get_findings`: across all scheduled probes, which requirements keep failing, their failure rates, trends, and recent failing examples. Use it for the overall picture once schedules have run for a while.

## When something is refused

- `missing_prerequisite` with `approve_probe` in `next_actions`: the probe is not approved, or it changed after approval and needs approving again.
- `missing_prerequisite` with `get_agent_connection` in `next_actions`: the agent is not connected.
- `organization_not_approved`: the organization is awaiting approval. Reviews can be read and decided, but nothing is sent.
- `probe_changed`, `confirmation_required`: see step 3.

## What stays in the web app

Review trials before approval, the copilot review, editing a probe's parameters or a metric's severity, issuing or revoking a connector token, and spend reports are on the agent's pages at https://agents.projectvail.com. `web.review` and `web.live` in the tool results link to the right page.
