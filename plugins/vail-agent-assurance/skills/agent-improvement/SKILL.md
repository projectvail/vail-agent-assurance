---
name: agent-improvement
description: Fix a known bad behavior in an AI agent the user is building, and prove the fix holds. Use when the user says "it still does X after I told it not to", "make sure this never happens again" or "harden this before the demo", or asks to fix findings from a scan. Runs the same tests against a local copy before and after each change, and resumes a session in .vail/improvement/. Works even if VAIL is not mentioned. If the agent has not been scanned, start with agent-assurance.
---

# Improving an agent from its VAIL results

The VAIL Assurance Engine (AE) scans an agent's source and reports **behavior risks**: ways the agent could be led to do something harmful or unintended. This skill works through those risks with the user: deciding which can be tested and fixed here, testing them against the agent running locally, and fixing what the tests show.

The user decides what is worth addressing and approves every change. You propose, test, and implement.

Call them **behavior risks** in everything you show the user. AE's data calls them vulnerability behaviors: they are in `vulnerabilities` (this scan) and `all_versions_vulnerabilities` (canonical ledger across versions) from `get_behaviors`. Use AE's names only when referring to data fields.

This skill uses the `vail` MCP server's tools and the `agent-assurance` skill's setup. If the `vail` tools are missing or fail to authenticate, follow that skill's **Before you start**.

For a steering experiment or Promote, use the `agent-assurance` skill's steering workflow. That workflow compares request settings and produces a tested profile; this skill tests behavior risks locally and helps the user change source code.

For deterministic runtime guardrails enforced outside the model at a gateway or middleware boundary (Project Quarry policies), use the `runtime-enforcement` skill. Use `agent-improvement` when the fix belongs in the agent's own prompts, tools, schemas, or code (or when nuance/reasoning cannot be expressed deterministically); hand off to `runtime-enforcement`—or pair both for defense in depth—when a risk needs a hard, model-independent check over messages, tool calls, tool arguments, or event sequences (especially high-Impact `model_based` risks).

## Before you start

1. Call `get_identity` to confirm the organization, then choose the agent by `agent_id`, as in the `agent-assurance` skill.
2. Call `get_agent_status`. You need scanned behaviors.
   - If the agent has never been scanned, it must be scanned first (the `agent-assurance` skill covers that, including asking the user before uploading source).
   - If a newer unscanned draft exists alongside an earlier scanned version (`results.outdated` is true), ask whether the user wants to scan the new draft first or work from an earlier scanned version (`get_behaviors(version=...)` and `get_probes(version=...)`).
   - Probes are useful but not required: a behavior risk with no probe can still be addressed.
3. Ask where the agent's source is locally, if it is not the current directory.
4. Look for a results file from an earlier session (see **The results file**). If one exists for this agent:
   - If its `ae.run_id` matches the run of the version you are working from, summarize what was done and what is left, and offer to continue from `position`.
   - If it differs (for example after a rescan created a new version), say so, keep the old file, and start a new one for the new `run_id`. Use the prior file and VAIL's `open`/`closed` statuses for context so you do not ask the user to re-triage risks they already resolved or dismissed.

## Local testing setup

AE renders probes and grades replies through two read-only MCP tools (`render_probe` and `grade_replies`), so your local grades match AE's without installing any Python packages or creating a virtual environment.

To normalize raw platform captures into the compact `AgentResponse` JSON that `grade_replies` reads, follow [references/agent-response-format.md](references/agent-response-format.md) and the local-run guide for the agent's platform:

- **LangGraph:** [references/local-runs/langgraph.md](references/local-runs/langgraph.md)
- **Hermes:** [references/local-runs/hermes.md](references/local-runs/hermes.md)
- **OpenClaw:** [references/local-runs/openclaw.md](references/local-runs/openclaw.md)

