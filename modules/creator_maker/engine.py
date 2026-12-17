"""Zero-daemon Digital Creator & Maker workstation catalog, off-C: guard, TagSpaces sidecars & downstream handoff."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from typing import Any

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.privacy_gate import scan_and_sanitize

VALID_PURPOSES = ("youtube", "kb", "marketing", "maker", "broll")
VALID_STATUSES = ("raw", "wip", "edited", "approved", "ready", "archived")
READY_HANDOFF_STATUSES = {"edited", "approved", "ready"}

MEDIA_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "video": (".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".kdenlive", ".drp"),
    "image": (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".kra", ".psd", ".xmp"),
    "vector": (".svg", ".eps", ".pdf", ".ai"),
    "model_3d": (".stl", ".step", ".stp", ".3mf", ".blend", ".scad", ".fcstd", ".obj", ".fbx", ".glb", ".gcode"),
    "audio": (".wav", ".flac", ".mp3", ".ogg", ".aac", ".m4a", ".mid", ".midi", ".aup3"),
    "document": (".md", ".txt", ".html", ".htm", ".json", ".csv", ".yaml", ".yml"),
}

_EXT_TO_KIND: dict[str, str] = {
    ext: kind for kind, exts in MEDIA_EXTENSIONS.items() for ext in exts
}

_TOOL_BINARIES: dict[str, tuple[str, ...]] = {
    "OBSProject.OBSStudio": ("obs64", "obs"),
    "KDE.Kdenlive": ("kdenlive",),
    "Gyan.FFmpeg": ("ffmpeg",),
    "BlackmagicDesign.DaVinciResolve": ("resolve",),
    "KDE.Krita": ("krita",),
    "Inkscape.Inkscape": ("inkscape",),
    "BlenderFoundation.Blender": ("blender",),
    "FreeCAD.FreeCAD": ("freecad", "FreeCADCmd"),
    "OpenSCAD.OpenSCAD": ("openscad",),
    "Prusa3D.PrusaSlicer": ("prusa-slicer", "prusa-slicer-console"),
    "Audacity.Audacity": ("audacity",),
    "TagSpaces.TagSpaces": ("tagspaces",),
    "Obsidian.Obsidian": ("obsidian",),
    "KDE.digiKam": ("digikam",),
}


def _now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _load_json(path: pathlib.Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _save_json(path: pathlib.Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def resolve_creator_profile_dir(profile_dir: pathlib.Path | None = None) -> pathlib.Path:
    """Resolve the creator_maker profile cartridge even if another employer profile is active."""
    if profile_dir is not None:
        cand = pathlib.Path(profile_dir)
        if (cand / "tooling_catalog.json").exists():
            return cand
    builtin = REPO_ROOT / "profiles" / "creator_maker"
    if (builtin / "tooling_catalog.json").exists():
        return builtin
    raise FileNotFoundError(f"creator_maker tooling_catalog.json not found under {builtin}")


def load_creator_catalog(profile_dir: pathlib.Path | None = None) -> dict[str, Any]:
    """Load and validate tooling_catalog.json plus optional gitignored local_override.json."""
    cdir = resolve_creator_profile_dir(profile_dir)
    cat_path = cdir / "tooling_catalog.json"
    cat = _load_json(cat_path)
    if not isinstance(cat, dict):
        raise ValueError(f"Invalid JSON object in {cat_path}")
    if int(cat.get("schema_version") or 0) < 1 or cat.get("profile_id") != "creator_maker":
        raise ValueError(f"Invalid creator_maker catalog metadata in {cat_path}")
    if int(cat.get("idle_daemon_ram_mb", -1)) != 0:
        raise ValueError("creator_maker catalog must maintain idle_daemon_ram_mb == 0")
    bundles = cat.get("bundles")
    dirs = cat.get("storage_directories")
    if not isinstance(bundles, dict) or not bundles or not isinstance(dirs, dict) or not dirs:
        raise ValueError("creator_maker catalog requires non-empty bundles and storage_directories")

    for bname, bobj in bundles.items():
        for tool in bobj.get("tools", []):
            if not tool.get("optional", False) and int(tool.get("idle_ram_mb", 0)) != 0:
                raise ValueError(f"Default tool {tool.get('id')} in bundle {bname} must have idle_ram_mb == 0")

    override: dict[str, Any] = {}
    for cand_dir in [cdir, pathlib.Path(profile_dir)] if profile_dir else [cdir]:
        ov_p = cand_dir / "local_override.json"
        if ov_p.exists():
            loaded = _load_json(ov_p, {})
            if isinstance(loaded, dict):
                override.update(loaded)

    eff_root = str(override.get("storage_root") or cat.get("default_storage_root") or r"D:\Creator-Assets")
    out = dict(cat)
    out["resolved_profile_dir"] = str(cdir)
    out["effective_storage_root"] = eff_root
    return out


def validate_storage_root(root_path: pathlib.Path | str, *, allow_system_drive: bool = False) -> tuple[bool, str]:
    """Ensure heavy 4K media, proxy caches, and 3D libraries stay off the OS system drive (C:)."""
    raw = str(root_path or "").strip()
    if not raw:
        return False, "Storage root path cannot be empty."
    if raw.startswith("\\\\"):
        return False, f"Network UNC path '{raw}' is not allowed for active proxy/scratch storage; use a local secondary drive such as D:\\Creator-Assets."

    abs_str = os.path.abspath(raw)
    drive, tail = os.path.splitdrive(abs_str)
    sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/").upper()

    if os.name == "nt":
        if not drive:
            return False, f"Storage root '{raw}' must include a local drive letter (recommended: D:\\Creator-Assets)."
        if tail in ("", "\\", "/"):
            return False, f"Use a dedicated folder rather than drive root '{abs_str}' (recommended: {drive}\\Creator-Assets)."
        if drive.upper() == sys_drive and not allow_system_drive:
            return (
                False,
                f"Blocked system-drive storage root '{abs_str}' ({sys_drive}): heavy video, 3D STL libraries, and proxy caches must reside on a secondary drive like D:\\Creator-Assets (pass --allow-system-drive only for temporary testing).",
            )
    else:
        if pathlib.Path(abs_str) == pathlib.Path("/") and not allow_system_drive:
            return False, "Cannot initialize creator workspace directly at filesystem root '/'."

    msg = (
        f"System-drive path '{abs_str}' explicitly permitted for temporary/override use."
        if (os.name == "nt" and drive.upper() == sys_drive)
        else f"Off-system-drive workspace path '{abs_str}' validated."
    )
    return True, msg


def init_creator_workspace(
    root_path: pathlib.Path | str,
    profile_dir: pathlib.Path | None = None,
    *,
    allow_system_drive: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Scaffold the off-C: Creator-Assets folder tree, TagSpaces root metadata, and app scratch map."""
    cat = load_creator_catalog(profile_dir)
    target = pathlib.Path(os.path.abspath(str(root_path or cat["effective_storage_root"])))
    ok, msg = validate_storage_root(target, allow_system_drive=allow_system_drive)
    if not ok:
        raise ValueError(msg)

    created_dirs: list[str] = []
    planned_dirs: list[pathlib.Path] = [target, target / ".ts"]
    for top_name, meta in cat["storage_directories"].items():
        top_dir = target / top_name
        planned_dirs.append(top_dir)
        planned_dirs.append(top_dir / ".ts")
        for sub in meta.get("subdirs", []):
            planned_dirs.append(top_dir / sub)
            planned_dirs.append(top_dir / sub / ".ts")

    for d in planned_dirs:
        if not d.exists():
            created_dirs.append(str(d))
        if not dry_run:
            d.mkdir(parents=True, exist_ok=True)

    tool_paths: dict[str, dict[str, str]] = {}
    for bname, bobj in cat["bundles"].items():
        for t in bobj.get("tools", []):
            sub = str(t.get("scratch_subdir") or "90_Scratch_Cache")
            tool_paths[t["id"]] = {
                "name": t["name"],
                "bundle": bname,
                "configured_path": str(target / pathlib.Path(sub)),
            }

    files_written: list[str] = []
    if not dry_run:
        tsm_path = target / ".ts" / "tsm.json"
        _save_json(
            tsm_path,
            {
                "appName": "TagSpaces",
                "appVersion": "6.0",
                "folderName": target.name,
                "profile": "creator_maker",
                "createdDate": _now_iso(),
            },
        )
        files_written.append(str(tsm_path))

        paths_file = target / "creator_paths.json"
        _save_json(
            paths_file,
            {
                "schema_version": 1,
                "updated_at": _now_iso(),
                "storage_root": str(target),
                "protect_system_drive": True,
                "idle_daemon_ram_mb": 0,
                "inbox_dir": str(target / "01_Inbox_Captures"),
                "projects_dir": str(target / "02_Active_Projects"),
                "library_dir": str(target / "03_Asset_Library"),
                "downstream_dir": str(target / "04_Ready_Downstream"),
                "scratch_dir": str(target / "90_Scratch_Cache"),
                "archive_dir": str(target / "99_Archive"),
                "tools": tool_paths,
            },
        )
        files_written.append(str(paths_file))

        rules_path = target / "README_STORAGE_RULES.md"
        rules_lines = [
            "# Creator & Maker Workspace Storage Rules",
            "",
            f"- **Workspace Root:** `{target}` (kept off `C:` to protect OS drive & GPU editing bandwidth)",
            "- **Zero Idle Daemon Policy:** Metadata lives inside portable `.ts/<filename>.json` sidecars and `[tag1 tag2]` filename tags (`0 MB` background RAM).",
            "- **Folder Flow:**",
            "  1. `01_Inbox_Captures/` — Raw OBS captures, voiceovers, camera drops awaiting triage.",
            "  2. `02_Active_Projects/` — Self-contained project folders (`raw/`, `edits/`, `scripts/`, `exports/`).",
            "  3. `03_Asset_Library/` — Reusable tagged B-roll, SVGs, 3D STL/SCAD parts, and audio SFX.",
            "  4. `04_Ready_Downstream/` — Privacy-audited final assets + `pipeline_queue.json` & `HANDOFF_BRIEF.md`.",
            "  5. `90_Scratch_Cache/` — Ephemeral FFmpeg proxies, Kdenlive/Resolve/Blender caches (safe to prune).",
            "  6. `99_Archive/` — Cold finished bundles ready for NAS or Wave 5 server DAM import.",
            "",
        ]
        rules_path.write_text("\n".join(rules_lines), encoding="utf-8")
        files_written.append(str(rules_path))

    return {
        "ok": True,
        "root": str(target),
        "validation_message": msg,
        "dry_run": dry_run,
        "created_dir_count": len(created_dirs),
        "created_dirs": created_dirs,
        "files_written": files_written,
        "tool_path_count": len(tool_paths),
    }


