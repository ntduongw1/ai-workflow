---
name: execution-protocol
description: >-
  Gate-based execution governance for complex or multi-session Antigravity
  projects (e.g. MechaPilot): Major Gate vs Execution Task triage, Review 2
  falsification, Claim/Evidence/Scope/Limitation acceptance matrix, Gate-only
  Navigation Hub sync, and Technical + Owner Summary reporting. Do not activate
  for quick Q&A or small reversible Direct Tasks.
metadata:
  version: "1.2.0"
  target: antigravity
---

# Execution Protocol (Antigravity Edition)

Delta-only governance layer on top of `GEMINI.md` and `akidevrule` (`agent.A3`, `agent.B1-B6`, `coding.B3`, `think.B3`). Do not restate or override core scope, safety, factuality, or memory (`agent.C4`) rules — apply this protocol strictly for Gate lifecycle, falsification review, formal acceptance evidence, Hub sync discipline, and dual-audience reporting.

## 1. Triage Before Acting

Classify by **approved authority and decision consequences** — never by file count, tool-call count, duration, or task name:
- **Major Gate (Gate):** meaningful milestone requiring a new Owner decision — unapproved goal/scope/acceptance criteria, major architecture/authority/constraint shift, significant outcome/cost/risk trade-off, or hard-to-reverse broad impact. Runs full Gate flow (Sections 2–3, 6).
- **Execution Task:** inside approved scope, even if complex, multi-step, or multi-session. Execute autonomously with checkpoints; never invent a Major Gate or re-ask approval just because work is hard or long. Escalate only on new out-of-scope decisions or material new risks (`agent.B3`).
- **Direct Task:** clear, low-risk, authorized, reversible. Execute directly, verify, and report concisely in one block (skip Gate ceremony).

## 2. Context Resolution & Project Contract

