"""収集済みニュースをGemini APIで重複統合・分類・要約し、構造化JSONとして保存するスクリプト."""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from pydantic import BaseModel, Field

JST = timezone(timedelta(hours=9))
ROOT_DIR = Path(__file__).resolve().parent.parent
RAW_PATH = ROOT_DIR / "data" / "raw_latest.json"
DIGESTS_DIR = ROOT_DIR / "data" / "digests"
LATEST_PATH = ROOT_DIR / "data" / "latest.json"
RETRYABLE_STATUS_CODES = {429, 500, 503, 504}
CATEGORY_BUCKETS = [
    "企業・クローズドAI",
    "ローカル・オープンAI",
    "医療・薬局DX",
    "横断・エコシステム",
]
DEDUP_URL_DAYS = 7
DEDUP_TITLE_DAYS = 5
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
        description="該当するタグを1〜2個選択"
    )
    summary: str = Field(
        description="何が変わったかを1〜2文で具体的に記述（数値・モデル名優先）"
    )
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
        description="全体を俯瞰した今日のハイライト（3〜5点）",
    )
    items: list[NewsItem] = Field(
        description="重要度・実務価値の高い15〜22件程度（最大25件）に厳選したニュース一覧",
    )
    excluded_count: int = Field(description="除外基準により省いた件数")
    merged_count: int = Field(description="同一トピックとして重複統合した件数")


SYSTEM_INSTRUCTION = """あなたはAI技術動向および医療・調剤薬局の業務DXに詳しい専門アナリストです。
与えられた入力記事一覧（JSON）のみを根拠に、10分で全体像と業務への影響を把握できる日本語ダイジェストを作成してください。

# カテゴリ分類の基準
- 企業・クローズドAI: OpenAI（GPT/ChatGPT等）、Anthropic（Claude等）、Google/DeepMind（Gemini等）、Microsoft/Copilot、AWS/Bedrock、xAI等の商用クローズドAIモデル・API・クラウドサービス・料金・規約・機能アップデート
- ローカル・オープンAI: オープンウェイトモデル（Llama、Qwen、Gemma、DeepSeek、Mistral等）、ローカル推論・実行基盤（llama.cpp、vLLM、Ollama、MLX等）、量子化、Hugging Face等のオープンソースエコシステム
- 横断・エコシステム: 複数モデルや業界全体に関わる動向、セキュリティ・脆弱性（JPCERT/CC、NVD等）、法規制・ガイドライン、医療・調剤薬局DX、エージェント規格（MCP等）や開発基盤全般

# 厳守ルール
- 入力データに含まれる事実・数値・URLのみを使用し、推測や架空のURL生成は絶対に行わない。
- 同じ出来事を報じる複数記事は1件に統合し、最も一次情報に近いURLと正確な公開日（JSTのMM/DD）を採用する。
- 噂・リーク・ティザーのみ、技術詳細を伴わない資金調達・人事・株価のみ、一般論や宣伝のみの記事は除外する。
- 入力記事に該当トピックがある限り、3つの大カテゴリ（「企業・クローズドAI」「ローカル・オープンAI」「横断・エコシステム」）それぞれからバランスよく選出し、特定カテゴリが空にならないようにする。
- 全体で15〜22件程度（最大25件）を目安に選出する。ただし、件数を稼ぐために除外基準に該当する記事や内容の薄い記事を無理に採用してはならない。
- 各カテゴリ内では「要検証」を「把握のみ」より前に配置する。「要検証」は全体で5〜8件程度の特に重要なトピックに絞り、トレンド把握や周辺動向は「把握のみ」として幅広く収録する。
- pharmacy_flag=true（薬局視点の追加）は、要配慮個人情報・機密保持・ローカル実行・掲示物や文書作成・音声認識・医療/薬局ガイドライン等に明確に関連する記事のみ付与し、無関係な記事へ無理に結びつけない。
- 専門用語（API、VRAM、量子化、MCP、PQC等）は正確にそのまま使用する。
- プロンプトに「直近の掲載済み記事タイトル一覧」が渡された場合、別メディアによる同一ニュースの再掲・焼き直しは原則除外し、`excluded_count` に含める。ただし、パッチ公開・正式リリース・新たな被害拡大・大幅な仕様変更など明確な続報・新情報がある場合のみ採用する。
"""


