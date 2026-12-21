"""一次情報（RSS/Atom、GitHub Releases、NVD CVE）から直近ニュースを収集するスクリプト."""

from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import feedparser
import requests
import yaml
from dateutil import parser as date_parser

JST = timezone(timedelta(hours=9))
ROOT_DIR = Path(__file__).resolve().parent.parent
SOURCES_PATH = ROOT_DIR / "sources.yaml"
OUTPUT_PATH = ROOT_DIR / "data" / "raw_latest.json"
HEADERS = {
    "User-Agent": "ai-news-digest-bot/1.0 (+https://github.com/)",
}
TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "ref",
    "ref_src",
    "ref_url",
}


def normalize_url(url: str) -> str:
    """トラッキングパラメータとフラグメントを除いた正規化URLを返す."""
    parsed = urlparse(url.strip())
    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_QUERY_KEYS
    ]
    clean_path = parsed.path.rstrip("/") or "/"
    clean = parsed._replace(
        scheme=parsed.scheme.lower(),
        netloc=parsed.netloc.lower(),
        path=clean_path,
        query=urlencode(filtered_query, doseq=True),
        fragment="",
    )
    return urlunparse(clean)


def strip_html(text: str, max_len: int = 400) -> str:
    """簡易的にHTMLタグを除去し、HTMLエンティティを復号して長さを丸める."""
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def keyword_matches(haystack_lower: str, keyword: str) -> bool:
    """ASCIIキーワードは英数字境界で判定し、日本語等を含む語は部分一致で判定する."""
    kw = keyword.strip().lower()
    if not kw:
        return False
    if kw.isascii():
        pattern = rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])"
        return re.search(pattern, haystack_lower) is not None
    return kw in haystack_lower


def extract_primary_url(raw_html: str, fallback_url: str) -> str:
    """HTML本文からフィード元ドメイン以外の最初のURLを抽出する."""
    if not raw_html:
        return fallback_url
    fallback_host = urlparse(fallback_url).netloc.lower().removeprefix("www.")
    for match in re.finditer(
        r'href=["\'](https?://[^"\']+)["\']', raw_html, flags=re.IGNORECASE
    ):
        candidate = html.unescape(match.group(1)).strip()
        host = urlparse(candidate).netloc.lower().removeprefix("www.")
        if not host or host == fallback_host or host.endswith(f".{fallback_host}"):
            continue
        return candidate
    return fallback_url


def parse_dt_jst(raw_value: Any) -> datetime | None:
    """文字列またはstruct_timeをJSTのdatetimeへ変換する."""
    if not raw_value:
        return None
    try:
        if isinstance(raw_value, str):
            dt = date_parser.parse(raw_value)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(JST)
        if hasattr(raw_value, "tm_year"):
            dt = datetime(
                raw_value.tm_year,
                raw_value.tm_mon,
                raw_value.tm_mday,
                raw_value.tm_hour,
                raw_value.tm_min,
                raw_value.tm_sec,
                tzinfo=timezone.utc,
            )
            return dt.astimezone(JST)
    except Exception:
        return None
    return None


def fetch_rss_feed(
    feed_cfg: dict[str, Any],
    cutoff: datetime,
    max_items: int,
) -> list[dict[str, Any]]:
    """RSS/Atomフィードを取得して対象期間内の記事を抽出する."""
    url = feed_cfg["url"]
    name = feed_cfg["name"]
    category_hint = feed_cfg.get("category_hint", "")
    keywords = [k for k in feed_cfg.get("keywords", []) if k]
    source_max_items = int(feed_cfg.get("max_items", max_items))
    extract_primary = bool(feed_cfg.get("extract_primary_link", False))

    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
    except Exception as exc:
        print(f"[WARN] RSS取得失敗 ({name}): {exc}")
        return []

    # keywords絞り込みがある場合は取りこぼし防止のため全エントリを走査
    entries = (
        parsed.entries
        if keywords
        else parsed.entries[: source_max_items * 2]
    )

    items: list[dict[str, Any]] = []
    for entry in entries:
        pub_dt = (
            parse_dt_jst(getattr(entry, "published", None))
            or parse_dt_jst(getattr(entry, "updated", None))
            or parse_dt_jst(getattr(entry, "published_parsed", None))
            or parse_dt_jst(getattr(entry, "updated_parsed", None))
        )
        if pub_dt is None or pub_dt < cutoff:
            continue

        title = html.unescape((getattr(entry, "title", "") or "").strip())
        raw_link = (getattr(entry, "link", "") or "").strip()
        raw_summary = (
            getattr(entry, "summary", "") or getattr(entry, "description", "")
        )
        summary = strip_html(raw_summary)
        link = (
            extract_primary_url(raw_summary, raw_link)
            if extract_primary
            else raw_link
        )
        if not title or not link:
            continue

        if keywords:
            haystack = f"{title} {summary}".lower()
            if not any(keyword_matches(haystack, kw) for kw in keywords):
                continue

        items.append(
            {
                "source": name,
                "category_hint": category_hint,
                "title": title,
                "url": normalize_url(link),
                "published_jst": pub_dt.isoformat(),
                "summary": summary,
            }
        )
        if len(items) >= source_max_items:
            break
    return items


