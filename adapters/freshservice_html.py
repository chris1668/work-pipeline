import html
import pathlib
from modules.work_kb.a11y_gate import clean_freshservice_fragment


def write_dual_outputs(
    out_dir: pathlib.Path,
    title: str,
    raw_html: str,
    privacy_report: dict,
    a11y_report: dict,
    provider_used: str,
    template_id: str,
):
    out_dir.mkdir(parents=True, exist_ok=True)
    fragment = clean_freshservice_fragment(raw_html)
    paste_path = out_dir / "freshservice_paste.html"
    paste_path.write_text(fragment, encoding="utf-8")

    priv_badge = "PASS" if privacy_report["passed"] else "BLOCKED"
    a11y_badge = "PASS" if a11y_report["passed"] else "NEEDS FIX"

    def _li(items):
        return "<li>None</li>" if not items else "".join(f"<li>{html.escape(str(i))}</li>" for i in items)

    preview_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Work KB Preview: {html.escape(title)}</title>
  <link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 120 120'%3E%3Crect x='4' y='4' width='112' height='112' rx='24' fill='%230d1117' stroke='%2330363d' stroke-width='3'/%3E%3Cpath d='M60 20 C42 20 28 34 28 52 C28 74 60 100 60 100 C60 100 92 74 92 52 C92 34 78 20 60 20 Z' fill='none' stroke='%2358a6ff' stroke-width='6'/%3E%3Ccircle cx='60' cy='52' r='11' fill='%233fb950'/%3E%3C/svg%3E" />
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif; background: #f4f6f8; color: #183247; margin: 0; padding: 24px; }}
    .scorecard {{ max-width: 880px; margin: 0 auto 20px auto; background: #ffffff; border: 1px solid #cfd7df; border-left: 6px solid #0b6efd; border-radius: 6px; padding: 16px 20px; font-size: 14px; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-weight: 700; margin-right: 10px; }}
    .pass {{ background: #d1e7dd; color: #0f5132; }}
    .fail {{ background: #f8d7da; color: #842029; }}
    .article-shell {{ max-width: 880px; margin: 0 auto; background: #ffffff; border: 1px solid #cfd7df; border-radius: 6px; padding: 32px; line-height: 1.6; }}
    .article-shell img {{ max-width: 100%; height: auto; border: 1px solid #d8dee4; border-radius: 4px; }}
    .article-shell table {{ border-collapse: collapse; width: 100%; margin: 16px 0; }}
    .article-shell th, .article-shell td {{ border: 1px solid #cfd7df; padding: 8px 12px; text-align: left; }}
    .article-shell th {{ background: #f0f4f8; }}
  </style>
</head>
<body>
  <section class="scorecard" aria-label="Work KB QA Scorecard">
    <strong>Work KB QA Scorecard</strong> — Template: <code>{html.escape(template_id)}</code> | Provider: <code>{html.escape(provider_used)}</code><br/><br/>
    <span class="badge {'pass' if privacy_report['passed'] else 'fail'}">K-12 Privacy Gate: {priv_badge}</span>
    <span class="badge {'pass' if a11y_report['passed'] else 'fail'}">WCAG A11y Gate: {a11y_badge}</span>
    <details style="margin-top:10px;">
      <summary>View Privacy &amp; Accessibility Details</summary>
      <p><strong>Privacy Blockers:</strong></p><ul>{_li(privacy_report['blockers'])}</ul>
      <p><strong>Audience / Privacy Warnings:</strong></p><ul>{_li(privacy_report['warnings'])}</ul>
      <p><strong>Accessibility Issues:</strong></p><ul>{_li(a11y_report['issues'])}</ul>
      <p><strong>Accessibility Warnings:</strong></p><ul>{_li(a11y_report['warnings'])}</ul>
    </details>
  </section>
  <main class="article-shell">
    <h1>{html.escape(title)}</h1>
    {fragment}
  </main>
</body>
</html>
"""
    preview_path = out_dir / "preview.html"
    preview_path.write_text(preview_doc, encoding="utf-8")
    return preview_path, paste_path