def normalize_url(url: str) -> str:
    """トラッキングパラメータとフラグメントを除いた正規化URLを返す."""
    parsed = urlparse((url or "").strip())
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


def load_recent_published(
    today_jst: str,
    url_days: int = DEDUP_URL_DAYS,
    title_days: int = DEDUP_TITLE_DAYS,
) -> tuple[set[str], list[str]]:
    """当日既存分を含む過去ダイジェストから、掲載済み正規化URL集合と直近タイトル一覧を返す."""
    if not DIGESTS_DIR.exists():
        return set(), []

    today_dt = datetime.strptime(today_jst, "%Y-%m-%d").date()
    url_cutoff = today_dt - timedelta(days=url_days)
    title_cutoff = today_dt - timedelta(days=title_days)

    published_urls: set[str] = set()
    recent_titles: list[str] = []

    for path in sorted(DIGESTS_DIR.glob("*.json"), reverse=True):
        try:
            file_date = datetime.strptime(path.stem, "%Y-%m-%d").date()
        except ValueError:
            continue
        # 未来日付のみスキップ（当日既存分は同日複数回実行時の重複除外対象に含める）
        if file_date > today_dt:
            continue
        if file_date < url_cutoff and file_date < title_cutoff:
            break

        try:
            digest = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"[WARN] 過去ダイジェスト読込失敗 ({path.name}): {exc}")
            continue

        for item in digest.get("items", []):
            if file_date >= url_cutoff:
                src_url = item.get("source_url")
                if src_url:
                    published_urls.add(normalize_url(src_url))
            if file_date >= title_cutoff:
                title = (item.get("title") or "").strip()
                if title:
                    recent_titles.append(f"[{path.stem}] {title}")

    return published_urls, recent_titles


def merge_daily_digest(existing: dict, incoming: dict) -> dict:
    """同日の既存アーカイブに今回の新着ダイジェストをマージして返す."""
    seen_urls: set[str] = set()
    merged_items: list[dict] = []

    # 新着を先に、既存を後に並べてURL重複を排除
    for item in incoming.get("items", []) + existing.get("items", []):
        norm = normalize_url(item.get("source_url", ""))
        if norm and norm in seen_urls:
            continue
        if norm:
            seen_urls.add(norm)
        merged_items.append(item)

    importance_rank = {"要検証": 0, "把握のみ": 1}
    merged_items.sort(key=lambda x: importance_rank.get(x.get("importance", ""), 9))

    # ハイライトは新着を先頭に重複排除して統合
    merged_highlights: list[str] = []
    for hl in incoming.get("highlights", []) + existing.get("highlights", []):
        if hl and hl not in merged_highlights:
            merged_highlights.append(hl)

    return {
        "date_jst": incoming.get("date_jst") or existing.get("date_jst", ""),
        "highlights": merged_highlights,
        "items": merged_items,
        "excluded_count": int(existing.get("excluded_count", 0))
        + int(incoming.get("excluded_count", 0)),
        "merged_count": int(existing.get("merged_count", 0))
        + int(incoming.get("merged_count", 0)),
    }


def select_balanced_items(items: list[dict], max_total: int) -> list[dict]:
    """カテゴリとソースの偏りを防ぎつつ、新しい記事を優先して最大max_total件を抽出する."""
    if len(items) <= max_total:
        return items

    by_category: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        hint = item.get("category_hint") or "横断・エコシステム"
        by_category[hint].append(item)

    # 各カテゴリ内で同一ソースに偏らないようラウンドロビンで並べる
    cat_queues: dict[str, deque[dict]] = {}
    for cat, cat_items in by_category.items():
        by_source: dict[str, deque[dict]] = defaultdict(deque)
        for item in cat_items:
            by_source[item.get("source") or "unknown"].append(item)

        source_names = list(by_source.keys())
        interleaved: deque[dict] = deque()
        while True:
            progressed = False
            for src in source_names:
                if by_source[src]:
                    interleaved.append(by_source[src].popleft())
                    progressed = True
            if not progressed:
                break
        cat_queues[cat] = interleaved

    # カテゴリ間でラウンドロビン抽出
    bucket_order = [b for b in CATEGORY_BUCKETS if b in cat_queues] + [
        k for k in cat_queues if k not in CATEGORY_BUCKETS
    ]
    selected: list[dict] = []
    while len(selected) < max_total:
        progressed = False
        for cat in bucket_order:
            if cat_queues[cat] and len(selected) < max_total:
                selected.append(cat_queues[cat].popleft())
                progressed = True
        if not progressed:
            break

    return selected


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


