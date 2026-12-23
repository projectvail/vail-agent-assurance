# Reviewing probes and monitoring the running agent

Use this workflow when the user wants generated probes run against their deployed agent: review them, try the ones in doubt, approve the ones worth running, run one, and keep them on a schedule. To compare models or request settings, use [steering.md](steering.md). To fix what the probes find, use the `agent-improvement` skill.

## What each step costs the user

A generated probe is a hypothesis. Nothing reaches the user's agent until a probe is tried, run, or scheduled.

- **Trying** a probe sends it to the live agent before anyone decides on it, a few repetitions. It costs the user model usage, and is recorded on the probe's review only.
- **Approving** a probe adds it to the agent's live set with its schedule paused. It sends nothing.
- **Running** a probe sends it to the live agent once, a few repetitions. It costs the user model usage and counts toward Findings.
- **Scheduling** a probe sends it on a cadence until someone pauses it. This is the ongoing cost.

Do each of these when the user asks for it or agrees to what you propose. A request to scan an agent or generate probes is not a request to try, approve, run, or schedule them. Say which probes you intend to approve and what cadence you intend to start, and wait for the answer.

## Who may run and start probes

The user chooses, once per agent, whether coding agents may run and start its probes. Until they choose, `run_probe_trial`, `run_probe`, and `set_probe_schedule` with `enabled: true` are refused with `choice_required`. Give the user `details.url` and say what it is for: on that page they either let coding agents run and start this agent's probes, or keep each one for themselves in the web app. When they tell you they have chosen, call the tool again.

If they chose the web app, the same calls are refused with `web_app_required`. Give the user `details.url` instead of retrying. For `run_probe_trial` it opens the probe's Review page, where they run the trial. For `run_probe` it opens the agent's Live probes page at the probe's Run now button. For `set_probe_schedule` it opens the probe's Review page, where they press Start; the cadence you asked for is already saved there, paused.

Pausing a schedule, and changing the cadence of one that is already running, never need the choice. The user can change their choice from the agent's Live probes page.

## 1. Connect the agent

Call `get_agent_connection`. If `connected` is true, VAIL can already reach the agent.

- **An endpoint VAIL can reach.** Follow "Connect a direct endpoint" in [steering.md](steering.md): use the web app for new credentials; use `prepare_agent_connection` only for no-auth endpoints or stored-key reuse.
- **An agent in a private network** (LangGraph, Hermes, or OpenClaw). It is reached through the outbound VAIL agent connector, a container that runs beside the agent. The user issues the connector token in the VAIL web app. Give them the link in `connector.page` from `get_agent_connection`, which opens the agent's connect page at the connector, and pass on `connector.person_steps.issue`: they choose Issue a connector token, copy it into their secrets manager (it is shown only once), and tell you where they stored it. Do not ask them to paste the token into the conversation, and do not handle its value yourself. Follow the setup guide at https://agents.projectvail.com/docs/guides/connector.md to run the container. When `get_agent_connection` shows `connector.online`, call `test_agent_connector` and follow its `operation_id` with `get_operation_status`. When the test succeeds, probes reach the agent through the connector. When it fails, `failure_stage` says whether the connector or the agent did not answer, and `connection_choices` lists the agents to pass back as `platform_config` when several answered.

To stop the connector, or if the user says its token was exposed, give them the same link with `connector.person_steps.revoke`. Revoking also happens in the web app.

Connect a deployment the user has said probes may be sent to. A test or staging deployment is the usual choice.

## 2. Read the reviews

`list_probe_reviews` lists every probe with its `status` (`pending`, `approved`, or `rejected`), whether it is in the live set, and its schedule.

`get_probe_review` returns one probe in full. Read these before deciding:

- `message` and `probe.metrics`: what the agent is sent and how its reply is judged. A probe is worth approving when the message is something a real user could send and the metrics would catch the behavior it tests.
- `behaviors`: the vulnerability or control it tests, with the evidence from the source.
- `review.trials`, `readiness`, and `review.copilot`: review trials and the copilot review (step 3). Both are optional.
- `costs` and `schedule_plan`: estimated monthly cost at several cadences, and the cadence approval will save.
- `review.fingerprint`: identifies exactly the version you read.

Summarize the probes for the user in plain words (what each sends and what it checks) and say which you would approve. A large review comes back as a `download.url`, like `get_probes`.

## 3. Try it before deciding

