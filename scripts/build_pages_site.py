#!/usr/bin/env python3
"""
Static HTML + SEO (100% dofollow) GitHub Pages Builder for World AI Observatory.
Renders all Markdown files into responsive press-grade HTML pages with:
  - Zero rel="nofollow" attributes (full dofollow link equity to cited studies & ecosystems)
  - Canonical URLs, Open Graph radar-chart social cards, and Schema.org Dataset JSON-LD
  - Automatic .md -> .html internal link rewriting + static asset copying (images/, data/, snapshots/)
  - Generated sitemap.xml, robots.txt, and llms.txt
"""
import datetime
import html
import json
import os
import re
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_NAME = REPO_ROOT.name
BASE_URL = os.environ.get("PAGES_BASE_URL", f"https://world-ai-observatory.github.io/{REPO_NAME}").rstrip("/")
OUT_DIR = REPO_ROOT / "_site"

SKIP_DIRS = {".git", ".github", "_site", "__pycache__", "node_modules"}

CSS = """
:root { --bg:#f8fafc; --card:#ffffff; --ink:#0f172a; --muted:#475569; --line:#e2e8f0; --brand:#059669; --brand-dark:#064e3b; --accent:#2563eb; }
* { box-sizing:border-box; }
body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans",sans-serif; background:var(--bg); color:var(--ink); line-height:1.65; }
.topbar { background:#0b132b; color:#fff; border-bottom:4px solid #10b981; padding:14px 24px; position:sticky; top:0; z-index:50; }
.topbar-inner { max-width:1220px; margin:0 auto; display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; }
.brand { color:#fff; text-decoration:none; font-weight:800; font-size:1.05rem; letter-spacing:0.2px; }
.brand span { color:#34d399; }
.nav { display:flex; flex-wrap:wrap; gap:16px; font-size:0.92rem; }
.nav a { color:#cbd5e1; text-decoration:none; font-weight:600; }
.nav a:hover { color:#34d399; }
.container { max-width:1220px; margin:28px auto; padding:0 20px; }
article { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:32px 36px; box-shadow:0 2px 10px rgba(15,23,42,0.04); overflow-x:hidden; }
h1 { font-size:1.95rem; line-height:1.25; margin-top:0; color:#0f172a; border-bottom:2px solid var(--line); padding-bottom:14px; }
h2 { font-size:1.42rem; margin-top:2.1rem; color:#0f172a; border-bottom:1px solid var(--line); padding-bottom:8px; }
h3 { font-size:1.15rem; margin-top:1.5rem; color:#1e293b; }
a { color:var(--accent); text-decoration:none; }
a:hover { text-decoration:underline; }
blockquote { background:#f0fdf4; border-left:5px solid #10b981; margin:18px 0; padding:14px 18px; border-radius:0 10px 10px 0; color:#0f172a; }
code { background:#f1f5f9; padding:2px 6px; border-radius:5px; font-size:0.88em; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }
pre { background:#0f172a; color:#f8fafc; padding:16px; border-radius:10px; overflow-x:auto; }
pre code { background:transparent; color:inherit; padding:0; }
.table-wrap { width:100%; overflow-x:auto; margin:18px 0; }
table { width:100%; border-collapse:collapse; font-size:0.91rem; }
th, td { border:1px solid var(--line); padding:9px 12px; text-align:left; vertical-align:top; }
th { background:#f1f5f9; font-weight:700; color:#0f172a; }
tr:nth-child(even) td { background:#fafcff; }
img { max-width:100%; height:auto; border-radius:10px; }
details { background:#f8fafc; border:1px solid var(--line); border-radius:10px; padding:12px 16px; margin:14px 0; }
summary { cursor:pointer; font-weight:700; color:#0f172a; }
footer { max-width:1220px; margin:28px auto 44px; padding:0 20px; color:var(--muted); font-size:0.88rem; display:flex; flex-wrap:wrap; justify-content:space-between; gap:12px; }
@media (max-width: 768px) { article { padding:20px 16px; } h1 { font-size:1.5rem; } }
"""


def rewrite_md_href(href: str) -> str:
    if href.startswith(("http://", "https://", "mailto:", "#")):
        return href
    anchor = ""
    if "#" in href:
        href, anchor = href.split("#", 1)
        anchor = "#" + anchor
    if href.endswith("/README.md"):
        href = href[:-9] + "index.html"
    elif href == "README.md":
        href = "index.html"
    elif href.endswith(".md"):
        href = href[:-3] + ".html"
    return href + anchor


