import argparse
import ctypes
import json
import os
import pathlib
import subprocess
import sys

# Guard headless pythonw.exe streams and suppress stray Windows console popups on piped subprocess calls.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

if os.name == "nt":
    _CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    _orig_popen_init = subprocess.Popen.__init__

    def _has_console() -> bool:
        if pathlib.Path(sys.executable).name.lower() == "pythonw.exe":
            return False
        try:
            return bool(ctypes.windll.kernel32.GetConsoleCP() != 0)
        except Exception:
            return False

    def _headless_popen_init(self, args, *pos, **kw):
        flags = int(kw.get("creationflags", 0) or 0)
        if flags == 0:
            redirected = (kw.get("stdout") is not None) and (kw.get("stderr") is not None)
            if redirected or not _has_console():
                kw["creationflags"] = _CREATE_NO_WINDOW
        _orig_popen_init(self, args, *pos, **kw)

    subprocess.Popen.__init__ = _headless_popen_init

ROOT = pathlib.Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.work_kb.cli import register_subparser as register_work_kb
from modules.work_dispatch.cli import register_subparser as register_work_dispatch
from modules.creator_maker.cli import register_subparser as register_creator_maker


def get_active_profile() -> tuple[str, pathlib.Path]:
    ap_file = ROOT / "active_profile.json"
    if ap_file.exists():
        ptr = json.loads(ap_file.read_text(encoding="utf-8-sig"))
        name = str(ptr.get("active_profile") or "_example_org")
    else:
        name = "_example_org"
    return name, ROOT / "profiles" / name


def cmd_profile(args):
    if args.action == "list":
        cur, _ = get_active_profile()
        print("WorkPipeline Employer Profiles:")
        for p in sorted((ROOT / "profiles").iterdir()):
            if p.is_dir():
                mark = " (active)" if p.name == cur else ""
                print(f"  - {p.name}{mark}")
    elif args.action == "switch":
        target = ROOT / "profiles" / args.name
        if not target.exists():
            raise SystemExit(f"Profile '{args.name}' not found under {ROOT / 'profiles'}.")
        (ROOT / "active_profile.json").write_text(json.dumps({"active_profile": args.name}, indent=2), encoding="utf-8")
        print(f"OK: Switched active WorkPipeline profile to '{args.name}'.")


def main():
    ap = argparse.ArgumentParser(prog="work", description="Modular WorkPipeline Framework")
    sub = ap.add_subparsers(dest="module", required=True)

    # Module 1: Work KB (`work kb ...` or `work work-kb ...`)
    kb_p = sub.add_parser("kb", aliases=["work-kb"], help="Work KB (Freshservice Solutions articles & templates)")
    register_work_kb(kb_p)

    # Module 2: Work Dispatch (`work dispatch ...` or `work wd ...`)
    wd_p = sub.add_parser("dispatch", aliases=["wd"], help="Work Dispatch (field routes, comms triage & local KB mirror)")
    register_work_dispatch(wd_p)

    # Module 3: Creator & Maker Studio (`work creator ...` or `work cm ...`)
    cm_p = sub.add_parser("creator", aliases=["cm"], help="Creator & Maker (tooling catalog, off-C: workspace, sidecar tagging & downstream handoff)")
    register_creator_maker(cm_p)

    # Employer Profile Manager (`work profile ...`)
    prf = sub.add_parser("profile", help="List or switch employer/role profiles")
    prf.add_argument("action", choices=["list", "switch"])
    prf.add_argument("name", nargs="?")
    prf.set_defaults(func=cmd_profile)

    args = ap.parse_args()
    if args.module in {"kb", "work-kb"}:
        prof_name, prof_dir = get_active_profile()
        args.kb_func(args, prof_name, prof_dir)
    elif args.module in {"dispatch", "wd"}:
        prof_name, prof_dir = get_active_profile()
        args.wd_func(args, prof_name, prof_dir)
    elif args.module in {"creator", "cm"}:
        prof_name, prof_dir = get_active_profile()
        args.cm_func(args, prof_name, prof_dir)
    else:
        args.func(args)


if __name__ == "__main__":
    main()