def fetch_github_releases(
    repo_cfg: dict[str, Any],
    cutoff: datetime,
    max_items: int = 5,
) -> list[dict[str, Any]]:
    """GitHub Releases APIから直近リリースを取得する."""
    repo = repo_cfg["repo"]
    name = repo_cfg["name"]
    category_hint = repo_cfg.get("category_hint", "ローカル・オープンAI")

    headers = {**HEADERS, "Accept": "application/vnd.github+json"}
    gh_token = os.getenv("GITHUB_TOKEN")
    if gh_token:
        headers["Authorization"] = f"Bearer {gh_token}"

    api_url = f"https://api.github.com/repos/{repo}/releases?per_page={max_items}"
    try:
        resp = requests.get(api_url, headers=headers, timeout=20)
        resp.raise_for_status()
        releases = resp.json()
    except Exception as exc:
        print(f"[WARN] GitHub Releases取得失敗 ({repo}): {exc}")
        return []

    items: list[dict[str, Any]] = []
    for rel in releases:
        if rel.get("draft"):
            continue
        pub_dt = parse_dt_jst(rel.get("published_at") or rel.get("created_at"))
        if pub_dt is None or pub_dt < cutoff:
            continue
        tag = rel.get("tag_name", "")
        rel_name = rel.get("name") or tag
        items.append(
            {
                "source": name,
                "category_hint": category_hint,
                "title": f"{repo} {rel_name}",
                "url": normalize_url(rel.get("html_url", "")),
                "published_jst": pub_dt.isoformat(),
                "summary": strip_html(rel.get("body", ""), max_len=500),
            }
        )
    return items


def fetch_nvd_cves(nvd_cfg: dict[str, Any], cutoff: datetime) -> list[dict[str, Any]]:
    """NVD API 2.0から直近のAI/MCP関連CVEを取得する."""
    if not nvd_cfg.get("enabled", False):
        return []

    now_utc = datetime.now(timezone.utc)
    start_utc = cutoff.astimezone(timezone.utc)
    params = {
        "pubStartDate": start_utc.strftime("%Y-%m-%dT%H:%M:%S.000"),
        "pubEndDate": now_utc.strftime("%Y-%m-%dT%H:%M:%S.000"),
        "resultsPerPage": 100,
    }
    try:
        resp = requests.get(
            "https://services.nvd.nist.gov/rest/json/cves/2.0",
            params=params,
            headers=HEADERS,
            timeout=25,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        print(f"[WARN] NVD API取得失敗: {exc}")
        return []

    keywords = [k for k in nvd_cfg.get("keywords", []) if k]
    items: list[dict[str, Any]] = []
    for wrapper in data.get("vulnerabilities", []):
        cve = wrapper.get("cve", {})
        cve_id = cve.get("id", "")
        descs = cve.get("descriptions", [])
        en_desc = next((d.get("value", "") for d in descs if d.get("lang") == "en"), "")
        en_desc_lower = en_desc.lower()
        if keywords and not any(keyword_matches(en_desc_lower, kw) for kw in keywords):
            continue
        pub_dt = parse_dt_jst(cve.get("published"))
        if not pub_dt:
            continue
        items.append(
            {
                "source": "NIST NVD",
                "category_hint": "横断・エコシステム",
                "title": f"NVD {cve_id}",
                "url": f"https://nvd.nist.gov/vuln/detail/{cve_id}",
                "published_jst": pub_dt.isoformat(),
                "summary": strip_html(en_desc, max_len=500),
            }
        )
    return items


def main() -> None:
    cfg = yaml.safe_load(SOURCES_PATH.read_text(encoding="utf-8"))
    lookback_hours = int(os.getenv("LOOKBACK_HOURS", cfg.get("lookback_hours", 72)))
    max_per_source = int(cfg.get("max_items_per_source", 15))
    now_jst = datetime.now(JST)
    cutoff = now_jst - timedelta(hours=lookback_hours)

    collected: list[dict[str, Any]] = []

    for feed_cfg in cfg.get("rss_feeds", []):
        collected.extend(fetch_rss_feed(feed_cfg, cutoff, max_per_source))

    for repo_cfg in cfg.get("github_releases", []):
        collected.extend(fetch_github_releases(repo_cfg, cutoff))

    collected.extend(fetch_nvd_cves(cfg.get("nvd_cve", {}), cutoff))

    # URLで重複排除し、公開日時の新しい順にソート
    seen_urls: set[str] = set()
    unique_items: list[dict[str, Any]] = []
    for item in sorted(collected, key=lambda x: x["published_jst"], reverse=True):
        if item["url"] in seen_urls:
            continue
        seen_urls.add(item["url"])
        unique_items.append(item)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "fetched_at_jst": now_jst.isoformat(),
        "lookback_hours": lookback_hours,
        "count": len(unique_items),
        "items": unique_items,
    }
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[INFO] 収集完了: {len(unique_items)}件 -> {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