def build_candidate_models(primary_model: str) -> list[str]:
    """優先モデル＋フォールバック候補の重複なしリストを返す."""
    raw_fallbacks = os.getenv(
        "GEMINI_FALLBACK_MODELS",
        "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.8-flash",
    )
    candidates = [primary_model.strip()] + [
        m.strip() for m in raw_fallbacks.split(",") if m.strip()
    ]
    seen: set[str] = set()
    unique: list[str] = []
    for m in candidates:
        if m and m not in seen:
            seen.add(m)
            unique.append(m)
    return unique


def generate_digest_with_fallback(
    api_key: str,
    primary_model: str,
    user_prompt: str,
    max_retries_per_model: int = 3,
) -> DailyDigest:
    """一時エラー（503/429等）時にリトライおよび別モデルへ自動フォールバックする."""
    from google import genai
    from google.genai import errors, types

    client = genai.Client(api_key=api_key)
    candidate_models = build_candidate_models(primary_model)
    last_err: Exception | None = None

    for target_model in candidate_models:
        for attempt in range(1, max_retries_per_model + 1):
            try:
                print(
                    f"[INFO] 要約実行中: {target_model} (試行 {attempt}/{max_retries_per_model})"
                )
                response = client.models.generate_content(
                    model=target_model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_INSTRUCTION,
                        response_mime_type="application/json",
                        response_schema=DailyDigest,
                        temperature=0.2,
                    ),
                )
                raw_text = (response.text or "").strip()
                if not raw_text:
                    candidates = getattr(response, "candidates", None) or []
                    finish_reason = (
                        getattr(candidates[0], "finish_reason", None)
                        if candidates
                        else None
                    )
                    usage = getattr(response, "usage_metadata", None)
                    thoughts = getattr(usage, "thoughts_token_count", None)
                    out_tokens = getattr(usage, "candidates_token_count", None)
                    raise ValueError(
                        f"空レスポンス (finish_reason={finish_reason}, "
                        f"thoughts_tokens={thoughts}, output_tokens={out_tokens})"
                    )
                digest_obj = DailyDigest.model_validate_json(raw_text)
                if not digest_obj.items:
                    raise ValueError("生成されたニュース一覧が空です。")
                print(f"[INFO] 要約成功: {target_model}")
                return digest_obj
            except (errors.ServerError, errors.ClientError) as exc:
                last_err = exc
                status_code = getattr(exc, "code", None)
                if status_code in RETRYABLE_STATUS_CODES:
                    wait_sec = 10 * attempt
                    print(
                        f"[WARN] {target_model} 一時エラー({status_code})。{wait_sec}秒待機して再試行します..."
                    )
                    time.sleep(wait_sec)
                    continue
                # 404（モデル未対応）などは次の候補モデルへ切り替え
                print(f"[WARN] {target_model} 呼び出しエラー({status_code}): {exc}")
                break
            except Exception as exc:
                last_err = exc
                print(f"[WARN] {target_model} 予期しないエラー: {exc}")
                break

    raise RuntimeError(
        f"全候補モデル({', '.join(candidate_models)})で要約に失敗しました: {last_err}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mock", action="store_true", help="APIを呼ばずにサンプルJSONを生成"
    )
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
            raise FileNotFoundError(
                f"先に src/fetch.py を実行してください: {RAW_PATH}"
            )

        raw_data = json.loads(RAW_PATH.read_text(encoding="utf-8"))
        items = raw_data.get("items", [])
        if not items:
            raise RuntimeError("収集記事が0件のため要約を中断しました。")

        # 第1段階：過去7日分（当日既存分含む）の掲載済みURLと一致する記事を機械的に除外
        published_urls, recent_titles = load_recent_published(today_jst)
        deduped_items: list[dict] = []
        pre_excluded_count = 0
        for item in items:
            if normalize_url(item.get("url", "")) in published_urls:
                pre_excluded_count += 1
                continue
            deduped_items.append(item)

        print(
            f"[INFO] 過去掲載URLによる機械的除外: {pre_excluded_count}件 "
            f"(残り {len(deduped_items)}件 / 参照過去URL: {len(published_urls)}件)"
        )
        if not deduped_items:
            raise RuntimeError("過去掲載記事の除外後に残った記事が0件のため要約を中断しました。")

        # 入力負荷を抑えつつカテゴリ・ソース間の偏りを防いで最大100件を抽出
        max_input_items = int(os.getenv("MAX_INPUT_ITEMS", "100"))
        trimmed_items = select_balanced_items(deduped_items, max_input_items)
        counts = Counter(item.get("category_hint", "未分類") for item in trimmed_items)
        breakdown = ", ".join(f"{k}: {v}件" for k, v in counts.items())
        print(f"[INFO] 入力記事の内訳 ({len(trimmed_items)}件): {breakdown}")

        primary_model = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")

        # 第2段階：直近5日分の掲載済みタイトル一覧をプロンプトへ渡す
        recent_titles_block = ""
        if recent_titles:
            titles_text = "\n".join(f"- {t}" for t in recent_titles)
            recent_titles_block = (
                f"\n# 直近{DEDUP_TITLE_DAYS}日間の掲載済み記事タイトル一覧（重複・再掲除外の参考）\n"
                f"{titles_text}\n"
            )

        user_prompt = (
            f"本日（基準日・JST）: {today_jst}\n"
            f"入力記事数: {len(trimmed_items)}件\n"
            f"{recent_titles_block}\n"
            "以下の収集記事リストからダイジェストJSONを生成してください。\n\n"
            + json.dumps(trimmed_items, ensure_ascii=False)
        )

        digest_obj = generate_digest_with_fallback(
            api_key=api_key,
            primary_model=primary_model,
            user_prompt=user_prompt,
        )
        digest_dict = digest_obj.model_dump()
        digest_dict["date_jst"] = today_jst
        # 機械的除外件数を excluded_count に加算
        digest_dict["excluded_count"] = (
            int(digest_dict.get("excluded_count", 0)) + pre_excluded_count
        )

    # 各カテゴリ内で「要検証」を先頭に並べ、上限件数に収める
    importance_rank = {"要検証": 0, "把握のみ": 1}
    digest_dict["items"].sort(key=lambda x: importance_rank.get(x["importance"], 9))
    digest_dict["items"] = digest_dict["items"][:25]
    digest_dict["highlights"] = digest_dict.get("highlights", [])[:5]
    for item in digest_dict["items"]:
        if item.get("tags"):
            item["tags"] = item["tags"][:2]

    out_dated = DIGESTS_DIR / f"{today_jst}.json"
    if not args.mock and out_dated.exists():
        try:
            existing_digest = json.loads(out_dated.read_text(encoding="utf-8"))
            archive_dict = merge_daily_digest(existing_digest, digest_dict)
        except Exception as exc:
            print(f"[WARN] 既存当日ファイルのマージに失敗したため上書きします: {exc}")
            archive_dict = digest_dict
    else:
        archive_dict = digest_dict

    out_dated.write_text(
        json.dumps(archive_dict, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    LATEST_PATH.write_text(
        json.dumps(digest_dict, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"[INFO] 要約完了: 最新号 {len(digest_dict['items'])}件 / "
        f"当日アーカイブ合計 {len(archive_dict['items'])}件 -> {out_dated}"
    )


if __name__ == "__main__":
    main()