def _select_bundle_tools(
    cat: dict[str, Any],
    *,
    bundles: list[str] | None = None,
    include_optional: bool = False,
) -> list[dict[str, Any]]:
    wanted = {b.strip() for b in (bundles or []) if b.strip()}
    selected: list[dict[str, Any]] = []
    for bname, bobj in cat["bundles"].items():
        if wanted and bname not in wanted:
            continue
        for tool in bobj.get("tools", []):
            if tool.get("optional", False) and not include_optional:
                continue
            item = dict(tool)
            item["bundle"] = bname
            selected.append(item)
    return selected


def export_winget_artifacts(
    out_dir: pathlib.Path | str,
    profile_dir: pathlib.Path | None = None,
    *,
    storage_root: str = "",
    bundles: list[str] | None = None,
    include_optional: bool = False,
) -> dict[str, Any]:
    """Export silent WinGet import JSON, DSC YAML, and PowerShell install script (never auto-executes)."""
    cat = load_creator_catalog(profile_dir)
    dest = pathlib.Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    eff_root = storage_root.strip() or cat["effective_storage_root"]
    tools = _select_bundle_tools(cat, bundles=bundles, include_optional=include_optional)
    if not tools:
        raise ValueError("No tools matched the requested bundle filter.")

    flags = list(cat.get("winget_silent_flags") or [
        "--silent",
        "--disable-interactivity",
        "--accept-package-agreements",
        "--accept-source-agreements",
    ])
    flag_str = " ".join(flags)

    winget_json = {
        "$schema": "https://aka.ms/winget-packages.schema.2.0.json",
        "CreationDate": _now_iso(),
        "Sources": [
            {
                "Packages": [{"PackageIdentifier": t["id"]} for t in tools],
                "SourceDetails": {
                    "Argument": "https://cdn.winget.microsoft.com/cache",
                    "Identifier": "Microsoft.Winget.Source_8wekyb3d8bbwe",
                    "Name": "winget",
                    "Type": "Microsoft.PreIndexed.Package",
                },
            }
        ],
    }
    json_path = dest / "winget_import.json"
    _save_json(json_path, winget_json)

    dsc_lines = [
        "# yaml-language-server: $schema=https://aka.ms/configuration-dsc-schema/0.2",
        "properties:",
        "  configurationVersion: 0.2.0",
        "  assertions:",
        "    - resource: Microsoft.Windows.Developer/OsVersion",
        "      directives:",
        "        description: Verify Windows 10/11 workstation host",
        "      settings:",
        "        MinVersion: '10.0.19045'",
        "  resources:",
    ]
    for t in tools:
        safe_res = re.sub(r"[^A-Za-z0-9]+", "_", t["id"]).strip("_")
        scratch_hint = str(pathlib.Path(eff_root) / pathlib.Path(t.get("scratch_subdir") or "90_Scratch_Cache"))
        dsc_lines.extend([
            f"    - resource: Microsoft.WinGet.DSC/WinGetPackage",
            f"      id: install_{safe_res}",
            f"      directives:",
            f"        description: \"{t['name']} ({t['bundle']}) -> scratch {scratch_hint}\"",
            f"        allowPrerelease: false",
            f"      settings:",
            f"        id: {t['id']}",
            f"        source: winget",
        ])
    dsc_path = dest / "creator_maker.dsc.yaml"
    dsc_path.write_text("\n".join(dsc_lines) + "\n", encoding="utf-8")

    ps1_lines = [
        "# PowerShell 5.1+ Silent WinGet Installer Reference for creator_maker Profile",
        "# Generated by WorkPipeline (zero GUI prompts; run manually or via approved fleet bundle)",
        "$ErrorActionPreference = 'Stop'",
        f"$CreatorRoot = '{eff_root}'",
        "$Packages = @(",
    ]
    for t in tools:
        ps1_lines.append(f"    '{t['id']}'  # {t['name']} ({t['bundle']})")
    ps1_lines.extend([
        ")",
        "foreach ($PkgId in $Packages) {",
        "    Write-Host \"[creator_maker] Installing $PkgId (silent)...\"",
        f"    & winget.exe install --id $PkgId --exact {flag_str}",
        "}",
        "",
    ])
    ps1_path = dest / "install_creator_tools.ps1"
    ps1_path.write_text("\n".join(ps1_lines), encoding="utf-8")

    return {
        "ok": True,
        "out_dir": str(dest),
        "storage_root": eff_root,
        "package_count": len(tools),
        "packages": [t["id"] for t in tools],
        "files": {
            "winget_import_json": str(json_path),
            "dsc_yaml": str(dsc_path),
            "install_ps1": str(ps1_path),
        },
    }