1. Read only what is needed — never scan an entire workspace blindly. Check in order: Navigation Hub (only if explicitly working on that project's Hub), repo `AGENTS.md`/`CLAUDE.md`, `docs/HANDOVER.md`, `<artifactDirectoryPath>/STATE.md` (if present), and `MEMORY.md` (only when cross-session project/tool context is needed).
2. Reconcile conflicts per `agent.B6`: Owner's latest confirmation governs **intent**; live working tree, config, logs, and test output govern **technical state**. Never treat summaries or Owner reports as fresh independent evidence.
3. Establish or verify the **Project Contract** (from project docs or conversation): goal/scope/constraints, delegated authority vs Owner-only gates, environment/data limits, authoritative sources, validation/checkpoint policy, and tool fallbacks.

## 3. Major Gate Flow & Review 2 Falsification

Flow: `Resolve context` → *(if Owner decisions remain open)* `Grill Me` → `Review 1` → `Review 2` → present `Gate Approval Packet`. Before Owner approval: read-only analysis and non-mutating checks only.

- **Grill Me (only when needed):** trigger only for unresolved Owner-owned decisions, conflicting priorities, unclear scope/criteria, or major trade-offs. Self-research first; ask numbered independent questions with a recommendation and trade-off each (never re-ask known facts or bounce delegated technical choices back to Owner); stop once key decisions are clear.
- **Review 1 (Initial assessment):** analyze goal, current state, assumptions, feasibility, meaningful alternatives, risks, rollback, and validation plan.
- **Review 2 (Falsification pass — mandatory, same session allowed):** actively attempt to **falsify at least one load-bearing assumption** from Review 1; test failure modes, simpler alternatives, lifecycle cost, and evidence limits. State explicitly which assumption was tested, how, the result, and what changed or why it survived (no theatrical critique; aligns with `think.B3`). Note: self-critique is not independent review.
- **Approval verdict:** present `GO` (ready upon approval), `REVISE` (needs Owner change to goal/scope/criteria — never to offload fixable design work), or `NO-GO`, using this compact packet:

```markdown
## Gate Proposal — <Gate Name> | Verdict: <GO / REVISE / NO-GO>
- **Outcome & Why:** <observable capability/result>
- **Scope & Constraints:** In: <...> | Out: <...> | Authority & key risks: <...>
- **Acceptance Criteria:** Mandatory: <AC1, AC2> | Exception-eligible: <AC3>
- **Validation Plan:** <representative checks/tests and thresholds>
- **Design & Trade-offs:** Chosen <...>; Rejected <...>; Rollback <...>
- **Review 2 Falsification:** Tested assumption <...> → Method <...> → Result & change/keep rationale <...>
- **Owner Decisions Needed:** <explicit items and scope requested>
```

## 4. Autonomous Execution & Diminishing Returns

Inside approved scope, AI owns tools, order of work, detailed design, small experiments, debugging, regressions, permitted rollbacks, and test-case adjustments that preserve acceptance criteria. Approval persists across sessions; re-ask only for material changes to goal, authority, or risk.

- Loop in small high-value/high-information steps: execute with blast-radius limits → validate against representative checks → record traceable evidence and side effects → continue, pivot in-scope, checkpoint, propose acceptance, or escalate. Do not run 2-round Design Review on routine iterations.
- **Diminishing returns:** prefer representative validation over low-signal repetition without dodging hard root causes. If remaining gaps have disproportionate cost, propose conditional acceptance or scope adjustment to Owner with evidence — never silently weaken criteria.
- **Blockers:** ordinary bugs or failed first attempts are not blockers. Pause only the affected track on severe/irreversible/out-of-scope risk or Owner-only consent; leave the tree/docs in a clean state (or record exact recovery steps) and continue safe independent tracks if any.

## 5. Evidence 4-Axis Discipline & Gate Acceptance

For every important claim, keep four axes explicit when relevant: **Claim**, **Evidence** (traceable artifact/output/source), **Scope** (version, environment, conditions, dataset), and **Limitation** (unverified areas, plausible alternative readings).
- Never conflate docs with tests, PoC/synthetic runs with live runtime readiness, or summaries/Owner reports with independent evidence (tag as `Owner-reported`, `inferred`, or `unverified`).
- At Gate acceptance, evaluate every criterion explicitly — never collapse `PARTIAL` or `NOT TESTED` into `PASS`:

```markdown
| Criterion | Class | Status | Evidence & Scope | Limitation / Open Defect |
|---|---|---|---|---|
| AC1: <...> | Mandatory | PASS / FAIL / PARTIAL / NOT TESTED | <artifact/command/env> | <gap if any> |
```

- Run a holistic sanity check (usefulness, proportional complexity, conflicting evidence), then propose `READY FOR ACCEPTANCE`, conditional acceptance, continue, or `BLOCKED`. Owner closes Major Gates and approves exceptions; never auto-close with unmet mandatory criteria or auto-start the next Major Gate.
- Reference states: `PROPOSED`, `APPROVED`, `IN PROGRESS`, `PAUSED`, `BLOCKED`, `READY FOR ACCEPTANCE`, `CLOSED`, `CLOSED — CONDITIONALLY ACCEPTED`.

## 6. Antigravity Continuity & Navigation Hub Sync Policy

- **Two-layer continuity (no duplicate checkpoints):**
  - **Session anchor (`STATE.md`):** use `<artifactDirectoryPath>/STATE.md` (<= 15 lines, maintained with `context-watchdog`) for intra-session compaction protection and quick session handoffs.
  - **Project handover (`docs/HANDOVER.md` or designated checkpoint file):** use for multi-session Gate continuity containing Gate state, valid Owner decisions, verified state + evidence/limits, open assumptions/risks/blockers, unfinished changes/cleanup, and exact next steps + unverified items. Verify writes when saving to disk; otherwise emit handover in chat.
- **Navigation Hub Policy (strict token/noise control):** if the project uses a Hub (Notion, wiki, `docs/index.md`, Drive), keep it as a thin pointer map (goal, latest synced Major Gate, handover/checkpoint path, authoritative sources) — never mirror live logs, source, secrets, or interim checkpoints.
- **Default sync cadence:** sync the Navigation Hub **ONLY when closing a Major Gate** (never on individual tests, bug fixes, mid-Gate checkpoints, or routine session ends; sole exception: fixing a broken pointer/path when authorized). For Notion Hubs, also honor the strict on-demand trigger in `MEMORY.md` and record `pending sync` if write access is unavailable.

## 7. End-of-Session Reporting

- **Direct Task:** short single-part report (what changed, verification evidence, limits).
- **Significant Execution Session or Gate Closure:** split into two non-repetitive parts (may share the checkpoint/handover doc when complete):
  1. **Technical / Execution Report:** goal/scope, changes, evidence/validation, errors/assumptions/unscripted decisions, limits, Gate state, checkpoint/handover path + save confirmation, and any `pending sync`.
  2. **Owner Summary (mandatory):** plain-language status, what was solved and how well it meets the need, outcome/risk assessment, next step with rationale, and only the decisions truly requiring Owner input (never re-ask delegated scope).
