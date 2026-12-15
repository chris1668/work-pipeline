# WorkPipeline

Modular, privacy-first IT operations & knowledge-base automation framework.

## Architecture (Core + Employer Cartridge)
- **Public Engine (`work-pipeline`)**: `work_cli.py`, `core/`, `adapters/`, `modules/work_kb/`, `modules/work_dispatch/`, `modules/creator_maker/`, `profiles/_example_org/`, and `profiles/creator_maker/`.
- **Private Employer Overlay (`profiles/<org>/`)**: Kept in a separate private Git repository (gitignored from the public engine) containing org-specific templates, site routing rules, and DLP policies. Personal overrides (`local_override.json`), live tokens (`.dispatch_token`), daily ticket caches (`daily_state.json`), and local SQLite mirrors (`kb_index.db`) stay strictly gitignored everywhere.

## Quick Start
1. Copy `profiles/_example_org/` to `profiles/<your_org>/` and customize (or inspect `profiles/creator_maker/` for the zero-daemon creator & 3D maker workstation profile).
2. Create `active_profile.json` with `{"active_profile": "<your_org>"}`.
3. Run `python work_cli.py dispatch selftest`, `python work_cli.py creator selftest`, or `python work_cli.py dispatch serve`.
