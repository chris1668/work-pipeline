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


REVERSIBLE_TOKEN_RE = re.compile(
    r"<(?:PERSON|EMAIL|PHONE|ROOM|ASSET|SITE_GATE|ORG|SECRET)_[0-9A-Za-z_-]+>"
)


def reversible_scrub(text: str, profile_dir: pathlib.Path) -> tuple[str, dict[str, str]]:
    """Tokenize sensitive entities into typed placeholders (`<EMAIL_01>`, `<PHONE_01>`, `<SITE_GATE_01>`, `<ORG_01>`)
    backed strictly by an in-memory / local caller session map so zero PII leaves the local machine.
    """
    if not text:
        return "", {}
    policy = load_policy(profile_dir)
    vault_map: dict[str, str] = {}
    rev_lookup: dict[str, str] = {}
    counters: dict[str, int] = {}

    def _alloc(kind: str, raw_val: str) -> str:
        norm = raw_val.strip()
        if not norm:
            return raw_val
        if norm in rev_lookup:
            return rev_lookup[norm]
        idx = counters.get(kind, 0) + 1
        counters[kind] = idx
        tok = f"<{kind}_{idx:02d}>"
        vault_map[tok] = norm
        rev_lookup[norm] = tok
        return tok

    out = text
    # 1. Org & site dictionary terms from private profile overlay (longest first)
    zc_path = profile_dir / "work_dispatch" / "zone_config.json"
    zc = json.loads(zc_path.read_text(encoding="utf-8-sig")) if zc_path.exists() else {}
    site_terms: list[str] = []
    for sname, sinfo in (zc.get("sites") or {}).items():
        if len(str(sname).strip()) >= 3:
            site_terms.append(str(sname).strip())
        for al in ((sinfo or {}).get("aliases") or []):
            if len(str(al).strip()) >= 4:
                site_terms.append(str(al).strip())
    for term in sorted(set(site_terms), key=len, reverse=True):
        out = re.sub(rf"\b{re.escape(term)}\b", lambda m: _alloc("SITE_GATE", m.group(0)), out, flags=re.I)

    person_terms: list[str] = []
    for key in ("assigned_tech_names", "teammates"):
        for raw_p in (zc.get(key) or []):
            pname = str(raw_p).strip()
            if len(pname) >= 3:
                person_terms.append(pname)
    for term in sorted(set(person_terms), key=len, reverse=True):
        out = re.sub(rf"\b{re.escape(term)}\b", lambda m: _alloc("PERSON", m.group(0)), out, flags=re.I)

    org_terms = [
        str(t).strip()
        for t in list(policy.get("org_blocklist") or []) + list((policy.get("placeholder_map") or {}).keys())
        if len(str(t).strip()) >= 3 and not str(t).startswith("REPLACE_WITH_")
    ]
    for term in sorted(set(org_terms), key=len, reverse=True):
        out = re.sub(rf"\b{re.escape(term)}\b", lambda m: _alloc("ORG", m.group(0)), out, flags=re.I)

    # 2. Structured PII patterns
    out = EMAIL_RE.sub(lambda m: _alloc("EMAIL", m.group(0)), out)
    out = PHONE_RE.sub(lambda m: _alloc("PHONE", m.group(0)), out)
    out = re.sub(
        r"\b(?:Mr|Mrs|Ms|Mx|Dr|Principal|Coach)\.?\s+[A-Z][a-z]{1,20}(?:\s+[A-Z][a-z]{1,20})?\b",
        lambda m: _alloc("PERSON", m.group(0)),
        out,
    )
    out = re.sub(
        r"\b(?:Rm\.?|Room|Portable|Port\.?|Lab)\s*#?\s*[A-Za-z]?\d{1,4}[A-Za-z]?\b",
        lambda m: _alloc("ROOM", m.group(0)),
        out,
        flags=re.I,
    )
    return out, vault_map


def reversible_rehydrate(text: str, vault_map: dict[str, str], *, fail_closed: bool = True) -> str:
    """Deterministically restore `<TYPE_NN>` placeholders and fail closed if any unresolved token remains."""
    out = text or ""
    for tok in sorted(vault_map.keys(), key=len, reverse=True):
        out = out.replace(tok, vault_map[tok])
    if fail_closed:
        leftover = REVERSIBLE_TOKEN_RE.findall(out)
        if leftover:
            raise ValueError(f"Unresolved PII Gatekeeper placeholder token(s): {', '.join(sorted(set(leftover)))}")
    return out