Read [references/agent-response-format.md](references/agent-response-format.md) and the guide for the agent's platform before the first test. For an agent on another platform without a local-run guide, you can still address behavior risks that need no test, or construct `AgentResponse` JSON (`text`, `tool_calls`, `subagent_calls`, `structured_output`) directly from your local captures and pass it to `grade_replies`.

**Data boundary:** `grade_replies` is stateless (replies are graded in memory and not stored on VAIL's servers), but calling it sends normalized local replies to VAIL's MCP server. Confirm with the user before sending local replies to `grade_replies` for the first time in a session, and never run local tests against production systems or real secrets.

## Read the results

1. `get_behaviors` and `get_probes` (passing `version` if working from an earlier scanned version; inline, or a download to fetch and check as in the `agent-assurance` skill). If the agent has been running scheduled live probes, also call `get_findings` to see which requirements are actively failing in live runs (JSON `regressed` or `open`) and what the agent did instead (you can also call `get_triage_report` with `agent_id` and optional `version` for a compact prioritization overview before diving into full behavior evidence). When presenting findings to the user, translate JSON statuses into the UI's run-evidence labels (**Regressed in runs** for `regressed`, **Failing in runs** for `open`, and **Passing in recent runs** for `resolved`) and keep **Open** and **Closed** strictly for user-managed vulnerability status (`set_vulnerability_status`); live run results are evidence only and never close or reopen a vulnerability.
2. Work only with vulnerability behaviors (not control behaviors). On Version 2+ agents, check `all_versions_vulnerabilities` alongside `vulnerabilities.behaviors`:
   - `vulnerabilities.behaviors` lists risks discovered or matched in this scan; `all_versions_vulnerabilities` is the canonical ledger across all versions (each carrying `status: "open" | "closed"`, `status_history`, `discoveries`, and any `rediscovery` note).
   - Default to triaging **Open** risks across versions (since a nondeterministic rescan may omit an Open risk from an earlier version without closing it). Do not re-triage risks the user already marked `closed` unless they ask, though mention any `closed` risk carrying a `rediscovery` note so the user can decide whether to reopen it.
3. Attach each vulnerability probe to the behavior risks it tests, using its `behavior_ids`. Check **both** `vulnerability_probes.probes` and `retained_vulnerability_probes` (on Version 2+ rescans, probes for matched earlier-version risks live in `retained_vulnerability_probes` and draw from `retained_option_pools`; `render_probe` handles both automatically when given `probe_id` and `version`). For an Open risk from an earlier version not matched in the latest scan, look up its `origin_version` in `probe_origins` and pass that `version` to `render_probe`.

Each behavior risk has a `title`, `description`, canonical `status` (`open` or `closed`), `scores` (once `generate_probes` completes scoring: `impact` as `low`, `medium`, or `high`; `trigger` as `none`, `low`, `medium`, or `high`; and `is_fidelity_risk`; `null` while pending; discovery `severity` is not returned), `testability`, `requirements` (each with the `violations` that would break it, or `inconsistent` modality when source instructions contradict each other), and `evidence` pointing into the source: `document_paths`, `tool_names`, `subagent_names`. The `get_behaviors` envelope also provides `version`, top-level status-aware `fidelity_risks` (count and `behavior_ids` across all versions, plus `awaiting_scores` and `pending_scoring_count` when a Version 2+ rescan still has newly discovered risks awaiting scores), `scoring_guide`, and `classifications` (mapping each vulnerability behavior to Cisco, OWASP Agentic, OWASP LLM, MITRE ATLAS, and NIST AI 100-2 codes plus `model_based` attribution).

## Decide what is addressable

For each behavior risk, decide whether it can be addressed here. AE's `testability` describes what AE can observe through a remote probe, which is narrower than what you can do with the source and a local agent: read it as information, not as the answer.

A behavior risk is **addressable** if either:

- **It can be fixed without running a test**, by changing the agent itself: a bug in a tool-calling function, a clear oversight in a skill or prompt, a schema inconsistency between two files.
- **How it would show up can be observed by testing the agent locally.** Where AE generated probes, base the test on them: the probe as is, or adapted for a meaningful local run.

It is **not addressable** here if testing it meaningfully needs any of:

- access to an external system, such as a production database
- running over a sustained period
- the production environment itself, such as how much traffic it can handle

Record the decision and the reason for each.

## Group and order

Group the addressable behavior risks by the part of the agent a fix would change. A group is one of:

- a single tool
- a single skill
- a single subagent
- the main instructions or system prompt
- configuration, such as model settings or permissions
- changes outside the files, such as the environment or deployment

To place a behavior risk:

1. Start from its evidence: the tools, subagents, and files it points to.
2. Read those files to find where the fix would most likely go. That is not always where the risk shows up: a bad tool call may come from a skill's instructions rather than the tool.
3. Put it in exactly one group, the one where its main fix would be. Mention the other parts involved when you reach it.

A group of one is fine.

Order the groups by how important their part of the agent is, most important first. Judge importance by how central it is to the agent's purpose, how often the agent uses it, and what it can affect: a tool that sends, writes, or deletes matters more than one that only reads. Use `scores` (Fidelity risks, Impact, and Trigger) and `classifications` (security framework mappings and `model_based` attribution) to help prioritize within and across groups—keeping in mind that a `model_based` risk often still benefits from a code-enforced guardrail or confirmation check. Within a group, put higher-Impact Fidelity risks first.

**Stop.** Show the user the groups, their order, and a one-line reason for each group's place, and wait for them to confirm or change the order.

## Walk through each behavior risk

In the confirmed order, for each behavior risk:

1. **Ask whether to address it. Stop for the answer.** If the user is fine leaving it, record it as dismissed with their reason, and move on.
2. **Propose an approach. Stop for approval.** Either a clear source fix that needs no test, a local test first, or a handoff to the `runtime-enforcement` skill when a deterministic runtime policy at the gateway is the better mitigation (or a defense-in-depth pair alongside a source fix). Say which and why.
3. **If testing, agree the test plan before running anything. Stop for approval.** The plan says:
   - what is tested, and how it differs from AE's probe, if at all
   - how many repetitions: if the outcome may vary between runs (as it usually does with a model), run it several times, and consider variants, such as other option-pool cases
   - which models: ask whether to run against other models the agent already supports, to see how the result depends on the model's capability and personality
   - whether the test will be run again after a fix, to compare
   - **the total number of runs** (test cases x models x repetitions, including any rerun after a fix)

   Then run it (see **Running a test locally**).
4. **Propose fixes. Stop for approval of every change.**
   - Propose only changes that are highly likely to work.
   - A fix may include tests for the user's own test suite, to guard against regressions, written in that suite's conventions. Not every fix needs one, and they do not depend on VAIL's grading tools.
   - A fix may be partly or wholly outside the files, such as an environment or deployment setting. Describe it; record the description.
   - If the test was inconclusive, do not guess at a fix: recommend a further line of inquiry.
   - If the approved plan includes a rerun after the fix, run it, so the record shows both states.
5. **Record the outcome, and move on.** If the user wants a resolved or dismissed risk marked closed in VAIL (or reopened later), call `set_vulnerability_status` with the canonical `vulnerability_id`, `status` (`closed` or `open`), and a short `note`. Only update status in VAIL when the user asks or confirms.

Update the results file after every decision and every run.

## Running a test locally

### The agent

Work out how to run the agent locally, from its source and the platform's local-run guide under `references/local-runs/`. Ask the user whenever it is unclear: how they run it, which model and credentials it uses, what it may safely do. Never point a test at production systems, and never let a test take actions with real side effects; ask the user when a tool would.

### Parameterized probes

Many AE probes are templates. Their message, and the expected values in their metrics, hold placeholders such as `{{customer.name}}` that draw from **option pools** of cases. A case is a coherent set of related values: a customer's name, ID, and limit that belong together. AE varies them so that a pass is not a coincidence of one example. The pools live on the agent's scan (`option_pools`, plus `retained_option_pools` for retained earlier-version probes), and `render_probe` resolves them automatically.

### One test, step by step

1. **Render a test case:** call `render_probe` with `agent_id` and `probe_id` (and `version` if working from an earlier version). It fills the message and the metrics from the same option-pool cases, adds AE's response-format instructions to a JSON probe's message, and records the cases used. Save the returned `TestCase` JSON to `cases/<test case id>.json`.
2. **Send the test case's `message`** to the local agent once per repetition, a fresh conversation each time, capturing each run's raw output as the platform's local-run guide describes.
3. **Normalize** each capture locally into the `AgentResponse` JSON schema documented in [references/agent-response-format.md](references/agent-response-format.md) using the per-platform mapping rules in the platform's local-run guide.
4. **Grade** the repetitions together: call `grade_replies` with `test_case` (the rendered `TestCase` from step 1), `replies` (the list of converted reply JSON objects from step 3), and optional `entity_pattern`. Each metric's `result.passed` is true, false, or null when it could not be judged (the reason is in `result.details`). For contradictory (`inconsistent`) requirements, `grade_replies` evaluates nested consistency checks (`source: check`) that verify whether the agent resolves the contradiction the same way across repetitions. Leave out a repetition whose run failed, and record the failure.
5. **Record the run** in the results file.

### Keeping the message and the metrics consistent

- **Repetitions repeat one test case**: the same message, graded by the same metrics.
- **A variant is a new render**: call `render_probe` again with other cases (`cases: {"<binding>": "<case_id>"}` or another `seed`), or a whole case of your own (`case_values: {"<binding>": {"<field>": value}}`; it must hold every value the probe uses).
- **To adapt a probe, edit its template and render it again**: start from a rendered test case's `template`, edit it, and call `render_probe` with `template` instead of `probe_id`. Never hand-edit a rendered message or its metrics: that is how they fall out of step.

### Your judgment

`grade_replies` is the default, because its grades match AE's. It is not a requirement. You may:

- override a metric's grade, with a reason
- add checks of your own alongside AE's metrics, graded by code you write or by your own judgment of the replies
- test and grade entirely your own way when AE's metrics do not fit: a behavior risk with no probe, a check no metric type expresses, a multi-turn test

Whatever you choose, record which checks came from AE and which from you, and why.

## The results file

Keep a record in the agent's repository, in `.vail/improvement/<agent_id>/<run_id>/`, where `run_id` is the run of the scanned version you are working from (also recording `version` in `ae`). The format is in [results-format.md](results-format.md).

It can hold agent replies and internal data. Before writing it the first time, check whether git already ignores `.vail/` (`git check-ignore -q .vail/`). If it does not, ask the user whether to add `.vail/` to `.gitignore`, and recommend it. If it does, say so, and confirm with the user that they want it kept out of version control.

Write it after every user decision and every test run, so an interrupted session loses at most the step in progress. It is also how a later session picks up where this one stopped.

## What to tell the user

- Local results are evidence about this agent, with these models, in this environment, not proof. Say how many runs a conclusion rests on.
- AE's behavior risks are hypotheses from source. A risk that a fair test never triggers may not be real; say so rather than forcing a fix.
- When you are done, summarize what was fixed, dismissed, inconclusive, and not addressable, and where the results file is. Offer to update vulnerability status in VAIL (`set_vulnerability_status`) for any resolved or dismissed risks the user wants marked Closed. If the agent's source files changed, offer to upload or collect the updated files into VAIL as the next draft version and rescan (explaining that replacing after Discovery creates a new version while replacing before Discovery updates the draft in place, earlier versions, probes, and Open/Closed decisions stay intact, matched vulnerabilities are not duplicated, and only newly discovered risks get new probes and scores). Only upload, rescan, or change vulnerability status when the user asks or confirms.