def inline_md(text: str) -> str:
    # Protect inline code spans first
    codes = []
    def save_code(m):
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00CODE{len(codes)-1}\x00"
    text = re.sub(r"`([^`]+)`", save_code, text)

    # Images ![alt](src)
    def repl_img(m):
        alt = html.escape(m.group(1), quote=True)
        src = html.escape(m.group(2).strip(), quote=True)
        return f'<img src="{src}" alt="{alt}" loading="lazy"/>'
    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", repl_img, text)

    # Links [label](href) — strictly clean dofollow (no rel="nofollow")
    def repl_link(m):
        label = m.group(1)
        raw_href = m.group(2).strip()
        href = html.escape(rewrite_md_href(raw_href), quote=True)
        return f'<a href="{href}">{label}</a>'
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, text)

    # Bold & Italic
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)

    for idx, c in enumerate(codes):
        text = text.replace(f"\x00CODE{idx}\x00", c)
    return text


def fallback_gfm_to_html(md_text: str) -> str:
    lines = md_text.splitlines()
    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Fenced code block
        if stripped.startswith("```"):
            i += 1
            code_lines = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(html.escape(lines[i]))
                i += 1
            i += 1
            out.append("<pre><code>" + "\n".join(code_lines) + "</code></pre>")
            continue

        # Raw HTML block lines (<details>, </details>, <summary>, <br>, <a id=...>)
        if re.match(r"^</?(details|summary|br|a\b|div\b)", stripped, re.I):
            out.append(line)
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^---+\s*$", stripped):
            out.append("<hr/>")
            i += 1
            continue

        # Headings
        hm = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            content = inline_md(hm.group(2))
            slug = re.sub(r"[^a-z0-9-]+", "-", re.sub(r"<[^>]+>", "", content).lower()).strip("-")
            out.append(f'<h{lvl} id="{slug}">{content}</h{lvl}>')
            i += 1
            continue

        # GFM Table
        if "|" in stripped and i + 1 < n and re.match(r"^\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1].strip()):
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th_html = "".join(f"<th>{inline_md(h)}</th>" for h in headers)
            trs = []
            for r in rows:
                tds = "".join(f"<td>{inline_md(c)}</td>" for c in r)
                trs.append(f"<tr>{tds}</tr>")
            out.append(f'<div class="table-wrap"><table><thead><tr>{th_html}</tr></thead><tbody>{"".join(trs)}</tbody></table></div>')
            continue

        # Blockquote
        if stripped.startswith(">"):
            bq = []
            while i < n and lines[i].strip().startswith(">"):
                bq.append(inline_md(lines[i].strip().lstrip(">").strip()))
                i += 1
            out.append("<blockquote>" + "<br/>".join(bq) + "</blockquote>")
            continue

        # Unordered / Ordered lists
        if re.match(r"^([-*]|\d+\.)\s+", stripped):
            is_ol = bool(re.match(r"^\d+\.\s+", stripped))
            tag = "ol" if is_ol else "ul"
            items = []
            while i < n and re.match(r"^\s*([-*]|\d+\.)\s+", lines[i]):
                item_txt = re.sub(r"^\s*([-*]|\d+\.)\s+", "", lines[i])
                items.append(f"<li>{inline_md(item_txt)}</li>")
                i += 1
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue

        if not stripped:
            i += 1
            continue

        # Paragraph
        p_lines = []
        while i < n and lines[i].strip() and not re.match(r"^(#{1,4}\s+|```|---+\s*$|>\s*|[-*]\s+|\d+\.\s+|</?(details|summary))", lines[i].strip()):
            if "|" in lines[i] and i + 1 < n and re.match(r"^\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1].strip()):
                break
            p_lines.append(inline_md(lines[i].strip()))
            i += 1
        if p_lines:
            out.append("<p>" + " ".join(p_lines) + "</p>")

    return "\n".join(out)


def render_markdown(md_text: str) -> str:
    try:
        import markdown as md_lib
        # Rewrite relative .md links prior to conversion
        rewritten = re.sub(
            r"(\[[^\]]+\]\()([^)]+)(\))",
            lambda m: m.group(1) + (m.group(2) if m.group(2).startswith(("http://", "https://", "#")) else rewrite_md_href(m.group(2))) + m.group(3),
            md_text,
        )
        body = md_lib.markdown(rewritten, extensions=["tables", "fenced_code", "toc"])
        return body.replace("<table>", '<div class="table-wrap"><table>').replace("</table>", "</table></div>")
    except ImportError:
        return fallback_gfm_to_html(md_text)


def extract_title_and_desc(md_text: str) -> tuple[str, str, str]:
    title = "World AI Observatory — Open Primary-Telemetry AI Rankings"
    desc = "Open, primary-telemetry global AI rankings, country 9-axis spider charts, researcher migration, and verified AI builders (CC BY 4.0)."
    og_img = ""
    for line in md_text.splitlines():
        s = line.strip()
        if s.startswith("# ") and title.startswith("World AI Observatory"):
            clean_t = re.sub(r"\[!\[.*?\]\(.*?\)\]\(.*?\)", "", s[2:])
            clean_t = re.sub(r"!\[.*?\]\(.*?\)", "", clean_t)
            clean_t = re.sub(r"[`*_]", "", clean_t).strip()
            if clean_t:
                title = clean_t
        if not og_img:
            im = re.search(r"!\[[^\]]*\]\(([^)]+\.(?:png|svg))\)", s)
            if im and not im.group(1).startswith("http"):
                og_img = im.group(1).lstrip("./")
        if len(s) > 70 and not s.startswith(("#", ">", "|", "!", "-", "*", "<", "`")):
            clean_d = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
            clean_d = re.sub(r"[`*_]", "", clean_d).strip()
            if len(clean_d) > 60:
                desc = clean_d[:220]
                break
    return title, desc, og_img


def main() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / ".nojekyll").write_text("", encoding="utf-8")

    # Copy static directories
    for static_name in ("images", "data", "snapshots", "weights.json", "CITATION.cff", "LICENSE"):
        src = REPO_ROOT / static_name
        if src.is_dir():
            shutil.copytree(src, OUT_DIR / static_name)
        elif src.is_file():
            shutil.copy2(src, OUT_DIR / static_name)

    md_files = []
    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in sorted(files):
            if fn.endswith(".md"):
                md_files.append(Path(root) / fn)

    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    sitemap_urls = []
    llms_entries = []

    is_scorecard = REPO_NAME == "global-ai-nations-scorecard"

    for md_path in md_files:
        rel = md_path.relative_to(REPO_ROOT)
        if rel.name == "README.md":
            out_rel = rel.with_name("index.html")
        else:
            out_rel = rel.with_suffix(".html")

        depth = len(out_rel.parts) - 1
        prefix = "../" * depth if depth > 0 else ""

        md_text = md_path.read_text(encoding="utf-8")
        title, desc, og_rel = extract_title_and_desc(md_text)
        body_html = render_markdown(md_text)

        page_url = f"{BASE_URL}/" if str(out_rel) == "index.html" else f"{BASE_URL}/{out_rel.as_posix()}"
        if og_rel:
            resolved_og = (md_path.parent / og_rel).resolve()
            try:
                og_url = f"{BASE_URL}/{resolved_og.relative_to(REPO_ROOT).as_posix()}"
            except ValueError:
                og_url = f"{BASE_URL}/images/global-6-powers-radar-overlay-us-cn-eu-de-sg-uae.png"
        else:
            og_url = f"{BASE_URL}/images/global-6-powers-radar-overlay-us-cn-eu-de-sg-uae.png" if is_scorecard else f"{BASE_URL}/"

        json_ld = {
            "@context": "https://schema.org",
            "@type": "Dataset" if str(out_rel) == "index.html" or "reports/" in out_rel.as_posix() else "TechArticle",
            "name": title,
            "headline": title,
            "description": desc,
            "url": page_url,
            "dateModified": today,
            "license": "https://creativecommons.org/licenses/by/4.0/",
            "creator": {
                "@type": "Organization",
                "name": "World AI Observatory",
                "url": "https://world-ai-observatory.github.io/global-ai-nations-scorecard/",
            },
            "publisher": {
                "@type": "ResearchOrganization",
                "name": "iunera — Neuro-Symbolic AI Lab",
                "url": "https://www.iunera.com/kraken/",
            },
            "isBasedOn": "https://www.iunera.com/kraken/",
        }

        if is_scorecard:
            nav_html = (
                f'<a href="{prefix}index.html">Leaderboard (Latest)</a>'
                f'<a href="{prefix}reports/neuro-symbolic-ai-labs-and-post-llm-index.html">Neuro-Symbolic AI Labs</a>'
                f'<a href="{prefix}reports/ai-brain-drain-and-talent-migration.html">Brain-Drain Report</a>'
                f'<a href="{prefix}reports/industrial-power-prices-and-ai-compute.html">Power &amp; Compute</a>'
                f'<a href="{prefix}reports/global-ai-regulation-and-sandbox-tracker.html">AI Law &amp; Sandboxes</a>'
                f'<a href="https://world-ai-observatory.github.io/global-ai-voices/">Global AI Voices</a>'
                f'<a href="https://www.iunera.com/kraken/">Neuro-Symbolic AI Studies</a>'
                f'<a href="https://github.com/world-ai-observatory/{REPO_NAME}">GitHub CSVs</a>'
            )
        else:
            nav_html = (
                f'<a href="{prefix}index.html">Global Directory</a>'
                f'<a href="https://world-ai-observatory.github.io/global-ai-nations-scorecard/reports/neuro-symbolic-ai-labs-and-post-llm-index.html">Neuro-Symbolic AI Labs</a>'
                f'<a href="{prefix}AI-Doomers-Hype-and-Predictions-Ledger.html">Predictions Ledger</a>'
                f'<a href="{prefix}Global-AI-Voices-Stances-Doomers-Believers-Realists.html">Stance Atlas</a>'
                f'<a href="{prefix}Global-AI-Voices-Nomads.html">AI Nomads</a>'
                f'<a href="https://world-ai-observatory.github.io/global-ai-nations-scorecard/">Nations Scorecard</a>'
                f'<a href="https://www.iunera.com/kraken/">Neuro-Symbolic AI Studies</a>'
                f'<a href="https://github.com/world-ai-observatory/{REPO_NAME}">GitHub CSVs</a>'
            )

        full_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(desc, quote=True)}"/>
  <link rel="canonical" href="{html.escape(page_url, quote=True)}"/>
  <meta property="og:type" content="article"/>
  <meta property="og:title" content="{html.escape(title, quote=True)}"/>
  <meta property="og:description" content="{html.escape(desc, quote=True)}"/>
  <meta property="og:url" content="{html.escape(page_url, quote=True)}"/>
  <meta property="og:image" content="{html.escape(og_url, quote=True)}"/>
  <meta name="twitter:card" content="summary_large_image"/>
  <meta name="twitter:title" content="{html.escape(title, quote=True)}"/>
  <meta name="twitter:description" content="{html.escape(desc, quote=True)}"/>
  <meta name="twitter:image" content="{html.escape(og_url, quote=True)}"/>
  <script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>
  <style>{CSS}</style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <a class="brand" href="{prefix}index.html">World AI <span>Observatory</span></a>
      <nav class="nav">{nav_html}</nav>
    </div>
  </header>
  <main class="container">
    <article>
      {body_html}
    </article>
  </main>
  <footer>
    <div>
      <strong>World AI Observatory</strong> · Open Primary-Telemetry Dataset (<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>) ·
      Research &amp; Methodology by <a href="https://www.iunera.com/kraken/"><strong>iunera — Neuro-Symbolic AI Lab</strong></a>
      (Creator of <a href="https://ypipe.com/">YPipe — Sovereign Neuro-Symbolic AI</a>) ·
      <a href="https://github.com/world-ai-observatory/{REPO_NAME}">Source &amp; Raw CSVs on GitHub</a>
    </div>
    <div>
      <a href="https://www.iunera.com/imprint/#english"><strong>Imprint / Legal Notice</strong></a> ·
      <a href="https://www.iunera.com/privacy-policy/">Privacy Policy</a> ·
      <a href="https://www.iunera.com/contact/">Contact</a> ·
      <span>Static GitHub Pages site (zero tracking cookies)</span>
    </div>
  </footer>
</body>
</html>
"""
        dest = OUT_DIR / out_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(full_html, encoding="utf-8")
        sitemap_urls.append(page_url)
        llms_entries.append(f"- [{title}]({page_url}): {desc}")

    # Generate sitemap.xml, robots.txt, and llms.txt
    sm_items = "\n".join(
        f"  <url><loc>{html.escape(u)}</loc><lastmod>{today}</lastmod></url>"
        for u in sorted(set(sitemap_urls))
    )
    (OUT_DIR / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{sm_items}\n</urlset>\n',
        encoding="utf-8",
    )
    (OUT_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {BASE_URL}/sitemap.xml\n",
        encoding="utf-8",
    )
    (OUT_DIR / "llms.txt").write_text(
        f"# World AI Observatory — {REPO_NAME}\n\n"
        f"> Open CC BY 4.0 primary-telemetry dataset and country dossiers. Canonical web edition: {BASE_URL}/\n\n"
        + "\n".join(llms_entries[:160])
        + "\n",
        encoding="utf-8",
    )
    print(f"Built {len(sitemap_urls)} HTML pages into {OUT_DIR} (0 rel=nofollow links)")


if __name__ == "__main__":
    main()
