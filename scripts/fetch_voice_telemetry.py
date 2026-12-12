#!/usr/bin/env python3
"""
Empirical Builder & Research Substance Telemetry Collector for Global AI Voices (4,511 human profiles).
Queries 4 free public APIs in ultra-compact batches:
  1. GitHub GraphQL API (50 handles/query -> followers, public repos, authored repo stars & flagship repo)
  2. OpenAlex REST API (50 ORCIDs/query -> peer-reviewed AI works, total citations & h-index)
  3. Hugging Face Hub API (author/org 30-day open-weight downloads & model count)
  4. Bluesky ATProto Public API (25 actors/query -> followersCount)
Cross-links data/ai-predictions-ledger.csv to attach Prediction Accountability verdicts
and outputs:
  - data/voice-telemetry-latest.csv (per-voice empirical substance metrics)
  - data/country-voice-substance-summary.csv (feeds V2-C in Global AI Nations Scorecard)
  - snapshots/YYYY-MM/voice-telemetry.csv (monthly historical archive)
"""
import csv
import datetime
import json
import math
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VOICES_CSV = REPO_ROOT / "data" / "global-ai-voices.csv"
PREDS_CSV = REPO_ROOT / "data" / "ai-predictions-ledger.csv"
OUT_VOICES_TELEMETRY = REPO_ROOT / "data" / "voice-telemetry-latest.csv"
OUT_COUNTRY_SUMMARY = REPO_ROOT / "data" / "country-voice-substance-summary.csv"

HEADERS = {
    "User-Agent": "WorldAIObservatory-Voices/2.0 (https://github.com/world-ai-observatory/global-ai-voices; mailto:research@iunera.com)",
    "Accept": "application/json",
}

GH_RESERVED = {"orgs", "topics", "features", "about", "settings", "sponsors", "explore", "marketplace"}
HF_RESERVED = {"datasets", "spaces", "models", "docs", "blog", "papers", "collections"}


def get_github_token() -> str:
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if tok:
        return tok
    try:
        return subprocess.check_output(["gh", "auth", "token"], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def http_get_json(url: str, extra_headers: dict | None = None, retries: int = 3) -> dict | list:
    hdrs = dict(HEADERS)
    if extra_headers:
        hdrs.update(extra_headers)
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2.5 * (attempt + 1))
                continue
            raise
        except Exception:
            if attempt < retries - 1:
                time.sleep(2.0 * (attempt + 1))
                continue
            raise
    return {}


