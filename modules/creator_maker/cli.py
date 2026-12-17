"""CLI entrypoints for WorkPipeline Digital Creator & Maker module (`work creator ...`)."""
from __future__ import annotations

import json
import os
import pathlib
import sys

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from modules.creator_maker import engine as cm_engine


def _emit(data: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))


def cmd_catalog(args, prof_name: str, profile_dir: pathlib.Path):
    cat = cm_engine.load_creator_catalog(profile_dir)
    wanted = {b.strip() for b in (args.bundle or []) if b.strip()}
    out_bundles: dict[str, dict] = {}
    for bname, bobj in cat["bundles"].items():
        if wanted and bname not in wanted:
            continue
        tools = [
            t for t in bobj.get("tools", [])
            if args.include_optional or not t.get("optional", False)
        ]
        out_bundles[bname] = {"title": bobj["title"], "tools": tools}

    if args.json:
        _emit({
            "profile_id": cat["profile_id"],
            "idle_daemon_ram_mb": cat["idle_daemon_ram_mb"],
            "effective_storage_root": cat["effective_storage_root"],
            "bundles": out_bundles,
        }, True)
        return

    print(f"[Creator & Maker Catalog] StorageRoot={cat['effective_storage_root']} | IdleRAM={cat['idle_daemon_ram_mb']} MB")
    for bname, bobj in out_bundles.items():
        print(f"  [{bname}] {bobj['title']} ({len(bobj['tools'])} tools)")
        for t in bobj["tools"]:
            opt = " (optional)" if t.get("optional") else ""
            gpu = " [GPU]" if t.get("gpu_accelerated") else ""
            print(f"    - {t['id']}{opt}{gpu}: {t['name']} -> {t['scratch_subdir']} (replaces {t['replaces_commercial']})")


def cmd_export_winget(args, prof_name: str, profile_dir: pathlib.Path):
    out_dir = pathlib.Path(args.out) if args.out else (cm_engine.resolve_creator_profile_dir(profile_dir) / "outputs" / "winget_export")
    res = cm_engine.export_winget_artifacts(
        out_dir,
        profile_dir,
        storage_root=args.storage_root or "",
        bundles=args.bundle or None,
        include_optional=args.include_optional,
    )
    if args.json:
        _emit(res, True)
        return
    print(f"[Creator Export] Packages={res['package_count']} | Out={res['out_dir']}")
    for k, p in res["files"].items():
        print(f"  - {k}: {p}")


def cmd_init_workspace(args, prof_name: str, profile_dir: pathlib.Path):
    cat = cm_engine.load_creator_catalog(profile_dir)
    root = args.root or cat["effective_storage_root"]
    try:
        res = cm_engine.init_creator_workspace(
            root,
            profile_dir,
            allow_system_drive=args.allow_system_drive,
            dry_run=args.dry_run,
        )
    except ValueError as exc:
        print(f"[Creator Workspace] ERROR: {exc}")
        raise SystemExit(2)
    if args.json:
        _emit(res, True)
        return
    mode = "DRY-RUN" if res["dry_run"] else "INITIALIZED"
    print(f"[Creator Workspace | {mode}] {res['root']} | CreatedDirs={res['created_dir_count']} | ToolPaths={res['tool_path_count']}")
    print(f"  {res['validation_message']}")


def cmd_project_new(args, prof_name: str, profile_dir: pathlib.Path):
    cat = cm_engine.load_creator_catalog(profile_dir)
    root = args.root or cat["effective_storage_root"]
    try:
        res = cm_engine.scaffold_creator_project(
            root,
            args.slug,
            title=args.title,
            purpose=args.purpose,
            channels=args.channels,
            allow_system_drive=args.allow_system_drive,
            profile_dir=profile_dir,
        )
    except ValueError as exc:
        print(f"[Creator Project] ERROR: {exc}")
        raise SystemExit(2)
    if args.json:
        _emit(res, True)
        return
    print(f"[Creator Project] Created '{res['slug']}' ({res['purpose']}) -> {res['project_dir']}")
    print(f"  Brief: {res['brief_path']}")