def classify_media_kind(path: pathlib.Path | str) -> str:
    """Classify media file extension into creator/maker asset categories."""
    ext = pathlib.Path(path).suffix.lower()
    return _EXT_TO_KIND.get(ext, "other")


def parse_filename_tags(filename: str) -> list[str]:
    """Parse TagSpaces-compatible [tag1 tag2] bracket tags from a filename stem."""
    stem = pathlib.Path(filename).stem
    tags: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"\[([^\]]+)\]", stem):
        for raw_tok in re.split(r"[\s,;]+", match.group(1)):
            tok = raw_tok.strip().lower()
            if tok and tok not in seen:
                seen.add(tok)
                tags.append(tok)
    return tags


def _normalize_tags(tags: list[str] | str) -> list[str]:
    raw_list = re.split(r"[\s,;]+", tags) if isinstance(tags, str) else list(tags)
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_list:
        clean = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(item).strip().lower()).strip("-")
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _sha256_file(path: pathlib.Path) -> tuple[str, int]:
    h = hashlib.sha256()
    total = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
            total += len(chunk)
    return h.hexdigest(), total


def tag_asset(
    target_path: pathlib.Path | str,
    profile_dir: pathlib.Path | None = None,
    *,
    tags: list[str] | str = (),
    purpose: str = "youtube",
    status: str = "raw",
    project_slug: str = "",
    description: str = "",
) -> dict[str, Any]:
    """Privacy-check and write a TagSpaces-compatible .ts/<name>.json sidecar for an asset."""
    fpath = pathlib.Path(target_path)
    if not fpath.exists() or not fpath.is_file():
        raise FileNotFoundError(f"Asset file not found: {fpath}")

    cdir = resolve_creator_profile_dir(profile_dir)
    eff_purpose = str(purpose or "youtube").strip().lower()
    if eff_purpose not in VALID_PURPOSES:
        raise ValueError(f"Invalid purpose '{eff_purpose}'. Valid: {VALID_PURPOSES}")
    eff_status = str(status or "raw").strip().lower()
    if eff_status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{eff_status}'. Valid: {VALID_STATUSES}")

    fn_tags = parse_filename_tags(fpath.name)
    merged_tags = _normalize_tags(list(_normalize_tags(tags)) + fn_tags)
    clean_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(project_slug or "").strip().lower()).strip("-")

    # Fail-closed privacy scan across metadata fields
    combined_meta = "\n".join([fpath.name, clean_slug, description or "", " ".join(merged_tags)])
    meta_priv = scan_and_sanitize(combined_meta, cdir, audience="external")
    if not meta_priv.passed:
        return {
            "ok": False,
            "privacy_passed": False,
            "blockers": meta_priv.blockers,
            "warnings": meta_priv.warnings,
            "path": str(fpath),
        }

    desc_priv = scan_and_sanitize(description or "", cdir, audience="external")
    sha_hex, size_bytes = _sha256_file(fpath)
    media_kind = classify_media_kind(fpath)
    now_str = _now_iso()

    sidecar_dir = fpath.parent / ".ts"
    sidecar_path = sidecar_dir / f"{fpath.name}.json"
    sidecar = {
        "appName": "TagSpaces",
        "appVersion": "6.0",
        "lastUpdated": now_str,
        "tags": [{"title": t, "type": "plain"} for t in merged_tags],
        "description": desc_priv.sanitized_text,
        "x_workpipeline": {
            "schema_version": 1,
            "sha256": sha_hex,
            "size_bytes": size_bytes,
            "media_kind": media_kind,
            "purpose": eff_purpose,
            "status": eff_status,
            "project_slug": clean_slug,
            "privacy_passed": True,
            "privacy_warnings": meta_priv.warnings,
            "wave5_dam_ready": True,
        },
    }
    _save_json(sidecar_path, sidecar)

    return {
        "ok": True,
        "privacy_passed": True,
        "warnings": meta_priv.warnings,
        "asset_path": str(fpath),
        "sidecar_path": str(sidecar_path),
        "media_kind": media_kind,
        "purpose": eff_purpose,
        "status": eff_status,
        "project_slug": clean_slug,
        "tags": merged_tags,
        "sha256": sha_hex,
        "size_bytes": size_bytes,
    }


def scan_asset_index(
    root_path: pathlib.Path | str,
    *,
    tag_filter: str = "",
    purpose_filter: str = "",
    kind_filter: str = "",
    status_filter: str = "",
) -> dict[str, Any]:
    """Run a zero-daemon scan merging .ts/<filename>.json sidecars and filename [tag] metadata."""
    root = pathlib.Path(root_path)
    scan_dirs = ("01_Inbox_Captures", "02_Active_Projects", "03_Asset_Library", "04_Ready_Downstream")
    skip_names = {
        "pipeline_queue.json",
        "HANDOFF_BRIEF.md",
        "project_manifest.json",
        "creator_paths.json",
        "README_STORAGE_RULES.md",
    }

    records: list[dict[str, Any]] = []
    by_kind: dict[str, int] = {}
    by_purpose: dict[str, int] = {}
    by_status: dict[str, int] = {}
    total_bytes = 0
    untagged_inbox = 0

    for sdir_name in scan_dirs:
        sdir = root / sdir_name
        if not sdir.exists():
            continue
        for fpath in sorted(sdir.rglob("*")):
            if not fpath.is_file():
                continue
            if ".ts" in fpath.parts or fpath.name in skip_names:
                continue

            sidecar_path = fpath.parent / ".ts" / f"{fpath.name}.json"
            sc = _load_json(sidecar_path, {}) if sidecar_path.exists() else {}
            if not isinstance(sc, dict):
                sc = {}
            xmeta = sc.get("x_workpipeline") if isinstance(sc.get("x_workpipeline"), dict) else {}

            sc_tags = [
                str(t.get("title") or t)
                for t in (sc.get("tags") or [])
                if (isinstance(t, dict) and t.get("title")) or isinstance(t, str)
            ]
            fn_tags = parse_filename_tags(fpath.name)
            tags = _normalize_tags(sc_tags + fn_tags)
            kind = str(xmeta.get("media_kind") or classify_media_kind(fpath))
            purpose = str(xmeta.get("purpose") or ("broll" if sdir_name == "03_Asset_Library" else "unassigned"))
            status = str(xmeta.get("status") or ("raw" if not sidecar_path.exists() else "wip"))
            size_b = int(xmeta.get("size_bytes") or fpath.stat().st_size)
            proj_slug = str(xmeta.get("project_slug") or "")
            if not proj_slug and sdir_name == "02_Active_Projects":
                rel_parts = fpath.relative_to(sdir).parts
                if len(rel_parts) >= 2:
                    proj_slug = rel_parts[0]

            if sdir_name == "01_Inbox_Captures" and not sidecar_path.exists() and not fn_tags:
                untagged_inbox += 1

            total_bytes += size_b
            by_kind[kind] = by_kind.get(kind, 0) + 1
            by_purpose[purpose] = by_purpose.get(purpose, 0) + 1
            by_status[status] = by_status.get(status, 0) + 1

            rec = {
                "name": fpath.name,
                "rel_path": fpath.relative_to(root).as_posix(),
                "abs_path": str(fpath),
                "sidecar_path": str(sidecar_path) if sidecar_path.exists() else "",
                "has_sidecar": sidecar_path.exists(),
                "tags": tags,
                "media_kind": kind,
                "purpose": purpose,
                "status": status,
                "project_slug": proj_slug,
                "description": str(sc.get("description") or ""),
                "sha256": str(xmeta.get("sha256") or ""),
                "size_bytes": size_b,
            }
            if tag_filter and tag_filter.lower() not in tags:
                continue
            if purpose_filter and purpose_filter.lower() != purpose.lower():
                continue
            if kind_filter and kind_filter.lower() != kind.lower():
                continue
            if status_filter and status_filter.lower() != status.lower():
                continue
            records.append(rec)

    return {
        "ok": True,
        "root": str(root),
        "total_scanned": sum(by_kind.values()),
        "matched_count": len(records),
        "total_bytes": total_bytes,
        "untagged_inbox": untagged_inbox,
        "counts_by_kind": by_kind,
        "counts_by_purpose": by_purpose,
        "counts_by_status": by_status,
        "assets": records,
    }