def fetch_github_batches(handles: list[str], token: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not token or not handles:
        print("  [WARN] No GITHUB_TOKEN found; skipping GitHub GraphQL batch enrichment.")
        return out

    print(f"1/4 Fetching GitHub GraphQL telemetry for {len(handles)} unique handles ({math.ceil(len(handles)/40)} batches)...")
    gh_headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": HEADERS["User-Agent"],
    }
    clean_handles = [h for h in handles if re.match(r"^[A-Za-z0-9-]+$", h)]
    batch_size = 40
    for b_start in range(0, len(clean_handles), batch_size):
        chunk = clean_handles[b_start : b_start + batch_size]
        fields = []
        for idx, h in enumerate(chunk):
            fields.append(
                f'a{idx}: repositoryOwner(login: "{h}") {{ '
                f'login '
                f'... on User {{ followers {{ totalCount }} repositories(first: 6, ownerAffiliations: OWNER, isFork: false, orderBy: {{field: STARGAZERS, direction: DESC}}) {{ totalCount nodes {{ name stargazerCount }} }} }} '
                f'... on Organization {{ repositories(first: 6, isFork: false, orderBy: {{field: STARGAZERS, direction: DESC}}) {{ totalCount nodes {{ name stargazerCount }} }} }} '
                f'}}'
            )
        query = "query { " + " ".join(fields) + " }"
        payload = json.dumps({"query": query}).encode("utf-8")
        try:
            req = urllib.request.Request("https://api.github.com/graphql", data=payload, headers=gh_headers, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            data = res.get("data") or {}
            for idx, h in enumerate(chunk):
                node = data.get(f"a{idx}")
                if not node:
                    continue
                followers = int(((node.get("followers") or {}).get("totalCount")) or 0)
                repos_obj = node.get("repositories") or {}
                repo_cnt = int(repos_obj.get("totalCount") or 0)
                rnodes = repos_obj.get("nodes") or []
                top_stars = sum(int(rn.get("stargazerCount") or 0) for rn in rnodes)
                best_repo = ""
                if rnodes and int(rnodes[0].get("stargazerCount") or 0) > 0:
                    best_repo = f"{node.get('login', h)}/{rnodes[0]['name']} ({rnodes[0]['stargazerCount']:,}★)"
                out[h.lower()] = {
                    "gh_followers": followers,
                    "gh_public_repos": repo_cnt,
                    "gh_top6_stars": top_stars,
                    "gh_flagship_repo": best_repo,
                }
        except Exception as e:
            print(f"  [WARN] GitHub GraphQL batch {b_start}: {e}")
        time.sleep(0.15)
    return out


def fetch_openalex_orcid_batches(orcids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not orcids:
        return out
    print(f"2/4 Fetching OpenAlex author citation & h-index telemetry for {len(orcids)} ORCIDs ({math.ceil(len(orcids)/45)} batches)...")
    batch_size = 45
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    for b_start in range(0, len(orcids), batch_size):
        chunk = orcids[b_start : b_start + batch_size]
        flt = "|".join(f"https://orcid.org/{oid}" for oid in chunk)
        url = (
            f"https://api.openalex.org/authors?filter=orcid:{urllib.parse.quote(flt, safe=':|/')}"
            f"&per-page=50&select=id,orcid,display_name,works_count,cited_by_count,summary_stats"
            f"&mailto=research@iunera.com"
        )
        if api_key:
            url += f"&api_key={urllib.parse.quote(api_key)}"
        try:
            res = http_get_json(url)
            for auth in (res.get("results") or []):
                raw_orc = (auth.get("orcid") or "").rsplit("/", 1)[-1].upper()
                if not raw_orc:
                    continue
                h_idx = int(((auth.get("summary_stats") or {}).get("h_index")) or 0)
                out[raw_orc] = {
                    "oa_works": int(auth.get("works_count") or 0),
                    "oa_citations": int(auth.get("cited_by_count") or 0),
                    "oa_h_index": h_idx,
                }
        except Exception as e:
            print(f"  [WARN] OpenAlex ORCID batch {b_start}: {e}")
        time.sleep(0.22)
    return out


def fetch_hf_authors(hf_handles: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not hf_handles:
        return out
    print(f"3/4 Fetching Hugging Face Hub 30d open-weight downloads for {len(hf_handles)} handles...")
    for h in hf_handles:
        url = f"https://huggingface.co/api/models?author={urllib.parse.quote(h)}&limit=50&sort=downloads&direction=-1"
        try:
            models = http_get_json(url)
            if isinstance(models, list) and models:
                dl = sum(int(m.get("downloads") or 0) for m in models)
                likes = sum(int(m.get("likes") or 0) for m in models)
                top_m = models[0].get("id") or ""
                out[h.lower()] = {
                    "hf_downloads_30d": dl,
                    "hf_likes": likes,
                    "hf_models_sampled": len(models),
                    "hf_top_model": top_m,
                }
        except Exception:
            pass
        time.sleep(0.12)
    return out


def fetch_bluesky_batches(actors: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    if not actors:
        return out
    print(f"4/4 Fetching Bluesky public follower counts for {len(actors)} handles...")
    for b_start in range(0, len(actors), 25):
        chunk = actors[b_start : b_start + 25]
        qs = "&".join(f"actors={urllib.parse.quote(a)}" for a in chunk)
        url = f"https://public.api.bsky.app/xrpc/app.bsky.actor.getProfiles?{qs}"
        try:
            res = http_get_json(url)
            for prof in (res.get("profiles") or []):
                handle = (prof.get("handle") or "").lower()
                out[handle] = int(prof.get("followersCount") or 0)
        except Exception:
            pass
        time.sleep(0.1)
    return out


def load_predictions_map() -> dict[str, str]:
    if not PREDS_CSV.exists():
        return {}
    pmap = {}
    for row in csv.DictReader(PREDS_CSV.open(encoding="utf-8")):
        voice = (row.get("person_or_group") or row.get("voice_or_signatory") or "").strip()
        verdict = (row.get("empirical_status_2026") or row.get("empirical_verdict_2026") or "").strip()
        pid = (row.get("id") or "").strip()
        if voice and verdict:
            base_name = voice.split("(")[0].strip().lower()
            pmap[base_name] = f"{pid}: {verdict}"
    return pmap


def main() -> None:
    rows = list(csv.DictReader(VOICES_CSV.open(encoding="utf-8")))

    gh_set, hf_set, orcid_set, bsky_set = set(), set(), set(), set()
    voice_handles = []

    for r in rows:
        pm = r["platforms_markdown"]
        ghs = [m for m in re.findall(r"https?://github\.com/([A-Za-z0-9_.-]+)(?:[\)\"/]|$)", pm) if m.lower() not in GH_RESERVED]
        hfs = [m for m in re.findall(r"https?://huggingface\.co/([A-Za-z0-9_.-]+)(?:[\)\"/]|$)", pm) if m.lower() not in HF_RESERVED]
        orcs = [m.upper() for m in re.findall(r"https?://orcid\.org/([0-9Xx-]+)", pm)]
        bskys = [m.lower() for m in re.findall(r"https?://bsky\.app/profile/([A-Za-z0-9_.-]+)", pm)]
        for g in ghs:
            gh_set.add(g)
        for h in hfs:
            hf_set.add(h)
        for o in orcs:
            orcid_set.add(o)
        for b in bskys:
            bsky_set.add(b)
        voice_handles.append((ghs, hfs, orcs, bskys))

    token = get_github_token()
    gh_data = fetch_github_batches(sorted(gh_set), token)
    oa_data = fetch_openalex_orcid_batches(sorted(orcid_set))
    hf_data = fetch_hf_authors(sorted(hf_set))
    bsky_data = fetch_bluesky_batches(sorted(bsky_set))
    preds_map = load_predictions_map()

    out_rows = []
    by_country: dict[str, list[dict]] = defaultdict(list)

    for r, (ghs, hfs, orcs, bskys) in zip(rows, voice_handles):
        gh_stars = sum(gh_data.get(g.lower(), {}).get("gh_top6_stars", 0) for g in set(x.lower() for x in ghs))
        gh_foll = max([gh_data.get(g.lower(), {}).get("gh_followers", 0) for g in ghs] + [0])
        gh_repos = sum(gh_data.get(g.lower(), {}).get("gh_public_repos", 0) for g in set(x.lower() for x in ghs))
        best_gh_entry = max([gh_data.get(g.lower(), {}) for g in ghs] + [{}], key=lambda d: d.get("gh_top6_stars", 0))
        gh_best = best_gh_entry.get("gh_flagship_repo", "")

        oa_cit = max([oa_data.get(o, {}).get("oa_citations", 0) for o in orcs] + [0])
        oa_h = max([oa_data.get(o, {}).get("oa_h_index", 0) for o in orcs] + [0])
        oa_wks = max([oa_data.get(o, {}).get("oa_works", 0) for o in orcs] + [0])

        hf_dl = sum(hf_data.get(h.lower(), {}).get("hf_downloads_30d", 0) for h in set(x.lower() for x in hfs))
        hf_best = next((hf_data.get(h.lower(), {}).get("hf_top_model", "") for h in hfs if hf_data.get(h.lower(), {}).get("hf_top_model")), "")

        bsky_foll = max([bsky_data.get(b, 0) for b in bskys] + [0])

        # Compute objective Builder & Research Substance Score (0-100 log-damped across code stars, academic citations/h-index, and open-weight downloads)
        code_sig = min(100.0, math.log10(1.0 + gh_stars + 2.0 * gh_foll) / math.log10(1.0 + 250000.0) * 100.0)
        res_sig = min(100.0, math.log10(1.0 + oa_cit + 150.0 * oa_h) / math.log10(1.0 + 300000.0) * 100.0)
        hf_sig = min(100.0, math.log10(1.0 + hf_dl) / math.log10(1.0 + 20000000.0) * 100.0)
        comm_sig = min(100.0, math.log10(1.0 + bsky_foll + gh_foll) / math.log10(1.0 + 150000.0) * 100.0)

        signals = sorted([code_sig, res_sig, hf_sig, comm_sig], reverse=True)
        # Substance score rewards peak mastery in research OR open-source shipping + breadth across secondary channels
        substance = round(min(100.0, 0.62 * signals[0] + 0.25 * signals[1] + 0.13 * signals[2]), 1)

        clean_person = r["name_or_organization"].split("(")[0].replace("Prof.", "").replace("Dr.", "").strip().lower()
        pred_badge = ""
        for pk, pv in preds_map.items():
            if pk and (pk in clean_person or clean_person in pk) and len(clean_person) >= 6:
                pred_badge = pv
                break

        rec = {
            "iso": r["iso"],
            "country_or_group": r["country_or_group"],
            "entry_number": int(r["entry_number"]),
            "name": r["name_or_organization"],
            "stance_category": r["stance_category"],
            "role_track": r["role_track"],
            "substance_score_0_100": substance,
            "github_top_stars": gh_stars,
            "github_followers": gh_foll,
            "github_public_repos": gh_repos,
            "github_flagship_repo": gh_best,
            "openalex_citations": oa_cit,
            "openalex_h_index": oa_h,
            "openalex_works": oa_wks,
            "hf_30d_downloads": hf_dl,
            "hf_top_model": hf_best,
            "bluesky_followers": bsky_foll,
            "prediction_audit_verdict": pred_badge,
            "markdown_file": r["markdown_file"],
        }
        out_rows.append(rec)
        by_country[r["iso"]].append(rec)

    OUT_VOICES_TELEMETRY.parent.mkdir(parents=True, exist_ok=True)
    v_fields = list(out_rows[0].keys())
    with OUT_VOICES_TELEMETRY.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=v_fields)
        w.writeheader()
        w.writerows(out_rows)

    # Archive monthly snapshot
    edition = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m")
    snap_dir = REPO_ROOT / "snapshots" / edition
    snap_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(OUT_VOICES_TELEMETRY, snap_dir / "voice-telemetry.csv")

    # Country summary CSV (feeds Prompt V2-C in Global AI Nations Scorecard)
    c_fields = [
        "iso", "country_or_group", "voices_count", "substance_verified_voices",
        "top25_mean_substance_score", "sum_github_stars", "sum_openalex_citations",
        "sum_hf_30d_downloads", "top_cited_researcher", "top_oss_builder"
    ]
    with OUT_COUNTRY_SUMMARY.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=c_fields)
        w.writeheader()
        for iso, items in sorted(by_country.items()):
            top25 = sorted(items, key=lambda x: x["substance_score_0_100"], reverse=True)[:25]
            mean_sub = round(sum(x["substance_score_0_100"] for x in top25) / max(len(top25), 1), 1)
            ver_cnt = sum(1 for x in items if x["substance_score_0_100"] > 0)
            best_res = max(items, key=lambda x: x["openalex_citations"])
            best_oss = max(items, key=lambda x: x["github_top_stars"] + x["hf_30d_downloads"] // 50)
            w.writerow({
                "iso": iso,
                "country_or_group": items[0]["country_or_group"],
                "voices_count": len(items),
                "substance_verified_voices": ver_cnt,
                "top25_mean_substance_score": mean_sub,
                "sum_github_stars": sum(x["github_top_stars"] for x in items),
                "sum_openalex_citations": sum(x["openalex_citations"] for x in items),
                "sum_hf_30d_downloads": sum(x["hf_30d_downloads"] for x in items),
                "top_cited_researcher": f"{best_res['name']} ({best_res['openalex_citations']:,} citations)" if best_res["openalex_citations"] > 0 else "—",
                "top_oss_builder": f"{best_oss['name']} ({best_oss['github_top_stars']:,}★)" if best_oss["github_top_stars"] > 0 else "—",
            })

    print(f"Wrote {OUT_VOICES_TELEMETRY} ({len(out_rows)} voices) and {OUT_COUNTRY_SUMMARY} ({len(by_country)} groups)")


if __name__ == "__main__":
    main()