def cmd_tag(args, prof_name: str, profile_dir: pathlib.Path):
    res = cm_engine.tag_asset(
        args.path,
        profile_dir,
        tags=args.tags or "",
        purpose=args.purpose,
        status=args.status,
        project_slug=args.project or "",
        description=args.notes or "",
    )
    if not res["ok"]:
        if args.json:
            _emit(res, True)
        else:
            print("[Creator Tag] BLOCKED by Privacy Gate:")
            for b in res.get("blockers", []):
                print(f"  - {b}")
        raise SystemExit(2)
    if args.json:
        _emit(res, True)
        return
    print(f"[Creator Tag] {res['media_kind']} ({res['purpose']} / {res['status']}) -> {res['sidecar_path']}")
    print(f"  Tags={res['tags']} | SHA256={res['sha256'][:12]}...")


def cmd_index(args, prof_name: str, profile_dir: pathlib.Path):
    cat = cm_engine.load_creator_catalog(profile_dir)
    root = args.root or cat["effective_storage_root"]
    res = cm_engine.scan_asset_index(
        root,
        tag_filter=args.tag or "",
        purpose_filter=args.purpose or "",
        kind_filter=args.kind or "",
        status_filter=args.status or "",
    )
    if args.json:
        _emit(res, True)
        return
    print(f"[Creator Index] Root={res['root']} | Scanned={res['total_scanned']} | Matched={res['matched_count']} | UntaggedInbox={res['untagged_inbox']}")
    for a in res["assets"]:
        sc = "sidecar" if a["has_sidecar"] else "filename-only"
        print(f"  - [{a['media_kind']} | {a['purpose']} | {a['status']}] {a['rel_path']} ({sc}) tags={a['tags']}")


def cmd_handoff(args, prof_name: str, profile_dir: pathlib.Path):
    cat = cm_engine.load_creator_catalog(profile_dir)
    root = args.root or cat["effective_storage_root"]
    res = cm_engine.build_downstream_handoff(
        root,
        profile_dir,
        project_slug=args.project or "",
        purpose_filter=args.purpose or "",
        include_raw=args.include_raw,
    )
    if args.json:
        _emit(res, True)
        return
    print(f"[Creator Handoff] Ready={res['ready_count']} | Blocked={res['blocked_count']} | RawSkipped={res['raw_skipped_count']}")
    print(f"  Queue: {res['queue_path']}")
    print(f"  Brief: {res['brief_path']}")


def cmd_configure_apps(args, prof_name: str, profile_dir: pathlib.Path):
    cat = cm_engine.load_creator_catalog(profile_dir)
    root = args.root or cat["effective_storage_root"]
    try:
        res = cm_engine.configure_gpu_and_scratch(
            root,
            profile_dir,
            apply=args.apply,
            allow_system_drive=args.allow_system_drive,
        )
    except ValueError as exc:
        print(f"[Creator Configure-Apps] ERROR: {exc}")
        raise SystemExit(2)
    if args.json:
        _emit(res, True)
        return
    mode = "APPLIED" if res["apply_mode"] else "STAGED"
    gpu = res["gpu"]
    print(
        f"[Creator Configure-Apps | {mode}] Root={res['storage_root']} | GPU={gpu['recommended_vendor']} "
        f"({gpu['recommended_vcodec']}, cycles={gpu['cycles_device']})"
    )
    print(f"  Manifest: {res['manifest_path']}")
    print(f"  Applied={len(res['applied_files'])} | SkippedNotInstalled={len(res['skipped_not_installed'])}")


def cmd_audit(args, prof_name: str, profile_dir: pathlib.Path):
    res = cm_engine.audit_workstation_profile(
        profile_dir,
        root_path=args.root,
        probe_installed=args.probe_installed,
    )
    if args.json:
        _emit(res, True)
        return
    status = "PASS" if res["ok"] else "WARN"
    print(
        f"[Creator Audit: {status}] IdleRAM={res['idle_daemon_ram_mb']} MB | Off-C={res['storage_root_off_c']} "
        f"| WorkspaceInit={res['workspace_initialized']} | Tools={res['tool_count']}+{res['optional_tool_count']}opt"
    )
    for iss in res["issues"]:
        print(f"  ! {iss}")


def cmd_selftest(args, prof_name: str, profile_dir: pathlib.Path):
    raise SystemExit(cm_engine.run_creator_selftest())


