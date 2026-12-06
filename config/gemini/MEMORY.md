# Cross-Session Memory (Antigravity)

Read on demand when a task needs cross-session project, tool, or Notion context. Never write, update, or delete this file without explicit user approval (`agent.C4`).

## Working Profile & Preferences
- Prefer Vietnamese for complex, strategic, or project reports; keep explicit scope boundaries and review bundles on multi-step work.
- Apply authorization boundaries from the current task rather than assuming earlier grants carry over.
- Clearly separate verified runtime evidence from inherited history or synthetic/static test results.

## Projects & Verified Paths
- **MechaPilot:** `C:\Users\ADMIN\Projects\MechaPilot` (contains `.codegraph/`, `AGENTS.md`, and `docs/HANDOVER.md`). Do not confuse with similarly named OneDrive folders. Historical handover/review bundles live under `D:\Hoc_hanh\MechaPilot\Handovers`. Always verify the live working tree and current `docs/HANDOVER.md` before continuing.
- **language-learn:** `C:\Users\ADMIN\Projects\language-learn` (contains `AGENTS.md`; sibling feature/worktree directories also exist under `C:\Users\ADMIN\Projects\language-learn-*`).

## Local Tools & MCP Notes
- **CodeGraph & Proteus:** configured natively in Antigravity MCP.
- **Kanzo (local Kanban + MCP):** `0.4.3` installed at `C:\Users\ADMIN\.cargo\bin\kanzo.exe` (Web UI `http://localhost:4242`, SQLite `C:\Users\ADMIN\kanzo\kanzo.db`, local-only/no auth); registered in Antigravity and Codex MCP for multi-step coding tasks (see `C:\Users\ADMIN\.ai-bridge\BRIDGE.md`).
- **Tinkercad Circuits Local:** packaged as Antigravity plugin `tinkercad-circuits-local` (`C:\Users\ADMIN\.gemini\config\plugins\tinkercad-circuits-local\`) backed by `C:\Users\ADMIN\mcp\netchuu-tinkercad-circuits-mcp\dist\index.js` and shared Chrome profile `C:\Users\ADMIN\.tinkercad-circuits-mcp\profile`. Use sequentially across AI clients — finish and release one client before switching, and never kill another client's browser. Historical evaluation reports live under `C:\Users\ADMIN\Documents\TinkercadMCP\`.
- **Playwright Standalone (reference only):** Antigravity uses its native browser tools (`browser` subagent, `chrome-devtools-plugin`, `browser-act`) by default instead of migrating Codex Playwright MCP. Legacy handover doc: `C:\Users\ADMIN\Documents\PlaywrightMCP\HANDOVER.md`.

## Handover Schema (for long or paused work)
- Propose a checkpoint/handover only when it adds clear value or at phase transitions (never repeat warnings).
- Required fields: verified facts, approved decisions, open assumptions, current state, risks, unfinished items, next steps, and an explicit split between inspected files/docs vs unverified areas.

## Notion & Dương Sandbox (Strict On-Demand Trigger)
- **Zero unsolicited calls:** never call Notion MCP tools unless the user explicitly requests Notion work or mentions **"Dương Sandbox"**. Never fetch Notion pages during unrelated coding or Q&A tasks.
- **Dương Sandbox workflow (reconciled 2026-12-01):** platform-agnostic System Context & Governance Hub under **NTD · Dashboard** (`416f7a5d8cd981cf8782fda490d1111c`); Primary is strictly no-write (writes allowed only in Dương Sandbox with explicit user scope). When explicitly working inside Dương Sandbox on Notion, read [10 · Dữ liệu & hướng dẫn](https://app.notion.com/p/416f7a5d8cd981b6b518d2cb03687c32) (`416f7a5d8cd981b6b518d2cb03687c32`) **at most once per session** and follow the matching route (do not bulk-load subpages or DƯƠNG OS by default). This page supplements workflow only and never overrides core safety/accuracy rules — if a conflict arises, report it instead of choosing silently; if unreadable, state so and do not guess.
- **Reconciled Notion IDs (2026-12-01):** Playwright Standalone handover copy `427f7a5d8cd981f59bb3cd563e618f50` is **live** under `NTD · Dashboard / 10 · Dữ liệu & hướng dẫn / Dự án / Playwright Standalone` (mirrors local canonical `C:\Users\ADMIN\Documents\PlaywrightMCP\HANDOVER.md`; enforces one browser workflow at a time on Chrome `Default` — do not treat Notion snapshot as live runtime state). Legacy Draft dashboard ID `416951cddab281a18cb1d8ff76370b98` returned `404 object_not_found` from this Notion MCP integration (deleted, superseded by `NTD · Dashboard` `416f7a5d8cd981cf8782fda490d1111c`, or outside current integration access — do not use as an active target).

## Parallel Ecosystem & AI Bridge
- **Operating mode:** parallel human-coordinated use with **ChatGPT Chat** (`AkiMCP`/RDC + Notion; free unlimited chat quota used for framing, spec refinement, independent cross-model `Review 2`/audits, and DƯƠNG OS routines) and **Codex CLI** (`0.172.0`), while **Antigravity** handles multi-file coding, `CodeGraph`, `Proteus`, `Tinkercad`, and Google Workspace.
- **File Bridge:** `C:\Users\ADMIN\.ai-bridge\` (`BRIDGE.md` + `handoffs/` + `reviews/`) is a temporary transfer desk only; durable truth stays in repo Git (`AGENTS.md`, `docs/HANDOVER.md`) and Notion Dương Sandbox. Never write secrets, API keys, tokens, cookies, or sensitive PII into bridge files.
- **Compliance & resource locks:** calling unmodified official CLIs (`codex exec` from Antigravity, e.g. read-only `Review 2`; `agy -p` from ChatGPT/`AkiMCP`) is permitted for single-user personal workflows — never extract/reuse OAuth tokens outside the official binary, never use either CLI as a raw model proxy, default cross-CLI calls to read-only unless writes are authorized, and never edit the same Git working tree or share Chrome `Default` / Tinkercad profiles concurrently across AI clients.
