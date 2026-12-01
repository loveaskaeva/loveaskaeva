#!/usr/bin/env python3
"""Fetch live GitHub metrics via GraphQL and regenerate dark/light stats SVGs."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import urllib.request
from pathlib import Path

FONT_SANS = "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
FONT_MONO = "'JetBrains Mono', 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace"

THEMES = {
    "dark": {
        "surface": "#111622",
        "surface_alt": "#161E2E",
        "border": "#222D40",
        "divider": "#1C2536",
        "text": "#F1F5F9",
        "text_muted": "#94A3B8",
        "text_dim": "#64748B",
        "accent": "#38BDF8",
        "accent2": "#60A5FA",
        "green": "#34D399",
        "heat": ["#161E2E", "#113A57", "#175B87", "#1F85C2", "#38BDF8"],
    },
    "light": {
        "surface": "#F8FAFC",
        "surface_alt": "#F1F5F9",
        "border": "#E2E8F0",
        "divider": "#E2E8F0",
        "text": "#0F172A",
        "text_muted": "#475569",
        "text_dim": "#64748B",
        "accent": "#0284C7",
        "accent2": "#2563EB",
        "green": "#059669",
        "heat": ["#E2E8F0", "#BAE6FD", "#7DD3FC", "#38BDF8", "#0284C7"],
    },
}

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    repositories(first: 100, privacy: PUBLIC, isFork: false) {
      totalCount
      nodes {
        primaryLanguage { name }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalRepositoryContributions
      totalPullRequestContributions
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch_github_user(login: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": login}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "loveaskaeva-profile-updater",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]["user"]


def measure_mono(text: str, font_size: float = 10.5) -> int:
    return int(-(-len(text) * (font_size * 0.62) // 1))


def heat_level(count: int) -> int:
    if count <= 0:
        return 0
    if count <= 2:
        return 1
    if count <= 5:
        return 2
    if count <= 9:
        return 3
    return 4


def render_stats_svg(user: dict, mode: str, login: str) -> str:
    t = THEMES[mode]
    width, height = 860, 252

    repos = user.get("repositories") or {}
    repo_nodes = repos.get("nodes") or []
    total_repos = repos.get("totalCount", len(repo_nodes))

    cc = user.get("contributionsCollection") or {}
    cal = cc.get("contributionCalendar") or {}
    weeks = (cal.get("weeks") or [])[-52:]
    total_contribs = cal.get("totalContributions", 0)
    commits = cc.get("totalCommitContributions", 0)
    prs = cc.get("totalPullRequestContributions", 0)
    created_repos = cc.get("totalRepositoryContributions", 0)

    created_raw = user.get("createdAt") or ""
    since_label = "Dec 2024"
    if created_raw:
        parsed = dt.datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
        since_label = parsed.strftime("%b %Y")

    counts: dict[str, int] = {}
    for node in repo_nodes:
        lang = (node.get("primaryLanguage") or {}).get("name")
        if lang:
            counts[lang] = counts.get(lang, 0) + 1
    sorted_langs = sorted(counts.items(), key=lambda item: item[1], reverse=True)
    total_lang_repos = sum(c for _, c in sorted_langs) or 1

    metrics = [
        ("PUBLIC REPOS", str(total_repos), f"since {since_label}"),
        ("CONTRIBUTIONS", str(total_contribs), "last 12 months"),
        ("COMMITS (1Y)", str(commits), "git activity"),
        ("NEW REPOS / PRS", f"{created_repos} / {prs}", "created & merged"),
    ]

    tiles = []
    for idx, (label, val, sub) in enumerate(metrics):
        col, row = idx % 2, idx // 2
        x = 22 + col * 158
        y = 54 + row * 86
        tiles.append(
            f'<g transform="translate({x}, {y})">\n'
            f'    <rect width="148" height="76" rx="10" fill="{t["surface_alt"]}" stroke="{t["border"]}" stroke-width="1"/>\n'
            f'    <text x="14" y="21" font-family="{FONT_MONO}" font-size="10" font-weight="600" letter-spacing="0.4" fill="{t["text_dim"]}">{html.escape(label)}</text>\n'
            f'    <text x="14" y="49" font-family="{FONT_SANS}" font-size="22" font-weight="700" fill="{t["text"]}">{html.escape(val)}</text>\n'
            f'    <text x="14" y="65" font-family="{FONT_MONO}" font-size="10" fill="{t["text_muted"]}">{html.escape(sub)}</text>\n'
            f"  </g>"
        )

    cells = []
    grid_x, grid_y, cell, step = 362, 54, 7, 9
    for w_idx, week in enumerate(weeks):
        for d_idx, day in enumerate(week.get("contributionDays") or []):
            lvl = heat_level(int(day.get("contributionCount") or 0))
            cx = grid_x + w_idx * step
            cy = grid_y + d_idx * step
            cells.append(f'<rect x="{cx}" y="{cy}" width="{cell}" height="{cell}" rx="2" fill="{t["heat"][lvl]}"/>')

    lang_colors = {
        "Python": t["accent"],
        "HTML": "#60A5FA",
        "JavaScript": "#34D399",
        "Kotlin": "#818CF8",
        "TypeScript": "#38BDF8",
    }
    fallback_palette = [t["accent"], t["accent2"], t["green"], "#818CF8", "#94A3B8"]

    bar_x, bar_y, bar_w, bar_h = 362, 160, 466, 10
    bx = bar_x
    bar_segs = []
    legend_nodes = []
    lx, ly = 362, 186

    top_langs = sorted_langs[:5]
    for idx, (lang, cnt) in enumerate(top_langs):
        pct = round((cnt / total_lang_repos) * 100)
        if idx == len(top_langs) - 1:
            seg_w = max(8, bar_x + bar_w - bx)
        else:
            seg_w = max(10, round((cnt / total_lang_repos) * bar_w))
        color = lang_colors.get(lang, fallback_palette[idx % len(fallback_palette)])
        bar_segs.append(f'<rect x="{bx}" y="{bar_y}" width="{max(2, seg_w - 2)}" height="{bar_h}" rx="3" fill="{color}"/>')
        bx += seg_w

        label_txt = f"{lang} {pct}%"
        item_w = 12 + measure_mono(label_txt, 10) + 10
        if lx + item_w > width - 24:
            lx = 362
            ly += 18
        legend_nodes.append(
            f'<g transform="translate({lx}, {ly})">'
            f'<circle cx="4" cy="4" r="3.6" fill="{color}"/>'
            f'<text x="12" y="8" font-family="{FONT_MONO}" font-size="10" fill="{t["text_muted"]}">{html.escape(label_txt)}</text>'
            f"</g>"
        )
        lx += item_w

    tiles_svg = "\n  ".join(tiles)
    cells_svg = "".join(cells)
    bar_segs_svg = "\n  ".join(bar_segs)
    legend_svg = "\n  ".join(legend_nodes)

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="GitHub Activity and Language Snapshot">\n'
        f'  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="14" fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1"/>\n'
        f'  <text x="22" y="30" font-family="{FONT_MONO}" font-size="11.5" font-weight="600" letter-spacing="0.7" fill="{t["accent"]}">GITHUB SNAPSHOT</text>\n'
        f'  <line x1="342" y1="22" x2="342" y2="{height - 22}" stroke="{t["divider"]}" stroke-width="1"/>\n\n'
        f'  {tiles_svg}\n\n'
        f'  <text x="362" y="30" font-family="{FONT_MONO}" font-size="11.5" font-weight="600" letter-spacing="0.7" fill="{t["accent"]}">CONTRIBUTION CALENDAR (52W)</text>\n'
        f'  <text x="{width - 32}" y="30" text-anchor="end" font-family="{FONT_MONO}" font-size="11" fill="{t["text_dim"]}">{total_contribs} total</text>\n'
        f'  {cells_svg}\n\n'
        f'  <text x="362" y="148" font-family="{FONT_MONO}" font-size="10.5" font-weight="600" letter-spacing="0.5" fill="{t["text_dim"]}">PRIMARY LANGUAGES BY REPOSITORY</text>\n'
        f'  {bar_segs_svg}\n'
        f'  {legend_svg}\n'
        f'  <text x="362" y="232" font-family="{FONT_MONO}" font-size="10" fill="{t["text_dim"]}">Auto-synced via GitHub Actions · @{html.escape(login)}</text>\n'
        f"</svg>\n"
    )


def main() -> None:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN environment variable is required")
    login = os.environ.get("GITHUB_LOGIN", "loveaskaeva")
    user = fetch_github_user(login, token)

    assets_dir = Path(__file__).resolve().parents[2] / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    for mode in ("dark", "light"):
        (assets_dir / f"stats-{mode}.svg").write_text(render_stats_svg(user, mode, login), encoding="utf-8")


if __name__ == "__main__":
    main()
