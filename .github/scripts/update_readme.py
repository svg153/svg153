#!/usr/bin/env python3
"""Auto-update the README recent-activity section with repo data.

Reads its configuration from auto_content.yml and replaces the content
between the REPO_SECTION markers in README.md.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

import yaml

MONTHS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]

REPO_ROOT = Path(__file__).resolve().parents[2]
README_PATH = REPO_ROOT / "README.md"
CONFIG_PATH = REPO_ROOT / "auto_content.yml"
REPO_SECTION_START = "<!-- REPO_SECTION_START -->"
REPO_SECTION_END = "<!-- REPO_SECTION_END -->"


def _load_config(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("auto_content.yml must contain a top-level YAML mapping.")
    return data


def _http_get(url: str, headers: Dict[str, str]) -> bytes:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    except urllib.error.HTTPError as err:
        details = err.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP error {err.code} for {url}: {details}") from err


def _github_headers(token: str) -> Dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "svg153-readme-bot",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _fetch_repos(token: str, owner: str, sort: str) -> List[Dict]:
    url = (
        f"https://api.github.com/users/{owner}/repos"
        f"?per_page=100&type=owner&sort={sort}&direction=desc"
    )
    return json.loads(_http_get(url, headers=_github_headers(token)))


def _parse_date(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def _format_date(value: str) -> str:
    date = _parse_date(value)
    return f"{date.day:02d} {MONTHS[date.month - 1]} {date.year}"


def _sanitize_md(text: str | None) -> str:
    if not text:
        return "_No description_"
    return text.replace("|", "\\|")


def _select_active_repos(repos: List[Dict], limit: int, days: int) -> List[Dict]:
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    filtered = [repo for repo in repos if _parse_date(repo["pushed_at"]) >= cutoff]
    if len(filtered) < limit:
        filtered = repos[:limit]
    return filtered[:limit]


def _build_repo_table(rows: List[Tuple[str, str, str]], header: Tuple[str, str, str]) -> str:
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * len(header)) + " |"]
    if not rows:
        lines.append("| _No data_ |  |  |")
        return "\n".join(lines)
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _build_repo_md(new_repos: List[Dict], active_repos: List[Dict]) -> str:
    new_rows = [
        (
            f"[{repo['name']}]({repo['html_url']})",
            _sanitize_md(repo.get("description")),
            _format_date(repo["created_at"]),
        )
        for repo in new_repos
    ]
    new_table = _build_repo_table(new_rows, ("Repository", "Description", "Created"))

    active_rows = [
        (
            f"[{repo['name']}]({repo['html_url']})",
            _sanitize_md(repo.get("description")),
            _format_date(repo["pushed_at"]),
        )
        for repo in active_repos
    ]
    active_table = _build_repo_table(active_rows, ("Repository", "Description", "Last activity"))

    return "\n".join([
        "**New repositories**",
        "",
        new_table,
        "",
        "**Most active repositories**",
        "",
        active_table,
    ])


def _normalize_ignore_entries(raw: Any) -> Set[str]:
    if raw is None:
        return set()
    entries: List[str] = []
    if isinstance(raw, str):
        entries = [part.strip() for part in raw.split(",")]
    elif isinstance(raw, (list, tuple, set)):
        for item in raw:
            if isinstance(item, str):
                entries.append(item.strip())
    return {entry.lower() for entry in entries if entry}


def _is_ignored(repo: Dict[str, Any], ignored: Set[str]) -> bool:
    if not ignored:
        return False
    name = str(repo.get("name") or "").lower()
    full_name = str(repo.get("full_name") or "").lower()
    owner = str(repo.get("owner", {}).get("login") or "").lower()
    candidates = [value for value in (name, full_name) if value]
    if owner and name:
        candidates.append(f"{owner}/{name}")
    return any(candidate in ignored for candidate in candidates)


def _replace_section(content: str, start_marker: str, end_marker: str, body: str) -> str:
    if start_marker not in content or end_marker not in content:
        raise ValueError(f"Markers not found in {README_PATH.name}")
    start_idx = content.index(start_marker) + len(start_marker)
    end_idx = content.index(end_marker)
    return content[:start_idx].rstrip() + "\n\n" + body.strip() + "\n\n" + content[end_idx:]


def main() -> None:
    config = _load_config(CONFIG_PATH)
    repos_cfg = config.get("repos", {})
    if not isinstance(repos_cfg, dict):
        raise ValueError("The 'repos' section of auto_content.yml must be a mapping.")

    ignored = _normalize_ignore_entries(repos_cfg.get("ignore"))
    owner = str(repos_cfg.get("owner") or "svg153")
    top_new = int(repos_cfg.get("top_new", 5))
    top_active = int(repos_cfg.get("top_active", 5))
    active_days = int(repos_cfg.get("active_days", 30))

    token = (
        os.environ.get("GITHUB_TOKEN")
        or os.environ.get("GH_TOKEN")
        or ""
    )
    if not token:
        print("WARNING: GITHUB_TOKEN not set; proceeding unauthenticated.", file=sys.stderr)

    repos_created = _fetch_repos(token, owner, sort="created")
    repos_pushed = _fetch_repos(token, owner, sort="pushed")

    repos_created = [r for r in repos_created if not _is_ignored(r, ignored)]
    repos_pushed = [r for r in repos_pushed if not _is_ignored(r, ignored)]

    readme = README_PATH.read_text(encoding="utf-8")
    repo_md = _build_repo_md(
        repos_created[:top_new],
        _select_active_repos(repos_pushed, top_active, active_days),
    )
    updated = _replace_section(readme, REPO_SECTION_START, REPO_SECTION_END, repo_md)

    if updated != readme:
        README_PATH.write_text(updated, encoding="utf-8")
        print("README updated.")
    else:
        print("README already up to date.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)