def scaffold_creator_project(
    root_path: pathlib.Path | str,
    slug: str,
    *,
    title: str,
    purpose: str = "youtube",
    channels: list[str] | None = None,
    allow_system_drive: bool = False,
    profile_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Scaffold a structured project folder under 02_Active_Projects/<slug>/ with shot-list brief."""
    cat = load_creator_catalog(profile_dir)
    cdir = pathlib.Path(cat["resolved_profile_dir"])
    target_root = pathlib.Path(os.path.abspath(str(root_path or cat["effective_storage_root"])))
    ok, msg = validate_storage_root(target_root, allow_system_drive=allow_system_drive)
    if not ok:
        raise ValueError(msg)

    eff_purpose = str(purpose or "youtube").strip().lower()
    if eff_purpose not in VALID_PURPOSES:
        raise ValueError(f"Invalid purpose '{eff_purpose}'. Valid: {VALID_PURPOSES}")
    clean_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(slug or "").strip().lower()).strip("-")
    if not clean_slug:
        raise ValueError("Project slug cannot be empty.")

    clean_channels = [str(c).strip() for c in (channels or [eff_purpose]) if str(c).strip()]
    priv = scan_and_sanitize(f"{clean_slug}\n{title}\n{' '.join(clean_channels)}", cdir, audience="external")
    if not priv.passed:
        raise ValueError("Project metadata blocked by Privacy Gate: " + "; ".join(priv.blockers))

    proj_dir = target_root / "02_Active_Projects" / clean_slug
    for sub in ("raw", "edits", "scripts", "exports", ".ts"):
        (proj_dir / sub).mkdir(parents=True, exist_ok=True)
        (proj_dir / sub / ".ts").mkdir(parents=True, exist_ok=True)

    wf = (cat.get("purpose_workflows") or {}).get(eff_purpose, {})
    manifest = {
        "schema_version": 1,
        "slug": clean_slug,
        "title": title.strip(),
        "purpose": eff_purpose,
        "channels": clean_channels,
        "status": "active",
        "created_at": _now_iso(),
        "downstream_dir": str(wf.get("downstream_dir") or "04_Ready_Downstream"),
        "ai_tasks": list(wf.get("ai_tasks") or []),
    }
    manifest_path = proj_dir / "project_manifest.json"
    _save_json(manifest_path, manifest)

    brief_templates = {
        "youtube": [
            "## Hook & Core Problem",
            "- Audience outcome in 1-2 sentences.",
            "",
            "## Chapters & Capture Checklist",
            "- [ ] Intro / Problem statement",
            "- [ ] Live demo capture (OBS -> `raw/`)",
            "- [ ] Voiceover cleanup & loudness pass",
            "- [ ] Export final cut (`exports/`) & tag with `--status ready`",
        ],
        "kb": [
            "## Summary & Audience Split",
            "- End-user plain-English guide vs. operator verification checklist.",
            "",
            "## Steps & Accessible Screenshots",
            "- [ ] Capture clean screenshots without private data",
            "- [ ] Add descriptive WCAG alt text in sidecar `--notes`",
            "- [ ] Hand off to `work kb ingest` via `04_Ready_Downstream/`",
        ],
        "marketing": [
            "## Core Value Proposition",
            "- Key message, demo hook, and call to action.",
            "",
            "## Deliverables",
            "- [ ] Hero screenshot / SVG diagram",
            "- [ ] 16:9 clip + 9:16 vertical short cut",
        ],
        "maker": [
            "## Parametric CAD & Print Profile",
            "- Source `.scad` / `.fcstd` model, material, nozzle, infill, and tolerances.",
            "",
            "## Bill of Materials & Assembly",
            "- [ ] Fasteners / hardware list",
            "- [ ] Print verification photo & release README",
        ],
        "broll": [
            "## Reusable Stock & B-Roll Clips",
            "- Tag camera angle, FPS, resolution, and topic keywords.",
        ],
    }
    brief_path = proj_dir / "scripts" / "00_brief_and_shotlist.md"
    brief_lines = [
        f"# {title.strip()} ({clean_slug})",
        "",
        f"- **Purpose:** `{eff_purpose}` | **Target Channels:** `{', '.join(clean_channels)}`",
        f"- **Downstream Target:** `{manifest['downstream_dir']}`",
        "",
        *brief_templates.get(eff_purpose, brief_templates["youtube"]),
        "",
    ]
    brief_path.write_text("\n".join(brief_lines), encoding="utf-8")

    return {
        "ok": True,
        "slug": clean_slug,
        "purpose": eff_purpose,
        "project_dir": str(proj_dir),
        "manifest_path": str(manifest_path),
        "brief_path": str(brief_path),
        "validation_message": msg,
    }


def _build_ffmpeg_recipes(asset_rel_path: str, slug_or_stem: str, root_path: pathlib.Path) -> list[str]:
    proxy_dir = root_path / "90_Scratch_Cache" / "ffmpeg_proxies"
    src_arg = str(root_path / asset_rel_path)
    clean_base = re.sub(r"[^a-zA-Z0-9_-]+", "-", slug_or_stem).strip("-") or "clip"
    return [
        f'ffmpeg -hide_banner -i "{src_arg}" -af loudnorm=I=-14:TP=-1.5:LRA=11 -c:v copy "{proxy_dir / (clean_base + "_loudnorm.mp4")}"',
        f'ffmpeg -hide_banner -ss 00:00:05 -i "{src_arg}" -vframes 1 "{proxy_dir / (clean_base + "_thumb.png")}"',
    ]


def build_downstream_handoff(
    root_path: pathlib.Path | str,
    profile_dir: pathlib.Path | None = None,
    *,
    project_slug: str = "",
    purpose_filter: str = "",
    include_raw: bool = False,
) -> dict[str, Any]:
    """Privacy-audit ready creator/maker assets and emit pipeline_queue.json + HANDOFF_BRIEF.md."""
    cat = load_creator_catalog(profile_dir)
    cdir = pathlib.Path(cat["resolved_profile_dir"])
    root = pathlib.Path(os.path.abspath(str(root_path or cat["effective_storage_root"])))

    idx = scan_asset_index(
        root,
        purpose_filter=purpose_filter,
    )

    projects_dir = root / "02_Active_Projects"
    project_manifests: dict[str, dict[str, Any]] = {}
    project_scripts_text: dict[str, str] = {}
    if projects_dir.exists():
        for mf in sorted(projects_dir.glob("*/project_manifest.json")):
            mdata = _load_json(mf, {})
            if isinstance(mdata, dict) and mdata.get("slug"):
                slug = str(mdata["slug"])
                if project_slug and slug != project_slug:
                    continue
                project_manifests[slug] = mdata
                scripts_dir = mf.parent / "scripts"
                if scripts_dir.exists():
                    parts = [
                        sp.read_text(encoding="utf-8-sig", errors="replace")
                        for sp in sorted(scripts_dir.glob("*.md"))
                    ]
                    project_scripts_text[slug] = "\n\n".join(parts)

    ready_packets: list[dict[str, Any]] = []
    blocked_items: list[dict[str, Any]] = []
    raw_skipped_count = 0

    for asset in idx["assets"]:
        if project_slug and asset.get("project_slug") != project_slug:
            continue
        status = str(asset.get("status") or "raw").lower()
        if status not in READY_HANDOFF_STATUSES and not include_raw:
            raw_skipped_count += 1
            continue

        purpose = str(asset.get("purpose") or "youtube").lower()
        if purpose not in VALID_PURPOSES:
            purpose = "youtube"
        wf = (cat.get("purpose_workflows") or {}).get(purpose, {})
        slug = str(asset.get("project_slug") or "")

        audit_blob = "\n".join([
            asset["name"],
            asset["rel_path"],
            asset.get("description") or "",
            " ".join(asset.get("tags") or []),
            project_scripts_text.get(slug, ""),
        ])
        priv = scan_and_sanitize(audit_blob, cdir, audience="external")
        if not priv.passed:
            blocked_items.append({
                "rel_path": asset["rel_path"],
                "project_slug": slug,
                "purpose": purpose,
                "blockers": priv.blockers,
            })
            continue

        packet: dict[str, Any] = {
            "packet_id": f"{purpose}-{pathlib.Path(asset['name']).stem[:24]}",
            "rel_path": asset["rel_path"],
            "media_kind": asset["media_kind"],
            "purpose": purpose,
            "status": status,
            "project_slug": slug,
            "tags": asset["tags"],
            "sha256": asset["sha256"],
            "size_bytes": asset["size_bytes"],
            "downstream_dir": str(wf.get("downstream_dir") or "04_Ready_Downstream"),
            "ai_tasks": list(wf.get("ai_tasks") or []),
            "privacy_passed": True,
            "privacy_warnings": priv.warnings,
            "description": asset.get("description") or "",
        }
        if asset["media_kind"] == "video":
            packet["ffmpeg_recipes"] = _build_ffmpeg_recipes(
                asset["rel_path"],
                slug or pathlib.Path(asset["name"]).stem,
                root,
            )
        if slug in project_manifests:
            packet["project_title"] = project_manifests[slug].get("title", slug)
            packet["channels"] = project_manifests[slug].get("channels", [])
        ready_packets.append(packet)

    downstream_dir = root / "04_Ready_Downstream"
    downstream_dir.mkdir(parents=True, exist_ok=True)
    queue_payload = {
        "schema_version": 1,
        "generated_at": _now_iso(),
        "storage_root": str(root),
        "profile_id": "creator_maker",
        "project_count": len(project_manifests),
        "ready_count": len(ready_packets),
        "blocked_count": len(blocked_items),
        "raw_skipped_count": raw_skipped_count,
        "ready_packets": ready_packets,
        "blocked_items": blocked_items,
    }
    queue_path = downstream_dir / "pipeline_queue.json"
    _save_json(queue_path, queue_payload)

    brief_lines = [
        "# Creator & Maker Downstream AI Pipeline Handoff",
        "",
        f"- **Generated:** `{queue_payload['generated_at']}` | **Workspace:** `{root}`",
        f"- **Ready Packets:** `{len(ready_packets)}` | **Blocked (Privacy Gate):** `{len(blocked_items)}` | **Raw/WIP Skipped:** `{raw_skipped_count}`",
        "",
        "## Ready Downstream Task Packets",
    ]
    if not ready_packets:
        brief_lines.append("- *(none ready yet — tag edited/ready assets with `work creator tag <file> --status ready`)*")
    else:
        for pkt in ready_packets:
            brief_lines.append(
                f"- **`{pkt['packet_id']}`** [`{pkt['purpose']}` | `{pkt['media_kind']}` | `{pkt['status']}`] — `{pkt['rel_path']}` -> `{pkt['downstream_dir']}` (tasks: `{', '.join(pkt['ai_tasks'])}`)"
            )
            if pkt.get("description"):
                brief_lines.append(f"  - Summary: {pkt['description']}")
            if pkt.get("ffmpeg_recipes"):
                brief_lines.append(f"  - FFmpeg Recipe: `{pkt['ffmpeg_recipes'][0]}`")
    if blocked_items:
        brief_lines.extend(["", "## Blocked by Privacy Gate (Action Required)"])
        for blk in blocked_items:
            brief_lines.append(f"- `{blk['rel_path']}`: {'; '.join(blk['blockers'])}")

    brief_path = downstream_dir / "HANDOFF_BRIEF.md"
    brief_path.write_text("\n".join(brief_lines) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "queue_path": str(queue_path),
        "brief_path": str(brief_path),
        "project_count": len(project_manifests),
        "ready_count": len(ready_packets),
        "blocked_count": len(blocked_items),
        "raw_skipped_count": raw_skipped_count,
        "ready_packets": ready_packets,
        "blocked_items": blocked_items,
    }


def probe_gpu_acceleration() -> dict[str, Any]:
    """Probe local GPU encoders and acceleration capabilities without starting any daemon."""
    ffmpeg_path = shutil.which("ffmpeg")
    nvidia_smi_path = shutil.which("nvidia-smi")
    encoders: list[str] = []
    gpu_names: list[str] = []

    if ffmpeg_path:
        try:
            proc = subprocess.run(
                [ffmpeg_path, "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if proc.returncode == 0:
                candidates = (
                    "h264_nvenc",
                    "hevc_nvenc",
                    "av1_nvenc",
                    "h264_amf",
                    "hevc_amf",
                    "h264_qsv",
                    "hevc_qsv",
                )
                out_text = proc.stdout or ""
                for enc in candidates:
                    if re.search(rf"\b{re.escape(enc)}\b", out_text):
                        encoders.append(enc)
        except Exception:
            pass

    if nvidia_smi_path:
        try:
            proc = subprocess.run(
                [nvidia_smi_path, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if proc.returncode == 0 and proc.stdout:
                for line in proc.stdout.splitlines():
                    clean = line.strip()
                    if clean:
                        gpu_names.append(clean)
        except Exception:
            pass

    if any(e.endswith("_nvenc") for e in encoders) or gpu_names:
        vendor = "nvidia"
        vcodec = "h264_nvenc" if "h264_nvenc" in encoders else "libx264"
        hwaccel = "cuda"
        cycles_device = "OPTIX" if any("rtx" in g.lower() for g in gpu_names) else "CUDA"
        obs_encoder = "jim_nvenc"
    elif any(e.endswith("_amf") for e in encoders):
        vendor = "amd"
        vcodec = "h264_amf"
        hwaccel = "d3d11va"
        cycles_device = "HIP"
        obs_encoder = "amd_amf_h264"
    elif any(e.endswith("_qsv") for e in encoders):
        vendor = "intel"
        vcodec = "h264_qsv"
        hwaccel = "qsv"
        cycles_device = "ONEAPI"
        obs_encoder = "obs_qsv11"
    else:
        vendor = "cpu_fallback"
        vcodec = "libx264"
        hwaccel = "none"
        cycles_device = "NONE"
        obs_encoder = "obs_x264"

    return {
        "ffmpeg_available": bool(ffmpeg_path),
        "nvidia_smi_available": bool(nvidia_smi_path),
        "gpu_devices": gpu_names,
        "detected_hw_encoders": encoders,
        "recommended_vendor": vendor,
        "recommended_vcodec": vcodec,
        "recommended_hwaccel": hwaccel,
        "cycles_device": cycles_device,
        "obs_encoder": obs_encoder,
    }


def _upsert_ini_sections(raw_text: str, updates: dict[str, dict[str, str]]) -> str:
    """Idempotently update [Section] key=value pairs in INI/CFG text while preserving unrelated entries."""
    lines = raw_text.splitlines() if raw_text else []
    pending: dict[str, dict[str, str]] = {
        sec: dict(kv) for sec, kv in updates.items()
    }
    out_lines: list[str] = []
    cur_sec: str | None = None

    def _flush_section(sec_name: str | None) -> None:
        if sec_name and sec_name in pending and pending[sec_name]:
            for k, v in pending[sec_name].items():
                out_lines.append(f"{k}={v}")
            pending[sec_name].clear()

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            _flush_section(cur_sec)
            cur_sec = stripped[1:-1].strip()
            out_lines.append(line)
            continue
        if cur_sec and cur_sec in pending and "=" in line and not stripped.startswith(("#", ";")):
            key = line.split("=", 1)[0].strip()
            if key in pending[cur_sec]:
                out_lines.append(f"{key}={pending[cur_sec].pop(key)}")
                continue
        out_lines.append(line)

    _flush_section(cur_sec)

    for sec, kv in pending.items():
        if not kv:
            continue
        if out_lines and out_lines[-1].strip() != "":
            out_lines.append("")
        out_lines.append(f"[{sec}]")
        for k, v in kv.items():
            out_lines.append(f"{k}={v}")

    return "\n".join(out_lines) + "\n"


def configure_gpu_and_scratch(
    root_path: pathlib.Path | str = "",
    profile_dir: pathlib.Path | None = None,
    *,
    apply: bool = False,
    allow_system_drive: bool = False,
    app_data_root: pathlib.Path | str | None = None,
    local_app_data_root: pathlib.Path | str | None = None,
) -> dict[str, Any]:
    """Generate off-C: GPU acceleration & scratch-disk configs; optionally patch existing app INI/CFGs with .bak backups."""
    cat = load_creator_catalog(profile_dir)
    target = pathlib.Path(os.path.abspath(str(root_path or cat["effective_storage_root"])))
    ok, msg = validate_storage_root(target, allow_system_drive=allow_system_drive)
    if not ok:
        raise ValueError(msg)

    gpu = probe_gpu_acceleration()
    cfg_dir = target / "90_Scratch_Cache" / "app_configs"
    cfg_dir.mkdir(parents=True, exist_ok=True)

    obs_rec_dir = target / "01_Inbox_Captures" / "obs"
    ffmpeg_dir = target / "90_Scratch_Cache" / "ffmpeg_proxies"
    kdenlive_dir = target / "90_Scratch_Cache" / "kdenlive"
    resolve_dir = target / "90_Scratch_Cache" / "resolve"
    blender_dir = target / "90_Scratch_Cache" / "blender"
    krita_dir = target / "90_Scratch_Cache" / "krita"
    audacity_dir = target / "90_Scratch_Cache" / "audacity"
    digikam_dir = target / "90_Scratch_Cache" / "digikam_db"

    for d in (obs_rec_dir, ffmpeg_dir, kdenlive_dir, resolve_dir, blender_dir, krita_dir, audacity_dir, digikam_dir):
        d.mkdir(parents=True, exist_ok=True)

    staged_files: dict[str, str] = {}

    ffmpeg_ps1 = cfg_dir / "ffmpeg_hwaccel_env.ps1"
    hw_line = f"-hwaccel {gpu['recommended_hwaccel']} " if gpu["recommended_hwaccel"] != "none" else ""
    ffmpeg_ps1.write_text(
        "\n".join([
            "# Zero-daemon FFmpeg GPU & off-C: scratch preset (creator_maker)",
            f"$env:CREATOR_ASSETS_ROOT = '{target}'",
            f"$env:CREATOR_FFMPEG_PROXY_DIR = '{ffmpeg_dir}'",
            f"$env:CREATOR_FFMPEG_VCODEC = '{gpu['recommended_vcodec']}'",
            f"$env:CREATOR_FFMPEG_HWACCEL_ARGS = '{hw_line.strip()}'",
            "",
        ]),
        encoding="utf-8",
    )
    staged_files["ffmpeg_ps1"] = str(ffmpeg_ps1)

    obs_updates = {
        "SimpleOutput": {
            "FilePath": obs_rec_dir.as_posix(),
            "RecFormat2": "mkv",
            "RecEncoder": gpu["obs_encoder"],
        },
        "AdvOut": {
            "RecFilePath": obs_rec_dir.as_posix(),
            "RecFormat2": "mkv",
            "RecEncoder": gpu["obs_encoder"],
        },
    }
    obs_snippet = cfg_dir / "obs_paths_and_encoder.ini"
    obs_snippet.write_text(_upsert_ini_sections("", obs_updates), encoding="utf-8")
    staged_files["obs_ini_snippet"] = str(obs_snippet)

    kdenlive_updates = {
        "env": {
            "defaultprojectfolder": (target / "02_Active_Projects").as_posix(),
            "videothumbnails": "true",
            "audiothumbnails": "true",
            "proxy_folder": kdenlive_dir.as_posix(),
            "capturefolder": obs_rec_dir.as_posix(),
        },
        "misc": {
            "enable_gpu": "true" if gpu["recommended_vendor"] != "cpu_fallback" else "false",
            "bypass_codec_check": "false",
        },
    }
    kdenlive_snippet = cfg_dir / "kdenliverc.snippet"
    kdenlive_snippet.write_text(_upsert_ini_sections("", kdenlive_updates), encoding="utf-8")
    staged_files["kdenlive_snippet"] = str(kdenlive_snippet)

    krita_updates = {
        "General": {
            "swaplocation": krita_dir.as_posix(),
            "useOpenGL": "true",
            "OpenGLRenderer": "auto",
        },
    }
    krita_snippet = cfg_dir / "kritarc.snippet"
    krita_snippet.write_text(_upsert_ini_sections("", krita_updates), encoding="utf-8")
    staged_files["krita_snippet"] = str(krita_snippet)

    audacity_updates = {
        "Directories": {
            "TempDir": str(audacity_dir),
        },
    }
    audacity_snippet = cfg_dir / "audacity.cfg.snippet"
    audacity_snippet.write_text(_upsert_ini_sections("", audacity_updates), encoding="utf-8")
    staged_files["audacity_snippet"] = str(audacity_snippet)

    blender_py = cfg_dir / "blender_cycles_gpu.py"
    blender_py.write_text(
        "\n".join([
            "# Run on-demand: blender --background --python blender_cycles_gpu.py",
            "import bpy",
            "prefs = bpy.context.preferences",
            f"prefs.filepaths.temporary_directory = r'{blender_dir}'",
            "cycles_addon = prefs.addons.get('cycles')",
            "if cycles_addon is not None:",
            f"    cycles_addon.preferences.compute_device_type = '{gpu['cycles_device']}'",
            "    cycles_addon.preferences.get_devices()",
            "    for dev in cycles_addon.preferences.devices:",
            "        dev.use = dev.type != 'CPU'",
            "bpy.ops.wm.save_userpref()",
            "",
        ]),
        encoding="utf-8",
    )
    staged_files["blender_py"] = str(blender_py)

    roaming_base = pathlib.Path(app_data_root) if app_data_root else pathlib.Path(os.environ.get("APPDATA", ""))
    local_base = pathlib.Path(local_app_data_root) if local_app_data_root else pathlib.Path(os.environ.get("LOCALAPPDATA", ""))

    live_targets: list[tuple[str, pathlib.Path, dict[str, dict[str, str]]]] = []
    if str(roaming_base):
        obs_profiles = roaming_base / "obs-studio" / "basic" / "profiles"
        if obs_profiles.exists():
            for ini_p in sorted(obs_profiles.glob("*/basic.ini")):
                live_targets.append((f"obs:{ini_p.parent.name}", ini_p, obs_updates))
        live_targets.append(("audacity", roaming_base / "audacity" / "audacity.cfg", audacity_updates))
        live_targets.append(("kdenlive_roaming", roaming_base / "kdenlive" / "kdenliverc", kdenlive_updates))
    if str(local_base):
        live_targets.append(("kdenlive_local", local_base / "kdenliverc", kdenlive_updates))
        live_targets.append(("krita", local_base / "kritarc", krita_updates))

    applied_files: list[dict[str, str]] = []
    skipped_not_installed: list[str] = []

    for app_key, cfg_file, updates in live_targets:
        if not cfg_file.exists():
            skipped_not_installed.append(f"{app_key} ({cfg_file})")
            continue
        if not apply:
            continue
        orig_text = cfg_file.read_text(encoding="utf-8-sig", errors="replace")
        bak_path = cfg_file.with_name(f"{cfg_file.name}.bak")
        if not bak_path.exists():
            bak_path.write_text(orig_text, encoding="utf-8")
        new_text = _upsert_ini_sections(orig_text, updates)
        cfg_file.write_text(new_text, encoding="utf-8")
        applied_files.append({
            "app": app_key,
            "config_path": str(cfg_file),
            "backup_path": str(bak_path),
        })

    manifest_path = cfg_dir / "creator_gpu_scratch.json"
    manifest_payload = {
        "schema_version": 1,
        "updated_at": _now_iso(),
        "storage_root": str(target),
        "idle_daemon_ram_mb": 0,
        "apply_mode": bool(apply),
        "gpu": gpu,
        "scratch_paths": {
            "obs_recordings": str(obs_rec_dir),
            "ffmpeg_proxies": str(ffmpeg_dir),
            "kdenlive": str(kdenlive_dir),
            "davinci_resolve": str(resolve_dir),
            "blender": str(blender_dir),
            "krita": str(krita_dir),
            "audacity": str(audacity_dir),
            "digikam_db": str(digikam_dir),
        },
        "staged_files": staged_files,
        "applied_files": applied_files,
        "skipped_not_installed": skipped_not_installed,
    }
    _save_json(manifest_path, manifest_payload)
    staged_files["manifest_json"] = str(manifest_path)

    return {
        "ok": True,
        "storage_root": str(target),
        "validation_message": msg,
        "apply_mode": bool(apply),
        "gpu": gpu,
        "manifest_path": str(manifest_path),
        "staged_files": staged_files,
        "applied_files": applied_files,
        "skipped_not_installed": skipped_not_installed,
    }


def audit_workstation_profile(
    profile_dir: pathlib.Path | None = None,
    *,
    root_path: pathlib.Path | str | None = None,
    probe_installed: bool = False,
) -> dict[str, Any]:
    """Validate catalog schema, 0 MB idle guarantee, off-C: path guard, and optional installed binaries."""
    cat = load_creator_catalog(profile_dir)
    cdir = pathlib.Path(cat["resolved_profile_dir"])
    eff_root = pathlib.Path(os.path.abspath(str(root_path or cat["effective_storage_root"])))
    off_c_ok, off_c_msg = validate_storage_root(eff_root, allow_system_drive=False)

    priv_path = cdir / "privacy_policy.json"
    priv_ok = priv_path.exists() and bool((_load_json(priv_path, {}) or {}).get("enforce_zero_pii"))

    all_tools = _select_bundle_tools(cat, include_optional=True)
    req_tools = _select_bundle_tools(cat, include_optional=False)

    installed_probe: dict[str, bool] = {}
    if probe_installed:
        for t in all_tools:
            bins = _TOOL_BINARIES.get(t["id"], ())
            installed_probe[t["id"]] = any(shutil.which(b) is not None for b in bins)
        installed_probe["winget"] = shutil.which("winget") is not None

    req_dirs = [eff_root / k for k in cat["storage_directories"]]
    ws_init = eff_root.exists() and all(d.exists() for d in req_dirs)

    issues: list[str] = []
    if not off_c_ok:
        issues.append(off_c_msg)
    if not priv_ok:
        issues.append("creator_maker/privacy_policy.json missing or enforce_zero_pii is false.")

    return {
        "ok": len(issues) == 0,
        "profile_id": cat["profile_id"],
        "resolved_profile_dir": str(cdir),
        "idle_daemon_ram_mb": cat["idle_daemon_ram_mb"],
        "storage_root": str(eff_root),
        "storage_root_off_c": off_c_ok,
        "storage_root_message": off_c_msg,
        "workspace_initialized": ws_init,
        "privacy_policy_enforced": priv_ok,
        "tool_count": len(req_tools),
        "optional_tool_count": len(all_tools) - len(req_tools),
        "installed_probe": installed_probe,
        "issues": issues,
    }


def run_creator_selftest() -> int:
    """Deterministic zero-network selftest verifying catalog, off-C: guard, TagSpaces sidecars, DLP & handoff."""
    cdir = resolve_creator_profile_dir()
    cat = load_creator_catalog(cdir)
    assert cat["idle_daemon_ram_mb"] == 0, "Idle daemon RAM must be 0 MB"

    # 1. Privacy Gate & profile DLP validation across creator_maker files
    priv_cfg = _load_json(cdir / "privacy_policy.json", {})
    assert priv_cfg.get("enforce_zero_pii") is True, "creator_maker privacy_policy.json must enforce zero PII"
    for p in list(cdir.rglob("*")) + [pathlib.Path(__file__).resolve().parent / "cli.py"]:
        if p.is_file() and p.suffix in {".py", ".json", ".md"}:
            txt = p.read_text(encoding="utf-8-sig", errors="replace")
            rep = scan_and_sanitize(txt, cdir, audience="internal")
            assert rep.passed, f"Privacy gate hit in {p}: {rep.blockers}"

    # 2. Off-C: storage root guard verification
    if os.name == "nt":
        sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/")
        bad_ok, _ = validate_storage_root(pathlib.Path(f"{sys_drive}\\Creator-Assets"), allow_system_drive=False)
        assert not bad_ok, "System drive path should be rejected when allow_system_drive=False"
        good_ok, _ = validate_storage_root(pathlib.Path(r"D:\Creator-Assets"), allow_system_drive=False)
        assert good_ok, "D:\\Creator-Assets should pass off-system-drive guard"

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        ws = tmp / "Creator-Assets"

        # 3. Initialize workspace + export WinGet/DSC/PS1 artifacts
        ws_res = init_creator_workspace(ws, cdir, allow_system_drive=True)
        assert ws_res["ok"] and (ws / "creator_paths.json").exists() and (ws / ".ts" / "tsm.json").exists()
        assert (ws / "90_Scratch_Cache" / "ffmpeg_proxies").exists()

        exp = export_winget_artifacts(tmp / "winget_export", cdir, storage_root=r"D:\Creator-Assets", include_optional=True)
        assert exp["ok"] and exp["package_count"] >= 11
        ps1_txt = pathlib.Path(exp["files"]["install_ps1"]).read_text(encoding="utf-8")
        for req_flag in ("--silent", "--disable-interactivity", "--accept-package-agreements", "--accept-source-agreements"):
            assert req_flag in ps1_txt, f"Missing silent WinGet flag {req_flag}"
        wg_json = json.loads(pathlib.Path(exp["files"]["winget_import_json"]).read_text(encoding="utf-8"))
        assert len(wg_json["Sources"][0]["Packages"]) == exp["package_count"]

        # 4. Project scaffolding + TagSpaces sidecar tagging across multiple media kinds
        proj = scaffold_creator_project(
            ws,
            "home-lab-tour",
            title="Home Lab Workstation Tour",
            purpose="youtube",
            channels=["youtube", "kb"],
            allow_system_drive=True,
        )
        assert proj["ok"] and (ws / "02_Active_Projects" / "home-lab-tour" / "scripts" / "00_brief_and_shotlist.md").exists()

        vid = ws / "02_Active_Projects" / "home-lab-tour" / "exports" / "final_cut[gpu 4k].mp4"
        vid.write_bytes(b"DEMO_MP4_STREAM_HEADER")
        img = ws / "02_Active_Projects" / "home-lab-tour" / "exports" / "thumbnail.png"
        img.write_bytes(b"DEMO_PNG_HEADER")
        cad = ws / "03_Asset_Library" / "3d_models_stl" / "desk_bracket[petg v2].stl"
        cad.write_bytes(b"solid demo\nendsolid demo\n")
        doc = ws / "01_Inbox_Captures" / "imports" / "untagged_drop.txt"
        doc.write_text("pending clip note", encoding="utf-8")

        t_vid = tag_asset(vid, cdir, tags=["tutorial", "gpu"], purpose="youtube", status="ready", project_slug="home-lab-tour", description="Walkthrough cut ready for chapters")
        assert t_vid["ok"] and "4k" in t_vid["tags"] and "tutorial" in t_vid["tags"]
        assert pathlib.Path(t_vid["sidecar_path"]).exists()
        sc_data = json.loads(pathlib.Path(t_vid["sidecar_path"]).read_text(encoding="utf-8"))
        assert sc_data["appName"] == "TagSpaces" and sc_data["x_workpipeline"]["media_kind"] == "video"

        t_cad = tag_asset(cad, cdir, tags=["enclosure"], purpose="maker", status="approved", description="Parametric mount STL")
        assert t_cad["ok"] and t_cad["media_kind"] == "model_3d" and "petg" in t_cad["tags"]

        t_img = tag_asset(img, cdir, tags=["thumb"], purpose="youtube", status="edited", project_slug="home-lab-tour", description="High-contrast thumbnail")
        assert t_img["ok"] and t_img["media_kind"] == "image"

        # 5. Dynamic runtime secret DLP fail-closed test (zero static credential literals)
        probe_val = secrets.token_urlsafe(18)
        blocked = tag_asset(
            doc,
            cdir,
            tags=["secret-test"],
            purpose="kb",
            status="ready",
            description=f"api_key={probe_val}",
        )
        assert not blocked["ok"] and not blocked["privacy_passed"], "Privacy gate must block credential assignment!"

        # 6. Asset index + downstream pipeline_queue.json handoff
        idx = scan_asset_index(ws, tag_filter="4k")
        assert idx["matched_count"] == 1 and idx["untagged_inbox"] == 1, f"Unexpected index: {idx}"

        handoff = build_downstream_handoff(ws, cdir)
        assert handoff["ok"] and handoff["ready_count"] == 3 and handoff["blocked_count"] == 0
        qdata = json.loads(pathlib.Path(handoff["queue_path"]).read_text(encoding="utf-8"))
        assert len(qdata["ready_packets"]) == 3
        vid_pkt = next(p for p in qdata["ready_packets"] if p["media_kind"] == "video")
        assert vid_pkt["ffmpeg_recipes"] and "90_Scratch_Cache" in vid_pkt["ffmpeg_recipes"][0]
        assert pathlib.Path(handoff["brief_path"]).exists()

        # 7. GPU acceleration & off-C: scratch-disk configurator (stage + mock --apply w/ .bak)
        gpu_probe = probe_gpu_acceleration()
        assert gpu_probe["recommended_vcodec"] in {"h264_nvenc", "h264_amf", "h264_qsv", "libx264"}
        mock_roaming = tmp / "AppDataRoaming"
        mock_local = tmp / "AppDataLocal"
        (mock_roaming / "audacity").mkdir(parents=True, exist_ok=True)
        (mock_roaming / "audacity" / "audacity.cfg").write_text("[Prefs]\nLocale=en\n", encoding="utf-8")
        mock_local.mkdir(parents=True, exist_ok=True)
        (mock_local / "kritarc").write_text("[General]\nswaplocation=C:\\Temp\n", encoding="utf-8")
        (mock_local / "kdenliverc").write_text("[misc]\nenable_gpu=false\n", encoding="utf-8")

        cfg_stage = configure_gpu_and_scratch(
            ws,
            cdir,
            apply=False,
            allow_system_drive=True,
            app_data_root=mock_roaming,
            local_app_data_root=mock_local,
        )
        assert cfg_stage["ok"] and pathlib.Path(cfg_stage["manifest_path"]).exists()
        assert len(cfg_stage["applied_files"]) == 0, "Dry/stage mode must not mutate app config files"

        cfg_apply = configure_gpu_and_scratch(
            ws,
            cdir,
            apply=True,
            allow_system_drive=True,
            app_data_root=mock_roaming,
            local_app_data_root=mock_local,
        )
        assert cfg_apply["ok"] and len(cfg_apply["applied_files"]) == 3
        assert (mock_local / "kritarc.bak").exists() and (mock_roaming / "audacity" / "audacity.cfg.bak").exists()
        krita_txt = (mock_local / "kritarc").read_text(encoding="utf-8")
        assert "90_Scratch_Cache/krita" in krita_txt and "C:\\Temp" not in krita_txt

        # 8. Profile audit sanity
        aud = audit_workstation_profile(cdir, root_path=ws, probe_installed=False)
        assert aud["idle_daemon_ram_mb"] == 0 and aud["workspace_initialized"] and aud["privacy_policy_enforced"]

    print("[CREATOR-MAKER SELFTEST] ALL PASS (catalog, off-C: guard, WinGet/DSC, GPU/scratch config, TagSpaces sidecars, runtime-secret DLP block, downstream handoff)")
    return 0
