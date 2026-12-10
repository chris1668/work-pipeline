# AGENTS.md - Work Pipeline Public Engine Operating Rules

This repository is the **100% generic, public Work Pipeline engine** (`work_cli.py`, `core/`, `adapters/`, `modules/`, `profiles/_example_org/`). Private organization profiles live in separate gitignored sub-repositories under `profiles/<org>/`.

## Core Engineering Rules
1. **Zero Public Leaks (DLP Enforced):** Never hardcode employer, district, school, personal domain, or username strings in this repo. All org-specific names, coordinates, and overrides belong strictly in private profile overlays.
2. **K-12 Data Stays Offline:** Never send live tickets, staff names, student info, or internal KB content to cloud models. Local drafting and extraction run strictly against local Ollama (`127.0.0.1:11434`) through `core/privacy_gate.py`.
3. **Verify Every Change:** Always compile edited Python modules (`python -m py_compile`) and pass `python work_cli.py dispatch selftest` before finishing.
4. **Preserve Audience Firewall & Auth Guards:** Never expose internal KB notes in staff-safe drafts, and never weaken `X-Dispatch-Token` or `X-Geo-Token` authentication checks in `modules/work_dispatch/server.py`.

## Autonomous Execution, Decision Gates & Safety Gates (T3 Code / Antigravity / Claude)
1. **Execute End-to-End Without Asking:** Read repo files, design minimal modular changes, edit code, run `python -m py_compile`, run repository selftests (`work_cli.py dispatch selftest` or `fleet-ctl doc-check`), and iteratively fix your own syntax or test failures until green.
2. **Pause for Decision Gates (Multiple Valid Paths):** Stop and present 2-3 crisp options with a clear recommendation whenever there is an architectural fork, UX/workflow trade-off, new dependency choice, or ambiguous scope.
3. **Pause for Explicit Approval (Safety Gates):** NEVER silently modify Windows Scheduled Tasks, Windows Services, Firewall/BitLocker/Tailscale/Cloudflare DNS rules, delete user data, uninstall applications, or run `git push` without explicit user sign-off. For background/remote mutations, stage a proposal via the local Hermes MCP (`propose_hermes_action`) so Signal approval (`YES <id>`) governs execution.
4. **Hard Privacy & DLP Wall:** Keep all org-specific, personal, or K-12 ticket/staff data strictly inside local gitignored overlays or offline Ollama (`127.0.0.1:11434`). Never read live K-12 runtime JSON (`daily_state.json`, `location_log.json`, `local_override.json`) in cloud-backed coding threads, and never write org/domain/username strings into public repos.
5. **Finish With Verification:** Always summarize (a) files changed, (b) exact verification commands & pass/fail results, and (c) any remaining decision or push approval needed.
