import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.work_kb.cli import register_subparser as register_work_kb
from modules.work_dispatch.cli import register_subparser as register_work_dispatch


def get_active_profile() -> tuple[str, pathlib.Path]:
    ptr = json.loads((ROOT / "active_profile.json").read_text(encoding="utf-8-sig"))
    name = ptr["active_profile"]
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
    else:
        args.func(args)


if __name__ == "__main__":
    main()
