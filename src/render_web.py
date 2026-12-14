"""構造化JSONからGitHub Pages公開用の静的HTML（最新号・アーカイブ・過去記事検索）と検索インデックスを生成するスクリプト."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

JST = timezone(timedelta(hours=9))
ROOT_DIR = Path(__file__).resolve().parent.parent
ROOT_STATIC_FILES = {"sw.js", "manifest.json"}
DIGESTS_DIR = ROOT_DIR / "data" / "digests"
LATEST_PATH = ROOT_DIR / "data" / "latest.json"
TEMPLATES_DIR = ROOT_DIR / "templates"
STATIC_DIR = ROOT_DIR / "static"
DOCS_DIR = ROOT_DIR / "docs"
ASSETS_DOCS_DIR = DOCS_DIR / "assets"
ARCHIVE_DOCS_DIR = DOCS_DIR / "archive"
ICONS_STATIC_DIR = STATIC_DIR / "icons"
ICONS_DOCS_DIR = DOCS_DIR / "icons"

CATEGORIES = [
    ("企業・クローズドAI", "1. 企業・クローズドAI"),
    ("ローカル・オープンAI", "2. ローカル・オープンAI"),
    ("横断・エコシステム", "3. 横断・エコシステム"),
]

DEFAULT_TAGS = ["性能", "新機能", "コスト", "基盤", "規約・安全"]


def group_by_category(items: list[dict]) -> list[dict]:
    """大分類ごとにグループ化し、該当記事があるカテゴリのみ返す."""
    grouped = []
    for key, heading in CATEGORIES:
        cat_items = [it for it in items if it.get("category") == key]
        if cat_items:
            grouped.append({"key": key, "heading": heading, "items": cat_items})
    return grouped


def load_archive_dates() -> list[str]:
    """保存済みダイジェストの日付一覧を新しい順で返す."""
    if not DIGESTS_DIR.exists():
        return []
    return sorted([p.stem for p in DIGESTS_DIR.glob("*.json")], reverse=True)


def sync_static_assets() -> None:
    """static/ 内のCSS・JSを docs/assets/ へ、SW・manifestは docs/ 直下へ、iconsは docs/icons/ へコピーする."""
    ASSETS_DOCS_DIR.mkdir(parents=True, exist_ok=True)
    if STATIC_DIR.exists():
        for src_file in STATIC_DIR.iterdir():
            if not src_file.is_file():
                continue
            if src_file.name in ROOT_STATIC_FILES:
                shutil.copy2(src_file, DOCS_DIR / src_file.name)
            else:
                shutil.copy2(src_file, ASSETS_DOCS_DIR / src_file.name)
    if ICONS_STATIC_DIR.exists():
        shutil.copytree(ICONS_STATIC_DIR, ICONS_DOCS_DIR, dirs_exist_ok=True)

def main() -> None:
    if not LATEST_PATH.exists():
        raise FileNotFoundError(f"latest.json が見つかりません: {LATEST_PATH}")

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    index_tpl = env.get_template("index.html.j2")
    search_tpl = env.get_template("search.html.j2")

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    ARCHIVE_DOCS_DIR.mkdir(parents=True, exist_ok=True)
    sync_static_assets()

    archive_dates = load_archive_dates()
    now_jst = datetime.now(JST)
    generated_at = now_jst.strftime("%Y-%m-%d %H:%M JST")
    updated_at = now_jst.strftime("%Y/%m/%d %H:%M JST")
    build_id = now_jst.strftime("%Y%m%d%H%M")

    search_articles: list[dict] = []
    discovered_tags: set[str] = set(DEFAULT_TAGS)

    # 過去分を含めて全アーカイブHTMLと検索インデックスを構築
    for date_str in archive_dates:
        digest = json.loads(
            (DIGESTS_DIR / f"{date_str}.json").read_text(encoding="utf-8")
        )
        html = index_tpl.render(
            digest=digest,
            sections=group_by_category(digest.get("items", [])),
            archive_dates=archive_dates[:60],
            current_date=date_str,
            is_archive=True,
            base_path="..",
            generated_at=generated_at,
            updated_at=updated_at,
            build_id=build_id,
        )
        (ARCHIVE_DOCS_DIR / f"{date_str}.html").write_text(html, encoding="utf-8")

        for item in digest.get("items", []):
            for tag in item.get("tags", []):
                discovered_tags.add(tag)
            search_articles.append(
                {
                    "digest_date": date_str,
                    "category": item.get("category", ""),
                    "importance": item.get("importance", "把握のみ"),
                    "pharmacy_flag": bool(item.get("pharmacy_flag", False)),
                    "title": item.get("title", ""),
                    "published_mmdd": item.get("published_mmdd", ""),
                    "tags": item.get("tags", []),
                    "summary": item.get("summary", ""),
                    "impact": item.get("impact", ""),
                    "pharmacy_perspective": item.get("pharmacy_perspective"),
                    "source_title": item.get("source_title", ""),
                    "source_url": item.get("source_url", ""),
                }
            )

    # 検索インデックスJSON出力
    search_index_payload = {
        "generated_at": generated_at,
        "archive_count": len(archive_dates),
        "total_articles": len(search_articles),
        "articles": search_articles,
    }
    (DOCS_DIR / "search-index.json").write_text(
        json.dumps(search_index_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    # 過去記事検索ページ出力
    ordered_tags = DEFAULT_TAGS + sorted(discovered_tags - set(DEFAULT_TAGS))
    search_html = search_tpl.render(
        archive_count=len(archive_dates),
        total_articles=len(search_articles),
        all_tags=ordered_tags,
        generated_at=generated_at,
        build_id=build_id,
    )
    (DOCS_DIR / "search.html").write_text(search_html, encoding="utf-8")

    # 最新号を docs/index.html として出力
    latest = json.loads(LATEST_PATH.read_text(encoding="utf-8"))
    index_html = index_tpl.render(
        digest=latest,
        sections=group_by_category(latest.get("items", [])),
        archive_dates=archive_dates[:60],
        current_date=latest.get("date_jst", ""),
        is_archive=False,
        base_path=".",
        generated_at=generated_at,
        updated_at=updated_at,
        build_id=build_id,
    )
    (DOCS_DIR / "index.html").write_text(index_html, encoding="utf-8")
    (DOCS_DIR / "version.json").write_text(
        json.dumps(
            {"build_id": build_id, "updated_at": updated_at},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")
    print(
        f"[INFO] Webページ・検索インデックス生成完了: {len(archive_dates)}日分 / {len(search_articles)}記事"
    )


if __name__ == "__main__":
    main()
