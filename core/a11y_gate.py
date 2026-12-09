import re
from html.parser import HTMLParser

GENERIC_ALT = {"image", "screenshot", "picture", "photo", "img", "graphic", "icon", "untitled"}
GENERIC_LINK = {"click here", "here", "link", "more", "read more", "this"}


class _A11yParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.issues = []
        self.warnings = []
        self.headings = []
        self.img_count = 0
        self.in_table = False
        self.table_has_th_scope = False
        self.in_a = False
        self.a_text = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        ad = {k.lower(): (v or "").strip() for k, v in attrs}

        if t in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            lvl = int(t[1])
            if self.headings and lvl > self.headings[-1] + 1:
                self.issues.append(f"Skipped heading level: h{self.headings[-1]} -> h{lvl}.")
            self.headings.append(lvl)

        if t == "img":
            self.img_count += 1
            alt = ad.get("alt", "")
            src = ad.get("src", "(no src)")
            if not alt:
                self.issues.append(f"Image missing alt text: {src}")
            elif alt.lower() in GENERIC_ALT or len(alt) < 6:
                self.issues.append(f"Image alt text too generic ('{alt}'): {src}")

        if t == "table":
            self.in_table = True
            self.table_has_th_scope = False
        if t == "th" and self.in_table:
            if ad.get("scope") in {"col", "row"}:
                self.table_has_th_scope = True
        if t == "a":
            self.in_a = True
            self.a_text = []

    def handle_data(self, data):
        if self.in_a:
            self.a_text.append(data)

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "table":
            if self.in_table and not self.table_has_th_scope:
                self.warnings.append("Table missing <th scope=\"col\"> header cells for screen readers.")
            self.in_table = False
        if t == "a" and self.in_a:
            txt = "".join(self.a_text).strip().lower()
            if txt in GENERIC_LINK:
                self.warnings.append(f"Non-descriptive link text '{txt}'. Use action-specific link labels.")
            self.in_a = False


def clean_freshservice_fragment(html_str: str) -> str:
    """Strip document wrappers so HTML pastes cleanly into Freshservice Code View (</>)."""
    cleaned = re.sub(r"(?is)<!DOCTYPE[^>]*>", "", html_str)
    body_match = re.search(r"(?is)<body[^>]*>(.*?)</body>", cleaned)
    if body_match:
        cleaned = body_match.group(1)
    cleaned = re.sub(r"(?is)</?(?:html|head|body)[^>]*>", "", cleaned)
    return cleaned.strip()


def audit_html(html_str: str) -> dict:
    p = _A11yParser()
    p.feed(html_str)
    return {
        "passed": len(p.issues) == 0,
        "issues": p.issues,
        "warnings": p.warnings,
        "heading_sequence": [f"h{h}" for h in p.headings],
        "image_count": p.img_count,
    }