def register_subparser(cm_parser):
    sub = cm_parser.add_subparsers(dest="cm_cmd", required=True)

    cat_p = sub.add_parser("catalog", help="List creator_maker WinGet tools & zero-daemon bundles")
    cat_p.add_argument("--bundle", action="append", default=[])
    cat_p.add_argument("--include-optional", action="store_true")
    cat_p.add_argument("--json", action="store_true")
    cat_p.set_defaults(cm_func=cmd_catalog)

    exp_p = sub.add_parser("export-winget", help="Export silent WinGet import JSON, DSC YAML, and PS1 installer")
    exp_p.add_argument("--out", default="")
    exp_p.add_argument("--storage-root", default="")
    exp_p.add_argument("--bundle", action="append", default=[])
    exp_p.add_argument("--include-optional", action="store_true")
    exp_p.add_argument("--json", action="store_true")
    exp_p.set_defaults(cm_func=cmd_export_winget)

    init_p = sub.add_parser("init-workspace", help="Create off-C: D:\\Creator-Assets tree & TagSpaces metadata")
    init_p.add_argument("--root", default="")
    init_p.add_argument("--allow-system-drive", action="store_true")
    init_p.add_argument("--dry-run", action="store_true")
    init_p.add_argument("--json", action="store_true")
    init_p.set_defaults(cm_func=cmd_init_workspace)

    prj_p = sub.add_parser("project-new", help="Scaffold an active creator/maker project folder & shot list")
    prj_p.add_argument("slug")
    prj_p.add_argument("--title", required=True)
    prj_p.add_argument("--purpose", choices=list(cm_engine.VALID_PURPOSES), default="youtube")
    prj_p.add_argument("--channels", nargs="*", default=[])
    prj_p.add_argument("--root", default="")
    prj_p.add_argument("--allow-system-drive", action="store_true")
    prj_p.add_argument("--json", action="store_true")
    prj_p.set_defaults(cm_func=cmd_project_new)

    tag_p = sub.add_parser("tag", help="Privacy-check and write TagSpaces .ts/<file>.json sidecar metadata")
    tag_p.add_argument("path")
    tag_p.add_argument("--tags", default="")
    tag_p.add_argument("--purpose", choices=list(cm_engine.VALID_PURPOSES), default="youtube")
    tag_p.add_argument("--status", choices=list(cm_engine.VALID_STATUSES), default="raw")
    tag_p.add_argument("--project", default="")
    tag_p.add_argument("--notes", default="")
    tag_p.add_argument("--json", action="store_true")
    tag_p.set_defaults(cm_func=cmd_tag)

    idx_p = sub.add_parser("index", help="Scan off-C: creator workspace sidecars & filename tags on demand")
    idx_p.add_argument("--root", default="")
    idx_p.add_argument("--tag", default="")
    idx_p.add_argument("--purpose", default="")
    idx_p.add_argument("--kind", default="")
    idx_p.add_argument("--status", default="")
    idx_p.add_argument("--json", action="store_true")
    idx_p.set_defaults(cm_func=cmd_index)

    ho_p = sub.add_parser("handoff", help="Generate privacy-audited downstream pipeline_queue.json & HANDOFF_BRIEF.md")
    ho_p.add_argument("--root", default="")
    ho_p.add_argument("--project", default="")
    ho_p.add_argument("--purpose", default="")
    ho_p.add_argument("--include-raw", action="store_true")
    ho_p.add_argument("--json", action="store_true")
    ho_p.set_defaults(cm_func=cmd_handoff)

    cfg_p = sub.add_parser("configure-apps", help="Probe GPU acceleration & stage/apply off-C: app scratch configs")
    cfg_p.add_argument("--root", default="")
    cfg_p.add_argument("--apply", action="store_true")
    cfg_p.add_argument("--allow-system-drive", action="store_true")
    cfg_p.add_argument("--json", action="store_true")
    cfg_p.set_defaults(cm_func=cmd_configure_apps)

    aud_p = sub.add_parser("audit", help="Audit creator_maker profile compliance, off-C: guard, and binaries")
    aud_p.add_argument("--root", default="")
    aud_p.add_argument("--probe-installed", action="store_true")
    aud_p.add_argument("--json", action="store_true")
    aud_p.set_defaults(cm_func=cmd_audit)

    st_p = sub.add_parser("selftest", help="Run deterministic creator_maker profile, sidecar & DLP selftest")
    st_p.set_defaults(cm_func=cmd_selftest)