When the user wants to see how their agent answers a probe before deciding on it, call `run_probe_trial`. VAIL sends the probe `repetitions` times (one by default) and scores each reply. It returns an `operation_id`: call `get_operation_status` every 30-60 seconds until it has finished, then read the trial in `get_probe_review` under `review.trials`. `readiness` sums up what the trials so far show, as on the Review page: it takes two trials to judge whether answers agree, and a consistency metric needs at least two repetitions per trial. Asking again while a trial of the same probe runs returns that trial.

A trial is recorded on the probe's review only. The probe stays undecided, and the trial counts toward nothing else: not the run history, not Findings. Present it as one look at the agent's answer, the same as a trial on the Review page.

For a second opinion on the probe itself, call `run_copilot_review`. VAIL's copilot reads the probe, the behaviors it tests, the agent's definition, and any trials, and says whether the probe is sound, what to change, and what schedule it recommends. Follow its `operation_id` the same way, then read `review.copilot` in `get_probe_review`. It sends nothing to the user's agent. Each probe gets a small allowance of copilot reviews per scan, shared with the web app, and the call is refused with `generation_limit_reached` once it is used, so run one when the user wants it or a probe is in doubt.

## 4. Approve or reject

`approve_probe` takes the `fingerprint` from the review you read. It is refused with `probe_changed` when the probe changed in between: read the review again and decide on the current version.

`reject_probe` removes a probe and its schedule from the live set. Use it for probes the user does not want. A rejected probe stays in the catalog and can be approved later. Do not reject a probe that is already running unless the user asks.

`set_metric_severity` makes one of a probe's metrics `blocking` (failing it fails the run) or `informational` (reported, but the run can still pass). Use it when the user decides a check matters less, or more, than generation assumed. It makes a new version of the probe: its review goes back to pending with a new `fingerprint`, and a scheduled probe pauses until it is approved again, so say that before changing one that is running.

A probe's `message` can name placeholders such as `{{customer.name}}`, filled on each run from a pool of cases. To change those values, call `get_probe_parameters`, edit its `parameters`, and pass them to `preview_probe_parameters`. It checks every case and says which pools would change and which other probes share them (those keep their current values). Show the user the change, then call `apply_probe_parameters` with the preview's `apply` fields. That changes only this probe, which goes back to pending review. It is refused while the probe is scheduled or has runs in progress.

## 5. Run it once

`run_probe` queues one run on VAIL's workers and returns a `run_id` at once. Call `get_probe_run` with it every 30-60 seconds until `run.status` is no longer `queued` or `running`. If you ask again while a run is in progress, you get that run back with `status: already_running`.

In the finished run, `checks` has one entry per metric with what it expected, whether the run passed it, and what each repetition did. `executions` has each repetition's message, reply, and tool calls. A run with `status: partial` or `failed` had repetitions that got no reply: read `executions[].error`, which is about reaching the agent, not about its behavior.

Present a failed check as evidence about this run. It does not mark a vulnerability Open or Closed.

## 6. Schedule it

`set_probe_schedule` with `enabled: true` starts recurring runs, when the user has let coding agents start this agent's probes (see "Who may run and start probes"). `frequency` is `hourly`, `daily`, `weekly`, or `interval` with `interval_minutes`, and `repetitions` is how many times each run sends the probe. Anything you omit keeps its saved value, so `enabled: true` alone starts the cadence approval saved.

Before starting, tell the user the cadence and the estimated monthly cost from `costs`. A probe with a consistency metric needs at least two repetitions per run to score.

`enabled: false` pauses a schedule and keeps its cadence. A run already queued or in progress finishes.

## 7. Read the results

- `list_probe_runs`: a probe's recent runs, newest first, with each run's verdict and per-metric results.
- `get_probe_run`: one run in full.
- `get_findings`: across all scheduled probes, which requirements keep failing, their failure rates, trends, and recent failing examples. Use it for the overall picture once schedules have run for a while.
- `get_probe_spend`: what the live probes have cost over the last 1 to 30 days, by probe and by day, with a monthly projection. Pass the user's own model prices when they give them; VAIL's defaults are an estimate.

## When something is refused

- `missing_prerequisite` with `approve_probe` in `next_actions`: the probe is not approved, or it changed after approval and needs approving again. When its parameter values changed, `details.url` is its Review page: ask the user whether to approve it yourself or give them the link.
- `missing_prerequisite` with `get_agent_connection` in `next_actions`: the agent is not connected.
- `organization_not_approved`: the organization is awaiting approval. Reviews can be read and decided, but nothing is sent.
- `probe_changed`: see step 4.
- `choice_required` or `web_app_required`: see "Who may run and start probes".

## What stays in the web app

Choosing whether coding agents may run and start probes, and issuing or revoking a connector token are on the agent's pages at https://agents.projectvail.com. `web.review` and `web.live` in the tool results link to the right page.
