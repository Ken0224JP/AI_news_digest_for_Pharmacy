"""収集済みニュースをGemini APIで重複統合・分類・要約し、構造化JSONとして保存するスクリプト."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

JST = timezone(timedelta(hours=9))
ROOT_DIR = Path(__file__).resolve().parent.parent
RAW_PATH = ROOT_DIR / "data" / "raw_latest.json"
DIGESTS_DIR = ROOT_DIR / "data" / "digests"
LATEST_PATH = ROOT_DIR / "data" / "latest.json"


class NewsItem(BaseModel):
    category: Literal[
        "企業・クローズドAI",
        "ローカル・オープンAI",
        "横断・エコシステム",
    ]
    importance: Literal["要検証", "把握のみ"]
    pharmacy_flag: bool = Field(
        description="薬局業務・医療DX・要配慮個人情報・掲示物作成・音声認識等に明確に関連する場合のみtrue"
    )
    title: str = Field(description="日本語の簡潔なニュース見出し（日付は含めない）")
    published_mmdd: str = Field(description="JST換算の公開日 MM/DD 形式")
    tags: list[Literal["性能", "新機能", "コスト", "基盤", "規約・安全"]] = Field(
        min_length=1, max_length=2
    )
    summary: str = Field(description="何が変わったかを1〜2文で具体的に記述（数値・モデル名優先）")
    impact: str = Field(description="実務・開発視点での注目点を1文で記述")
    pharmacy_perspective: str | None = Field(
        default=None,
        description="pharmacy_flagがtrueの場合のみ、現場導入・安全管理・業務効率化の観点を1文で記述。falseならnull",
    )
    source_title: str = Field(description="一次情報または出典記事のタイトル")
    source_url: str = Field(description="入力データに含まれる実在URLをそのまま使用")


class DailyDigest(BaseModel):
    date_jst: str = Field(description="YYYY-MM-DD 形式の本日日付（JST）")
    highlights: list[str] = Field(
        min_length=1, max_length=3, description="全体を俯瞰した今日のハイライト（最大3点）"
    )
    items: list[NewsItem] = Field(
        min_length=1, max_length=12, description="重要度の高い8〜12件程度に厳選したニュース一覧"
    )
    excluded_count: int = Field(description="除外基準により省いた件数")
    merged_count: int = Field(description="同一トピックとして重複統合した件数")


SYSTEM_INSTRUCTION = """あなたはAI技術動向および医療・調剤薬局の業務DXに詳しい専門アナリストです。
与えられた入力記事一覧（JSON）のみを根拠に、10分で全体像と業務への影響を把握できる日本語ダイジェストを作成してください。

# 厳守ルール
- 入力データに含まれる事実・数値・URLのみを使用し、推測や架空のURL生成は絶対に行わない。
- 同じ出来事を報じる複数記事は1件に統合し、最も一次情報に近いURLと正確な公開日（JSTのMM/DD）を採用する。
- 噂・リーク・ティザーのみ、技術詳細を伴わない資金調達・人事・株価のみ、一般論や宣伝のみの記事は除外する。
- 各カテゴリ内では「要検証」を「把握のみ」より前に配置し、全体で重要度の高い8〜12件に絞り込む。
- pharmacy_flag=true（薬局視点の追加）は、要配慮個人情報・機密保持・ローカル実行・掲示物や文書作成・音声認識・医療/薬局ガイドライン等に明確に関連する記事のみ付与し、無関係な記事へ無理に結びつけない。
- 専門用語（API、VRAM、量子化、MCP、PQC等）は正確にそのまま使用する。
"""


def build_mock_digest(today_jst: str) -> dict:
    """APIキー未設定時や動作確認用のサンプルダイジェストを返す."""
    return {
        "date_jst": today_jst,
        "highlights": [
            "サンプル実行モード: Gemini APIキー設定前のUI確認用ダミーデータです。",
            "GitHub SecretsにGEMINI_API_KEYを登録すると、収集した最新記事から自動生成されます。",
        ],
        "items": [
            {
                "category": "企業・クローズドAI",
                "importance": "要検証",
                "pharmacy_flag": True,
                "title": "【サンプル】マルチモーダル画像・文書編集モデルの業務活用テスト",
                "published_mmdd": today_jst[5:].replace("-", "/"),
                "tags": ["新機能", "コスト"],
                "summary": "これはフェーズ1のWeb表示を確認するためのサンプル記事です。本番実行時はsources.yamlで収集した実ニュースがここに表示されます。",
                "impact": "カテゴリ別表示やフィルタUI、アーカイブ遷移の動作を事前に検証できます。",
                "pharmacy_perspective": "薬局活用フラグが付いた記事には、このように専用の薬局視点ブロックが表示されます。",
                "source_title": "GitHub Actions 動作確認サンプル",
                "source_url": "https://github.com/",
            }
        ],
        "excluded_count": 0,
        "merged_count": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="APIを呼ばずにサンプルJSONを生成")
    args = parser.parse_args()

    today_jst = datetime.now(JST).strftime("%Y-%m-%d")
    DIGESTS_DIR.mkdir(parents=True, exist_ok=True)

    if args.mock:
        digest_dict = build_mock_digest(today_jst)
    else:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "環境変数 GEMINI_API_KEY が設定されていません。GitHub Secretsに登録するか --mock で動作確認してください。"
            )
        if not RAW_PATH.exists():
            raise FileNotFoundError(f"先に src/fetch.py を実行してください: {RAW_PATH}")

        raw_data = json.loads(RAW_PATH.read_text(encoding="utf-8"))
        items = raw_data.get("items", [])
        if not items:
            raise RuntimeError("収集記事が0件のため要約を中断しました。")

        # トークン節約のため最新120件を上限に投入
        trimmed_items = items[:120]
        model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        user_prompt = (
            f"本日（基準日・JST）: {today_jst}\n"
            f"入力記事数: {len(trimmed_items)}件\n"
            "以下の収集記事リストからダイジェストJSONを生成してください。\n\n"
            + json.dumps(trimmed_items, ensure_ascii=False)
        )

        response = client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=DailyDigest,
                temperature=0.2,
            ),
        )
        digest_obj = DailyDigest.model_validate_json(response.text)
        digest_dict = digest_obj.model_dump()
        digest_dict["date_jst"] = today_jst

    # 各カテゴリ内で「要検証」を先頭に並べる
    importance_rank = {"要検証": 0, "把握のみ": 1}
    digest_dict["items"].sort(key=lambda x: importance_rank.get(x["importance"], 9))

    out_dated = DIGESTS_DIR / f"{today_jst}.json"
    formatted = json.dumps(digest_dict, ensure_ascii=False, indent=2)
    out_dated.write_text(formatted, encoding="utf-8")
    LATEST_PATH.write_text(formatted, encoding="utf-8")
    print(f"[INFO] 要約完了: {len(digest_dict['items'])}件 -> {out_dated}")


if __name__ == "__main__":
    main()
