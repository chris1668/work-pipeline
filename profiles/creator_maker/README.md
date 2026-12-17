# `creator_maker` Workstation Profile (`WorkPipeline`)

Modular, zero-daemon (`0 MB` idle RAM) workstation profile and tooling catalog for digital content creators, technical educators, and 3D/CAD makers.

## Architecture & Overlay Boundaries
- **Public Profile Overlay (`profiles/creator_maker/`):** Strictly zero-PII (`enforce_zero_pii: true`). Local machine overrides (`local_override.json`), generated WinGet exports (`outputs/`), and live tokens stay gitignored.
- **Off-`C:` Storage Isolation (`D:\Creator-Assets`):** Prevents 4K captures, FFmpeg proxy renders, DaVinci Resolve caches, and 3D STL/Blender libraries from saturating the OS drive.
  - `01_Inbox_Captures/` (`obs/`, `audio/`, `imports/`)
  - `02_Active_Projects/` (`<slug>/{raw,edits,scripts,exports}/`)
  - `03_Asset_Library/` (`video_broll/`, `graphics_svg/`, `3d_models_stl/`, `audio_sfx/`, `templates/`)
  - `04_Ready_Downstream/` (`youtube_video/`, `short_clip/`, `kb_article/`, `marketing_kit/`, `maker_release/`, `pipeline_queue.json`, `HANDOFF_BRIEF.md`)
  - `90_Scratch_Cache/` (`ffmpeg_proxies/`, `kdenlive/`, `resolve/`, `blender/`, `krita/`, `audacity/`, `digikam_db/`, `app_configs/`)
  - `99_Archive/` (cold finished bundles ready for NAS or Wave 5 server DAM import)
- **Zero-Daemon Sidecar DAM:** Uses portable TagSpaces-compatible `.ts/<filename>.json` sidecars and `[tag1 tag2]` filename tags so Python AI pipelines inspect media on demand with `0 MB` background daemon overhead.

## CLI Quick Reference (`work creator ...`)
```powershell
python work_cli.py creator catalog
python work_cli.py creator init-workspace
python work_cli.py creator configure-apps              # Stage GPU + off-C: scratch configs (add --apply to patch existing INI/CFGs w/ .bak)
python work_cli.py creator export-winget --include-optional
python work_cli.py creator project-new my-demo --title "Demo Video" --purpose youtube --channels youtube kb
python work_cli.py creator tag D:\Creator-Assets\02_Active_Projects\my-demo\exports\cut.mp4 --tags "tutorial gpu" --purpose youtube --status ready --project my-demo
python work_cli.py creator handoff                     # Emits privacy-audited pipeline_queue.json + HANDOFF_BRIEF.md
python work_cli.py creator audit --probe-installed --json
python work_cli.py creator selftest
```
