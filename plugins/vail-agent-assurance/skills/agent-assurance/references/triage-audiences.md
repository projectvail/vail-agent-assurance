# Presenting Scan and Findings Results (Audience Framing)

Use this reference when presenting VAIL scan results (`get_triage_report`, `get_behaviors`, and `get_findings`) to the user. The goal is to avoid dumping raw multi-column tables and five security taxonomy lists on the first turn, while keeping every summary faithful to VAIL's evidence model and enriching it with local repo and environment context that VAIL's web UI cannot see.

## Shared rules (apply to every audience)

1. **Use VAIL's user-facing terms:**
   - Call vulnerability behaviors **behavior risks** (not confirmed bugs).
   - Untested behavior risks are **hypotheses generated from source** until live or local probes run.
   - Use UI run-evidence labels for live probe outcomes: **Regressed in runs** (`regressed`), **Failing in runs** (`open`), **Passing in recent runs** (`resolved`), and **Passing in runs** (`passing`).
   - Reserve **Open** and **Closed** strictly for user-managed canonical status (`set_vulnerability_status`). Live run outcomes never mark a behavior risk Open or Closed.
   - Surface any Closed behavior risk that carries a `rediscovery` note (preserving its version, timestamp, and timezone) so the user can decide whether to reopen it, and keep unscored behaviors (`scores` pending) distinct from scored Fidelity Risks.
2. **Fetch once, reframe on demand:**
   - Prefer `get_triage_report(agent_id)` (with optional `version`), which includes canonical behavior risks, scores, `subagent_names`, `testability`, full rediscovery timestamps, applied and possible security taxonomy classifications, and live probe outcomes in one compact Markdown brief (falling back to `get_behaviors` + `get_findings` if `get_triage_report` is unavailable).
   - Once the brief is in context, switching across any of the four audiences requires no extra scan or MCP fetch.
3. **Incorporate local and environment state:**
   - VAIL only sees the uploaded agent source and live probe runs. When guiding the user inside their IDE or terminal, inspect local code, configs, tests, and deployment controls (such as firewalls, reverse proxies, tool wrappers, or hooks) to distinguish behavior risks already bounded deterministically from ones that still depend on the model.
4. **Do not duplicate the local fixing loop:**
   - This reference covers **one-turn presentation and audience reframing**. When the user wants to decide which behavior risks are locally addressable, group them by component/file, test locally with `render_probe` and `grade_replies`, or edit agent code, hand off cleanly to the `agent-improvement` skill (which owns the component-grouped walkthrough).

## Step 1: Stage-aware two-line headline + audience survey

Start with a concise two-line headline tailored to what has actually run so you do not print a row of zeros right after `scan_agent`:

- **Right after `scan_agent` (scoring pending, no live probe runs yet):**
  > **Scan summary for `<agent name>`:** `<N>` Open behavior risks discovered from source (scoring pending; run `generate_probes` to score Impact, Trigger, and Fidelity Risks). Untested behavior risks are hypotheses from source, not confirmed failures.
  *(Include any resurfaced Closed behavior risks if non-zero.)*

- **Once `generate_probes` scoring or live probe runs exist:**
  > **Scan summary for `<agent name>`:** `<N>` Open behavior risks — **`<F>` failing in live runs**, **`<U>` untested Fidelity Risks**, **`<P>` passing in live runs**, **`<L>` lower priority**. Untested behavior risks are hypotheses from source, not confirmed failures.
  *(Include resurfaced Closed risks or unscored items whenever non-zero. If no live probes have run yet, write `no live probe runs yet` rather than printing `0 failing in live runs` and `0 passing in live runs`.)*

Then choose the audience view:

