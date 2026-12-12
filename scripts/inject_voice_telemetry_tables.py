#!/usr/bin/env python3
"""
Inject idempotent Live Builder & Research Substance Leaderboards (from data/voice-telemetry-latest.csv)
and Journalist Copy-Paste Citation Boxes into README.md and all 53 Global-AI-Voices-*.md country dossiers.
"""
import csv
import datetime
import os
import re
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TELEM_CSV = REPO_ROOT / "data" / "voice-telemetry-latest.csv"
SUMMARY_CSV = REPO_ROOT / "data" / "country-voice-substance-summary.csv"
SCORECARD_CSV = REPO_ROOT.parent / "global-ai-nations-scorecard" / "data" / "global-ai-nations-scorecard.csv"

EDITION = os.environ.get("VOICES_EDITION", datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m"))
PAGES_URL = "https://world-ai-observatory.github.io/global-ai-voices"
SC_PAGES_URL = "https://world-ai-observatory.github.io/global-ai-nations-scorecard"

MARKER_START = "<!-- LIVE-VOICE-TELEMETRY:START -->"
MARKER_END = "<!-- LIVE-VOICE-TELEMETRY:END -->"


def upsert_block(md_text: str, block: str, before_heading: str) -> str:
    wrapped = f"{MARKER_START}\n{block.strip()}\n{MARKER_END}"
    if MARKER_START in md_text and MARKER_END in md_text:
        return re.sub(
            rf"{re.escape(MARKER_START)}.*?{re.escape(MARKER_END)}",
            lambda _: wrapped,
            md_text,
            flags=re.S,
        )
    if before_heading in md_text:
        return md_text.replace(before_heading, f"{wrapped}\n\n---\n\n{before_heading}", 1)
    return md_text + "\n\n" + wrapped + "\n"


def fmt_artifact(r: dict) -> str:
    parts = []
    if r["github_flagship_repo"]:
        parts.append(f"`{r['github_flagship_repo']}`")
    if r["hf_top_model"] and int(r["hf_30d_downloads"]) > 0:
        parts.append(f"HF `{r['hf_top_model']}` (`{int(r['hf_30d_downloads']):,}` dl/30d)")
    if int(r["openalex_works"]) > 0 and not parts:
        parts.append(f"`{int(r['openalex_works']):,}` peer-reviewed OpenAlex works")
    if r["prediction_audit_verdict"]:
        icon = "✅" if "Vindicated" in r["prediction_audit_verdict"] else "⚠️"
        parts.append(f"{icon} [{r['prediction_audit_verdict']}](AI-Doomers-Hype-and-Predictions-Ledger.md)")
    return " · ".join(parts) if parts else "Verified ecosystem voice"


def main() -> None:
    if not TELEM_CSV.exists():
        raise SystemExit(f"Missing {TELEM_CSV}; run fetch_voice_telemetry.py first.")

    t_rows = list(csv.DictReader(TELEM_CSV.open(encoding="utf-8")))
    by_file: dict[str, list[dict]] = defaultdict(list)
    for r in t_rows:
        by_file[r["markdown_file"]].append(r)

    sc_by_iso = {}
    if SCORECARD_CSV.exists():
        sc_by_iso = {r["iso"]: r for r in csv.DictReader(SCORECARD_CSV.open(encoding="utf-8"))}

    # 1. Update each of the 53 Global-AI-Voices-*.md files
    updated_files = 0
    for md_file, items in sorted(by_file.items()):
        p = REPO_ROOT / md_file
        if not p.exists():
            continue
        iso = items[0]["iso"]
        cgroup = items[0]["country_or_group"]
        html_name = p.stem + ".html"

        # Top 10 by Substance Score (breaking ties by citations + stars)
        ranked = sorted(
            [x for x in items if float(x["substance_score_0_100"]) > 0],
            key=lambda x: (
                -float(x["substance_score_0_100"]),
                -int(x["openalex_citations"]),
                -int(x["github_top_stars"]),
            ),
        )[:10]

        if not ranked:
            continue

        tot_stars = sum(int(x["github_top_stars"]) for x in items)
        tot_cit = sum(int(x["openalex_citations"]) for x in items)
        tot_hf = sum(int(x["hf_30d_downloads"]) for x in items)

        rows_md = []
        for idx, r in enumerate(ranked, 1):
            cit_s = f"`{int(r['openalex_citations']):,}` *(h={r['openalex_h_index']})*" if int(r["openalex_citations"]) > 0 else "—"
            star_s = f"`{int(r['github_top_stars']):,}★` *({int(r['github_followers']):,} foll.)*" if (int(r["github_top_stars"]) > 0 or int(r["github_followers"]) > 0) else "—"
            rows_md.append(
                f"| `#{idx}` | **{r['name']}** | **`{float(r['substance_score_0_100']):.1f}`** | {cit_s} | {star_s} | `{r['role_track']}` | {fmt_artifact(r)} |"
            )

        block = f"""## 🔬 Live Builder & Research Substance Leaderboard — {cgroup} (`Edition {EDITION}`)

> **📰 Journalist & University Press Quick-Cite (`CC BY 4.0` · Zero Opinion Polls):**
> - **Interactive Web Edition (`dofollow`):** **[{PAGES_URL}/{html_name}]({PAGES_URL}/{html_name})** · **Raw Telemetry CSV:** [`data/voice-telemetry-latest.csv`](data/voice-telemetry-latest.csv)
> - **Aggregate `{iso}` Builder & Research Footprint (`{len(items)}` Featured Humans):** **`{tot_cit:,}`** peer-reviewed OpenAlex citations · **`{tot_stars:,}★`** authored GitHub repository stars · **`{tot_hf:,}`** 30-day Hugging Face open-weight downloads.
> - **Press Citation:** *"World AI Observatory ({EDITION}): Global AI Voices — {cgroup} Substance & Builder Leaderboard. Open Dataset: {PAGES_URL}/{html_name}"*

| Substance Rank | Verified Researcher / Builder | Substance (`0–100`) | OpenAlex Citations *(h-Index)* | Authored GitHub Stars *(Followers)* | Track | Flagship Shipped Code, Models & Forecast Record |
| :---: | :--- | :---: | :---: | :---: | :---: | :--- |
{chr(10).join(rows_md)}"""

        txt = p.read_text(encoding="utf-8")
        # Sync National AI Readiness banner score if present in Global AI Nations Scorecard
        if iso in sc_by_iso:
            sc = sc_by_iso[iso]
            rk_txt = "EU-27 Bloc" if iso == "EU27" else f"Rank `#{sc['rank_2026']}`"
            sc_slug = Path(sc["github_country_report"]).stem + ".html"
            sw_slug = Path(sc["swot_analysis_md"]).stem + ".html"
            txt = re.sub(
                r"> \*\*📊 National AI Readiness & SWOT Context[^\n]+",
                f"> **📊 National AI Readiness & SWOT Context (`{iso}` · `{EDITION}`):** Latest Score: **`{float(sc['unified_score_2026']):.1f}%`** ({rk_txt}) · Workforce Skill Multiplier: **`{float(sc['p9_human_ai_reinforcement_hair']):.1f}%`** · [9-Axis Country Scorecard]({SC_PAGES_URL}/countries/{sc_slug}) · [Strategic AI SWOT & Red Lines]({SC_PAGES_URL}/countries/{sw_slug})",
                txt,
            )

        new_txt = upsert_block(txt, block, "## 🧭 AI Worldview & Stance Breakdown")
        p.write_text(new_txt, encoding="utf-8")
        updated_files += 1

    # 2. Update master README.md with Global Substance vs. Hype Telemetry Leaderboards
    dedup_people: dict[str, dict] = {}
    for r in t_rows:
        base_key = re.sub(r"^(prof\.?|dr\.?|sir|h\.e\.?)\s+", "", r["name"].split("(")[0].strip(), flags=re.I)
        base_key = re.sub(r"^(prof\.?|dr\.?)\s+", "", base_key, flags=re.I).split(",")[0].strip().lower()
        prev = dedup_people.get(base_key)
        if not prev or float(r["substance_score_0_100"]) > float(prev["substance_score_0_100"]):
            dedup_people[base_key] = r

    uniq_list = list(dedup_people.values())
    top_sci = sorted(uniq_list, key=lambda x: (-int(x["openalex_citations"]), -int(x["openalex_h_index"])))[:12]
    top_oss = []
    seen_flagships = set()
    for cand in sorted(uniq_list, key=lambda x: (-int(x["github_top_stars"]), -int(x["github_followers"]))):
        repo_key = cand["github_flagship_repo"].split(" ")[0].lower() if cand["github_flagship_repo"] else ""
        if repo_key and repo_key in seen_flagships:
            continue
        if repo_key:
            seen_flagships.add(repo_key)
        top_oss.append(cand)
        if len(top_oss) == 12:
            break

    sci_lines = []
    for i, r in enumerate(top_sci, 1):
        md_link = r["markdown_file"]
        sci_lines.append(
            f"| `#{i}` | **[{r['name']}]({md_link})** (`{r['iso']}`) | **`{int(r['openalex_citations']):,}`** | `{r['openalex_h_index']}` | `{int(r['openalex_works']):,}` | `{r['stance_category']}` | {fmt_artifact(r)} |"
        )

    oss_lines = []
    for i, r in enumerate(top_oss, 1):
        md_link = r["markdown_file"]
        oss_lines.append(
            f"| `#{i}` | **[{r['name']}]({md_link})** (`{r['iso']}`) | **`{int(r['github_top_stars']):,}★`** | `{int(r['github_followers']):,}` | **`{float(r['substance_score_0_100']):.1f}`** | `{r['stance_category']}` | {fmt_artifact(r)} |"
        )

    readme_block = f"""## 🔬 Live Empirical Substance Telemetry (`Edition {EDITION}` · `4,511` Audited Humans)

> **🌐 Interactive Web & Press Edition (`dofollow` SEO):** **[`{PAGES_URL}/`]({PAGES_URL}/)** · **Companion Ranking:** **[Global AI Nations Scorecard (`{EDITION}`)]({SC_PAGES_URL}/)**
> - **Substance Over Hype:** Every featured human profile is audited monthly against **GitHub GraphQL** (authored non-fork repository stars & followers), **OpenAlex** (`ORCID`-matched peer-reviewed citations & `h-index`), **Hugging Face Hub** (30-day open-weight downloads), **Bluesky**, and the **[AI Doomers & Hype Predictions Ledger](AI-Doomers-Hype-and-Predictions-Ledger.md)**.
> - **Download Live Datasets:** [`data/voice-telemetry-latest.csv`](data/voice-telemetry-latest.csv) (`4,511` voices) · [`data/country-voice-substance-summary.csv`](data/country-voice-substance-summary.csv) (`53` country/group aggregates feeding `Dimension 9` of the Nations Scorecard) · Monthly Archive: [`snapshots/{EDITION}/voice-telemetry.csv`](snapshots/{EDITION}/voice-telemetry.csv).

### 🛠️ Top 12 Open-Source AI Builders Worldwide (by Live Authored GitHub Stars — `{EDITION}`)

| Rank | Builder (`Country`) | Authored Top-Repo Stars | GitHub Followers | Substance Score | Worldview Camp | Flagship Open-Source Repository / Model |
| :---: | :--- | :---: | :---: | :---: | :--- | :--- |
{chr(10).join(oss_lines)}

### 🎓 Top 12 Most-Cited AI Scientists in the Directory (by `ORCID`-Verified `OpenAlex` Citations — `{EDITION}`)

| Rank | Scientist (`Country`) | OpenAlex Citations | `h-Index` | Peer-Reviewed Works | Worldview Camp | Notes & Forecast Accountability |
| :---: | :--- | :---: | :---: | :---: | :--- | :--- |
{chr(10).join(sci_lines)}"""

    rm_path = REPO_ROOT / "README.md"
    rm_txt = rm_path.read_text(encoding="utf-8")
    rm_txt = upsert_block(rm_txt, readme_block, "## 🌍 Top 10 Global AI Voices")
    rm_path.write_text(rm_txt, encoding="utf-8")

    print(f"Injected live {EDITION} voice substance leaderboards into README.md + {updated_files} country files")


if __name__ == "__main__":
    main()
