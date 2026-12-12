import base64
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import urllib.request


def find_agy() -> str | None:
    found = shutil.which("agy")
    if found:
        return found
    candidate = pathlib.Path(os.environ.get("LOCALAPPDATA") or (pathlib.Path.home() / "AppData" / "Local")) / "agy" / "bin" / "agy.exe"
    return str(candidate) if candidate.exists() else None


def check_provider_allowed(org_cfg: dict, provider: str) -> None:
    if provider == "local":
        return
    allowed = set(org_cfg.get("allowed_cloud_providers", []))
    if provider == "gemini" and "gemini" not in allowed:
        raise SystemExit("BLOCKED: 'gemini' is not permitted in allowed_cloud_providers.")
    if provider == "copilot_pack" and "copilot" not in allowed:
        raise SystemExit("BLOCKED: 'copilot' is not permitted in allowed_cloud_providers.")
    if provider not in {"local", "gemini", "copilot_pack"}:
        raise SystemExit(f"BLOCKED: Provider '{provider}' is outside the approved allowlist (local, gemini, copilot_pack).")


def generate_local_ollama(org_cfg: dict, system_prompt: str, user_prompt: str) -> str:
    oc = org_cfg["local_ollama"]
    payload = json.dumps({
        "model": oc["model"],
        "stream": False,
        "think": oc.get("think", False),
        "options": {"num_ctx": oc.get("num_ctx", 12288)},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(oc["url"], data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data.get("message", {}).get("content", "")


def analyze_image_local_ollama(org_cfg: dict, image_path: pathlib.Path, context_hint: str = "") -> dict:
    """100% local Ollama vision pass: generates WCAG 2.1 AA alt text and screens for visible PII."""
    oc = org_cfg.get("local_ollama", {})
    url = oc.get("url", "http://127.0.0.1:11434/api/chat")
    candidates = []
    for m in (oc.get("vision_model", "gemma3:4b"), "gemma3:4b", "qwen3.5:4b", oc.get("model", "qwen3.5:9b")):
        if m and m not in candidates:
            candidates.append(m)

    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    ctx_line = f"\nSurrounding documentation step context: {context_hint[:280]}" if context_hint else ""
    prompt = (
        "Inspect this IT documentation image for WCAG 2.1 AA alt text and K-12 privacy compliance."
        f"{ctx_line}\n"
        "Return ONLY a valid JSON object (no markdown fences) with these exact keys:\n"
        '{"alt_text": "Concise functional description (50-140 chars) of the exact UI window, button, or dialog shown. Never start with Screenshot of or Image of.", '
        '"pii_detected": false, '
        '"pii_findings": []}\n'
        "Set pii_detected to true and list short descriptions in pii_findings ONLY if visible real personal names, "
        "real email addresses, student IDs, phone numbers, internal IP addresses, serial numbers, or recovery keys appear in the image."
    )

    last_err = ""
    for model in candidates:
        try:
            payload = json.dumps({
                "model": model,
                "stream": False,
                "think": False,
                "options": {"num_ctx": 4096, "temperature": 0.1},
                "messages": [{"role": "user", "content": prompt, "images": [b64]}],
            }).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw = (data.get("message", {}).get("content") or "").strip()
            m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            parsed = json.loads(m.group(0)) if m else {}
            alt = str(parsed.get("alt_text") or "").strip()
            alt = re.sub(r"^(?:a\s+)?(?:screenshot|image|picture|photo)\s+of\s+", "", alt, flags=re.IGNORECASE).strip()
            if alt:
                alt = alt[0].upper() + alt[1:]
            if len(alt) < 8:
                alt = f"Interface dialog shown in {image_path.stem.replace('_', ' ')} [VERIFY ALT TEXT]"
            findings = parsed.get("pii_findings") or []
            if isinstance(findings, str):
                findings = [findings] if findings.strip() else []
            return {
                "alt_text": alt[:180],
                "pii_detected": bool(parsed.get("pii_detected", False)) or len(findings) > 0,
                "pii_findings": [str(x) for x in findings],
                "vision_model": model,
                "vision_status": "ok",
            }
        except Exception as exc:
            last_err = f"{model}: {exc}"
            continue

    return {
        "alt_text": f"UI reference illustration for {image_path.stem.replace('_', ' ')} [VERIFY ALT TEXT]",
        "pii_detected": False,
        "pii_findings": [],
        "vision_model": "",
        "vision_status": f"fallback ({last_err[:120]})",
    }


def generate_gemini_agy(user_prompt: str) -> str:
    agy = find_agy()
    if not agy:
        raise RuntimeError("agy.exe not found. Ensure Antigravity CLI is installed and signed in.")
    proc = subprocess.run(
        [agy, "-p", user_prompt, "--sandbox"],
        cwd=tempfile.gettempdir(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"agy failed ({proc.returncode}): {proc.stderr.strip()[:400]}")
    return proc.stdout.strip()