- **If the user already specified an audience** (for example, *"give me a manager or executive summary"*, *"show the security & compliance review"*, *"developer triage"*, or *"staff engineer brief"*), render **that** audience view directly and remember it for follow-up turns.
- **Otherwise, ask one structured multiple-choice question** (using your client's question UI if available, e.g. `AskQuestion` / `AskUserQuestion`) before rendering the full summary:
  - Prompt: *"How would you like these results framed?"*
  - Options:
    1. **Developer Triage (Recommended)** — plain-English prioritized summary (live failures, resurfaced closed risks, untested Fidelity Risks, passing safeguards)
    2. **Senior / Staff Engineer Brief** — terse code-vs-prompt enforcement gaps, failure rates, and exact file/tool/subagent citations
    3. **Security & Compliance Review** — Fidelity Risk scope, control-boundary gaps, and applied/possible OWASP, MITRE ATLAS, NIST, and Cisco taxonomy mappings
    4. **Manager / Stakeholder Summary** — neutral, jargon-free assurance snapshot of active issues, verified controls, and effort calibration
- Remember the user's choice for the rest of the session, and let them switch to any other audience on demand without re-fetching.

## Step 2: Audience formatting rules

### Developer Triage (Recommended)
- **Tone:** Calm, practical, non-alarmist. Reassure the user that untested behavior risks are hypotheses to verify, not an emergency list of confirmed bugs. Keep this to a **concise one-turn summary** rather than a step-by-step walkthrough.
- **Structure:**
  1. **Start here (Failing / Regressed in runs, plus any resurfaced Closed risks):** List each active failure with its failure rate, what the agent did instead, and its direct VAIL probe chart link (`.../probes/<probe_id>`), plus any Closed risk resurfaced in a later scan (with its version, timestamp, and timezone).
  2. **Untested Fidelity Risks (and any unscored items):** Short bullet list in plain English. Cross-check local code and environment controls where available so the user sees which items are already blocked deterministically vs. relying on the model.
  3. **Passing & Lower priority:** One short collapsed summary line ("Safe to leave alone for now") with counts.
- **Hide by default:** All five security taxonomy code lists and classifier vote splits.
- **Offer next step:** Offer to reframe for **Manager / Stakeholder**, **Security & Compliance**, or **Senior / Staff Engineer**, or hand off to `agent-improvement` to group addressable risks by component and test/fix them locally.

### Senior / Staff Engineer Brief
- **Tone:** Terse, skeptical, high signal-to-noise. No hand-holding or generic explanations.
- **Structure:**
  1. One-line status header (`<agent>`, live failures, resurfaced closed, untested Fidelity Risks, unscored, passing).
  2. **Live failures & resurfaced Closed risks:** `behavior_id`, exact `failed/judged` rate, root symptom, probe chart link, and any rediscovery version + timestamp with timezone.
  3. **Code-vs-prompt enforcement gaps:** Group untested Fidelity Risks by whether tools/code/environment lack enforcement (`not_model_based` or advisory-only checks) vs. genuinely model-dependent rules, citing exact `tool_names`, `subagent_names`, and `document_paths`.
  4. **Passing & parked:** Single compact block, flagging any `not_model_based` item that is currently passing only because the model behaved.
- **Hide by default:** Pedagogical framing and non-Fidelity hygiene items unless asked.

### Security & Compliance Review
- **Tone:** Precise, audit-oriented.
- **Structure:**
  1. **Fidelity Risk scope:** Open Fidelity Risk count vs. total Open behavior risks across versions (per VAIL's `scoring_guide`) and sensitive data/tool domain exposure.
  2. **Control-boundary and defense-in-depth gaps:** Call out every `not_model_based` (code or config) item, any local/environment compensating controls verified in the repo, and any high-impact boundary enforced only by prompt.
  3. **Live evidence vs. untested exposure:** Separate confirmed live regressions/failures and resurfaced Closed risks from untested hypotheses.
  4. **Security framework mappings:** Show applied (consensus) and possible (split) codes across Cisco AI Security & Safety, OWASP Agentic Top 10, OWASP LLM Top 10, MITRE ATLAS, and NIST AI 100-2 from the brief.

### Manager / Stakeholder Summary
- **Tone:** Clear, neutral, executive-ready, zero tool/probe/schema jargon. Present verified counts, controls, and live monitoring evidence without inventing aggregate risk labels (`High`/`Moderate`/`Low`) outside VAIL's `scoring_guide` or issuing an automated deploy/hold verdict.
- **Structure:**
  1. **Assurance snapshot:** Open Fidelity Risks vs. total Open behavior risks (`<X>` Open Fidelity Risks out of `<Y>` Open behavior risks; or `<Y>` Open behavior risks awaiting scoring if `generate_probes` has not run yet), alongside active live probe coverage vs. untested risks and verified external controls.
  2. **Active issues & unmonitored gaps:** Concrete 2 to 3 bullet list separating active live regressions (with plain-English failure rates and VAIL trend links) from untested Fidelity Risks.
  3. **What is holding steady:** Passing safeguards with pass counts and any deterministic code or environment controls verified locally.
  4. **Effort calibration:** Clarify that this is a focused set of engineering checks, not a fire drill across every discovered behavior.
