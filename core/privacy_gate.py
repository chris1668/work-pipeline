import json
import pathlib
import re
from dataclasses import dataclass, asdict

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
PRIV_IP_RE = re.compile(r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b")
MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
FV_KEY_RE = re.compile(r"\b[A-Z0-9]{4}(?:-[A-Z0-9]{4}){5}\b")
HTML_TAG_RE = re.compile(r"<[^>]+>")
SECRET_EQ_RE = re.compile(
    r"(?i)\b(?:password|passwd|psk|api[_-]?key|secret|token)\s*=\s*['\"]?(?![<\[*])[^\s'\"<>]{4,}"
)
SECRET_COLON_QUOTED_RE = re.compile(
    r"(?i)\b(?:password|passwd|psk|api[_-]?key|secret|token)\s*:\s*['\"][^'\"]{4,}['\"]"
)
SECRET_COLON_VAL_RE = re.compile(
    r"(?i)\b(?:password|passwd|psk|api[_-]?key|secret|token)\s*:\s*(?![<\[*])"
    r"(?:(?=[A-Za-z0-9.-]*[\d!@#$%^&*_/+={}|~])[A-Za-z0-9!@#$%^&*._/+=-]{5,}|[A-Za-z0-9_/-]{18,})\b"
)
STUDENT_ID_RE = re.compile(r"(?i)\b(?:student\s*id|ssid|id\s*#)\s*[:#-]?\s*\d{5,10}\b")


def _has_hardcoded_secret(text: str) -> bool:
    plain = HTML_TAG_RE.sub(" ", text)
    return bool(
        SECRET_EQ_RE.search(text)
        or SECRET_EQ_RE.search(plain)
        or SECRET_COLON_QUOTED_RE.search(plain)
        or SECRET_COLON_VAL_RE.search(plain)
    )


@dataclass
class PrivacyReport:
    passed: bool
    blockers: list
    warnings: list
    placeholders_applied: list
    sanitized_text: str

    def to_dict(self):
        return asdict(self)


def load_policy(profile_dir: pathlib.Path) -> dict:
    p = profile_dir / "privacy_policy.json"
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}


def scan_and_sanitize(text: str, profile_dir: pathlib.Path, audience: str = "internal") -> PrivacyReport:
    policy = load_policy(profile_dir)
    blockers, warnings, placeholders_applied = [], [], []
    scrubbed = text
    allowed_domains = {d.lower() for d in policy.get("allowed_dummy_domains", [])}
    allowed_emails = {e.lower() for e in policy.get("allowed_public_emails", [])}

    for m in EMAIL_RE.finditer(text):
        full_addr = m.group(0).lower()
        if full_addr in allowed_emails:
            continue
        if m.group(1).lower() not in allowed_domains:
            blockers.append(f"Real email detected ({m.group(0)}). Replace with dummy account (e.g. student.demo@example.org).")

    if SSN_RE.search(text):
        blockers.append("Possible SSN pattern detected.")
    if PHONE_RE.search(text):
        blockers.append("Phone number detected.")
    if PRIV_IP_RE.search(text):
        blockers.append("Internal private IP address detected.")
    if MAC_RE.search(text):
        blockers.append("Hardware MAC address detected.")
    if FV_KEY_RE.search(text):
        blockers.append("Possible FileVault recovery key detected.")
    if _has_hardcoded_secret(text):
        blockers.append("Hardcoded password/secret assignment detected.")
    if STUDENT_ID_RE.search(text):
        blockers.append("Student ID pattern detected.")

    low = text.lower()
    for term in policy.get("org_blocklist", []):
        if term and not term.startswith("REPLACE_WITH_") and term.lower() in low:
            blockers.append(f"Blocked org-specific identifier detected: '{term}'.")

    for real_val, token in policy.get("placeholder_map", {}).items():
        if real_val and not real_val.startswith("REPLACE_WITH_"):
            pat = re.compile(re.escape(real_val), re.IGNORECASE)
            if pat.search(scrubbed):
                scrubbed = pat.sub(token, scrubbed)
                placeholders_applied.append(f"{real_val} -> {token}")

    if audience == "external":
        for term in policy.get("internal_only_terms", []):
            if term.lower() in low:
                warnings.append(f"Internal-only term '{term}' found in EXTERNAL Work KB draft.")

    return PrivacyReport(
        passed=(len(blockers) == 0),
        blockers=blockers,
        warnings=warnings,
        placeholders_applied=placeholders_applied,
        sanitized_text=scrubbed,
    )


def rehydrate(text: str, profile_dir: pathlib.Path) -> str:
    policy = load_policy(profile_dir)
    out = text
    for real_val, token in policy.get("placeholder_map", {}).items():
        if real_val and not real_val.startswith("REPLACE_WITH_"):
            out = out.replace(token, real_val)
    return out