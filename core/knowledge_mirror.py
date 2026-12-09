"""Shared local SQLite FTS5 Knowledge Mirror for WorkPipeline.

Maintains a strict audience boundary between:
  - freshservice_internal  (Tech Eyes Only)
  - second_brain_onenote   (Tech Eyes Only)
  - freshservice_external  (Staff/Student safe)
  - approved_software      (Staff/Student safe)
  - service_catalog        (Staff/Student safe)
"""
from __future__ import annotations

from contextlib import contextmanager
import datetime
import json
import pathlib
import re
import sqlite3
from typing import Any

STAFF_SAFE_TYPES = ("freshservice_external", "service_catalog", "approved_software")
ALL_SOURCE_TYPES = (
    "freshservice_internal",
    "freshservice_external",
    "second_brain_onenote",
    "approved_software",
    "service_catalog",
)

SOURCE_SUBDIRS = {
    "freshservice_internal": "freshservice_internal",
    "freshservice_external": "freshservice_external",
    "second_brain_onenote": "second_brain_onenote",
}


def kb_root(profile_dir: pathlib.Path) -> pathlib.Path:
    root = profile_dir / "knowledge_base"
    root.mkdir(parents=True, exist_ok=True)
    for sub in SOURCE_SUBDIRS.values():
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


def db_path(profile_dir: pathlib.Path) -> pathlib.Path:
    return kb_root(profile_dir) / "kb_index.db"


@contextmanager
def _connect(profile_dir: pathlib.Path):
    conn = sqlite3.connect(str(db_path(profile_dir)))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
        """
        CREATE TABLE IF NOT EXISTS docs_meta (
            doc_id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL,
            audience TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT DEFAULT '',
            folder TEXT DEFAULT '',
            review_due TEXT DEFAULT '',
            last_updated TEXT DEFAULT '',
            captured_at TEXT NOT NULL,
            summary TEXT DEFAULT '',
            tags_json TEXT DEFAULT '[]',
            md_path TEXT DEFAULT ''
        )
        """
    )
        conn.execute(
            """
        CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
            doc_id UNINDEXED,
            source_type UNINDEXED,
            audience UNINDEXED,
            title,
            folder,
            content,
            tokenize='porter unicode61'
        )
        """
        )
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", text.strip().lower()).strip("-")
    return (s or "doc")[:64]


def _strip_html(raw: str) -> str:
    if "<" not in raw:
        return raw.strip()
    cleaned = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw)
    cleaned = re.sub(r"(?i)<br\s*/?>", "\n", cleaned)
    cleaned = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>", "\n", cleaned)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def upsert_doc(
    profile_dir: pathlib.Path,
    source_type: str,
    doc_id: str,
    title: str,
    content: str,
    url: str = "",
    folder: str = "",
    audience: str = "",
    review_due: str = "",
    last_updated: str = "",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    if source_type not in ALL_SOURCE_TYPES:
        raise ValueError(f"Unsupported source_type '{source_type}'.")
    if not audience:
        audience = "external" if source_type in STAFF_SAFE_TYPES else "internal"

    clean_text = _strip_html(content)
    summary = re.sub(r"\s+", " ", clean_text)[:280]
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    md_rel = ""
    if source_type in SOURCE_SUBDIRS:
        sub = kb_root(profile_dir) / SOURCE_SUBDIRS[source_type]
        fname = f"{_slug(doc_id)}_{_slug(title)}.md"
        md_file = sub / fname
        front = (
            f"# {title}\n\n"
            f"- **ID:** `{doc_id}`\n"
            f"- **Source:** `{source_type}` | **Audience:** `{audience}`\n"
            f"- **URL:** {url or 'N/A'}\n"
            f"- **Folder:** {folder or 'General'}\n"
            f"- **Review Due:** {review_due or 'N/A'} | **Updated:** {last_updated or now_iso}\n\n---\n\n"
        )
        md_file.write_text(front + clean_text + "\n", encoding="utf-8")
        md_rel = str(md_file.relative_to(kb_root(profile_dir)))

    with _connect(profile_dir) as conn:
        conn.execute(
            """
            INSERT INTO docs_meta (
                doc_id, source_type, audience, title, url, folder,
                review_due, last_updated, captured_at, summary, tags_json, md_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(doc_id) DO UPDATE SET
                source_type=excluded.source_type,
                audience=excluded.audience,
                title=excluded.title,
                url=excluded.url,
                folder=excluded.folder,
                review_due=excluded.review_due,
                last_updated=excluded.last_updated,
                captured_at=excluded.captured_at,
                summary=excluded.summary,
                tags_json=excluded.tags_json,
                md_path=excluded.md_path
            """,
            (
                doc_id, source_type, audience, title, url, folder,
                review_due, last_updated, now_iso, summary, json.dumps(tags or []), md_rel,
            ),
        )
        conn.execute("DELETE FROM docs_fts WHERE doc_id = ?", (doc_id,))
        conn.execute(
            "INSERT INTO docs_fts (doc_id, source_type, audience, title, folder, content) VALUES (?, ?, ?, ?, ?, ?)",
            (doc_id, source_type, audience, title, folder, clean_text),
        )
        conn.commit()
    return {"doc_id": doc_id, "source_type": source_type, "audience": audience, "title": title, "md_path": md_rel}


