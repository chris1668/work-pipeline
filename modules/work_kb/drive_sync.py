import json
import pathlib
import shutil


def get_mirror_root(profile_dir: pathlib.Path) -> pathlib.Path | None:
    ctx_path = profile_dir / "org_context.json"
    if not ctx_path.exists():
        return None
    cfg = json.loads(ctx_path.read_text(encoding="utf-8-sig"))
    raw = (cfg.get("kb_drive_mirror_dir") or "").strip()
    return pathlib.Path(raw) if raw else None


def mirror_folder(local_dir: pathlib.Path, profile_dir: pathlib.Path) -> tuple[pathlib.Path | None, str]:
    root = get_mirror_root(profile_dir)
    if not root:
        return None, "No kb_drive_mirror_dir configured in org_context.json."
    if root.anchor and not pathlib.Path(root.anchor).exists():
        return None, f"Drive '{root.anchor}' is not mounted. Saved locally; run 'work kb sync-drive' when Google Drive is online."
    try:
        root.mkdir(parents=True, exist_ok=True)
        dest = root / local_dir.name
        shutil.copytree(local_dir, dest, dirs_exist_ok=True)
        return dest, ""
    except Exception as exc:
        return None, f"Mirror failed ({exc}). Saved locally."


def sync_all_outputs(profile_dir: pathlib.Path) -> tuple[int, pathlib.Path | None, str]:
    root = get_mirror_root(profile_dir)
    if not root:
        return 0, None, "No kb_drive_mirror_dir configured in org_context.json."
    if root.anchor and not pathlib.Path(root.anchor).exists():
        return 0, root, f"Drive '{root.anchor}' is not mounted. Start Google Drive for Desktop and retry."

    out_root = profile_dir / "work_kb" / "outputs"
    if not out_root.exists():
        return 0, root, "No local outputs directory yet."

    root.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in sorted(out_root.iterdir()):
        if item.is_dir():
            shutil.copytree(item, root / item.name, dirs_exist_ok=True)
            count += 1
    return count, root, ""