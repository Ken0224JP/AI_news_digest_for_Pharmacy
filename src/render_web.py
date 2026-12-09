"""構造化JSONからGitHub Pages公開用の静的HTML（最新号・アーカイブ）を生成するスクリプト."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

JST = timezone(timedelta(hours=9))
ROOT_DIR = Path(__file__).resolve().parent.parent
DIGESTS_DIR = ROOT_DIR / "data" / "digests"
LATEST_PATH = ROOT_DIR / "data" / "latest.json"
TEMPLATES_DIR = ROOT_DIR / "templates"
DOCS_DIR = ROOT_DIR / "docs"
ARCHIVE_DOCS_DIR = DOCS_DIR / "archive"

CATEGORIES = [
    ("企業・クローズドAI", "1. 企業・クローズドAI"),
    ("ローカル・オープンAI", "2. ローカル・オープンAI"),
    ("横断・エコシステム", "3. 横断・エコシステム"),
]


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


def main() -> None:
    if not LATEST_PATH.exists():
        raise FileNotFoundError(f"latest.json が見つかりません: {LATEST_PATH}")

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("index.html.j2")

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    ARCHIVE_DOCS_DIR.mkdir(parents=True, exist_ok=True)

    archive_dates = load_archive_dates()
    generated_at = datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")

    # 過去分を含めて全アーカイブHTMLを生成
    for date_str in archive_dates:
        digest = json.loads((DIGESTS_DIR / f"{date_str}.json").read_text(encoding="utf-8"))
        html = template.render(
            digest=digest,
            sections=group_by_category(digest.get("items", [])),
            archive_dates=archive_dates[:30],
            current_date=date_str,
            is_archive=True,
            base_path="..",
            generated_at=generated_at,
        )
        (ARCHIVE_DOCS_DIR / f"{date_str}.html").write_text(html, encoding="utf-8")

    # 最新号を docs/index.html として出力
    latest = json.loads(LATEST_PATH.read_text(encoding="utf-8"))
    index_html = template.render(
        digest=latest,
        sections=group_by_category(latest.get("items", [])),
        archive_dates=archive_dates[:30],
        current_date=latest.get("date_jst", ""),
        is_archive=False,
        base_path=".",
        generated_at=generated_at,
    )
    (DOCS_DIR / "index.html").write_text(index_html, encoding="utf-8")
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")
    print(f"[INFO] Webページ生成完了: {DOCS_DIR / 'index.html'} (アーカイブ {len(archive_dates)}件)")


if __name__ == "__main__":
    main()