def _fts_query(raw: str) -> str:
    tokens = [t for t in re.findall(r"[A-Za-z0-9]{2,}", raw or "") if t.lower() not in {"the", "and", "for", "with", "that", "this", "from", "not", "can", "are"}]
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens[:10])


def search(
    profile_dir: pathlib.Path,
    query: str,
    staff_safe_only: bool = False,
    source_types: list[str] | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    q = _fts_query(query)
    if not q:
        return []
    allowed = list(source_types) if source_types else (list(STAFF_SAFE_TYPES) if staff_safe_only else list(ALL_SOURCE_TYPES))
    if staff_safe_only:
        allowed = [t for t in allowed if t in STAFF_SAFE_TYPES]
    if not allowed:
        return []

    placeholders = ",".join("?" for _ in allowed)
    sql = f"""
        SELECT m.doc_id, m.source_type, m.audience, m.title, m.url, m.folder,
               m.review_due, m.last_updated, m.summary, m.md_path,
               bm25(docs_fts) AS rank
        FROM docs_fts
        JOIN docs_meta m ON m.doc_id = docs_fts.doc_id
        WHERE docs_fts MATCH ? AND m.source_type IN ({placeholders})
        ORDER BY rank
        LIMIT ?
    """
    with _connect(profile_dir) as conn:
        rows = conn.execute(sql, [q, *allowed, limit]).fetchall()
    return [dict(r) for r in rows]


def get_doc(profile_dir: pathlib.Path, doc_id: str) -> dict[str, Any] | None:
    with _connect(profile_dir) as conn:
        row = conn.execute("SELECT * FROM docs_meta WHERE doc_id = ?", (doc_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        fts = conn.execute("SELECT content FROM docs_fts WHERE doc_id = ?", (doc_id,)).fetchone()
        d["content"] = fts["content"] if fts else ""
        return d


def list_renewals(profile_dir: pathlib.Path, days_ahead: int = 30) -> list[dict[str, Any]]:
    cutoff = (datetime.date.today() + datetime.timedelta(days=days_ahead)).isoformat()
    with _connect(profile_dir) as conn:
        rows = conn.execute(
            """
            SELECT doc_id, source_type, audience, title, url, folder, review_due, last_updated, summary
            FROM docs_meta
            WHERE review_due != '' AND review_due <= ?
            ORDER BY review_due ASC
            """,
            (cutoff,),
        ).fetchall()
    return [dict(r) for r in rows]


def mirror_stats(profile_dir: pathlib.Path) -> dict[str, int]:
    counts = {k: 0 for k in ALL_SOURCE_TYPES}
    with _connect(profile_dir) as conn:
        for r in conn.execute("SELECT source_type, COUNT(*) AS c FROM docs_meta GROUP BY source_type"):
            counts[r["source_type"]] = int(r["c"])
    counts["total"] = sum(counts.values())
    return counts


def check_overlap(profile_dir: pathlib.Path, title: str, notes: str = "") -> list[dict[str, Any]]:
    return search(
        profile_dir,
        f"{title} {notes[:200]}",
        source_types=["freshservice_internal", "freshservice_external"],
        limit=5,
    )


def recommend_kb_template(topic: str, audience: str = "external") -> str:
    low = (topic or "").lower()
    if audience == "internal":
        return "internal-tis-documentation-template"
    if any(k in low for k in ("faq", "troubleshoot", "error", "multiple", "vs")):
        return "accordion-style-guide-template"
    if any(k in low for k in ("link", "portal", "resource", "directory", "catalog")):
        return "resource-links-templates"
    if any(k in low for k in ("policy", "overview", "notice", "schedule", "what is")):
        return "informational-article-template"
    return "basic-how-to-guide-template"


def detect_kb_gaps(profile_dir: pathlib.Path, tickets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = {}
    topic_rules = [
        ("Miracast / Classroom Display", r"\b(miracast|screenbeam|projector|display|apple\s*tv|hdmi)\b"),
        ("macOS / Jamf Connect Login", r"\b(jamf|macos|macbook|keychain|password\s*sync)\b"),
        ("PaperCut / Printing", r"\b(papercut|printer|print\s*deploy|mobility\s*print|copier)\b"),
        ("Windows 11 / Intune / Company Portal", r"\b(intune|company\s*portal|bitlocker|windows\s*11|optional\s*update)\b"),
        ("iPad / iOS Classroom Apps", r"\b(ipad|ios|self\s*service|apple\s*classroom)\b"),
        ("Canvas / Clever / StudentVUE / M365", r"\b(canvas|clever|studentvue|synergy|edgenuity|panorama|mfa|entra)\b"),
    ]
    for t in tickets:
        blob = f"{t.get('subject', '')} {t.get('snippet', '')}"
        for label, pat in topic_rules:
            if re.search(pat, blob, re.I):
                buckets.setdefault(label, []).append(t)

    gaps: list[dict[str, Any]] = []
    for label, items in sorted(buckets.items(), key=lambda kv: -len(kv[1])):
        ext_hits = search(profile_dir, label, source_types=["freshservice_external"], limit=2)
        int_hits = search(profile_dir, label, source_types=["freshservice_internal"], limit=2)
        if not ext_hits or not int_hits:
            missing_aud = "external" if not ext_hits else "internal"
            gaps.append({
                "topic": label,
                "ticket_count": len(items),
                "missing_audience": missing_aud,
                "recommended_template": recommend_kb_template(label, missing_aud),
                "existing_internal": len(int_hits),
                "existing_external": len(ext_hits),
            })
    return gaps
