# AI Technology & Pharmacy DX Daily Digest

最新のAI技術動向と医療・調剤薬局DXニュースを毎日自動収集し、Gemini API で要約・分類して Web（PWA）公開および WebPush 通知までを自動で行うサーバーレス配信システムです。

---

## 主な機能

### 1. 一次情報の自動収集・構造化要約
- **多様な情報源の巡回**: `sources.yaml` に定義した RSS/Atom フィード、GitHub Releases、NIST NVD（AI/MCP関連CVE）から直近ニュースを自動取得します。
- **3大カテゴリ分類と重要度判定**: 収集記事を「企業・クローズドAI」「ローカル・オープンAI」「横断・エコシステム」の3カテゴリに分類し、「要検証」「把握のみ」の2段階で優先度付けします。
- **薬局視点（Pharmacy DX）の自動抽出**: 要配慮個人情報、音声認識、医療・薬局ガイドラインなど調剤薬局の実務に関連する記事には、専用の「薬局視点」コメントを自動付与します。
- **モデル自動フォールバック**: Gemini API の一時エラー（429/503等）発生時はリトライおよび代替モデルへの自動切替を行います。

### 2. 複数日連続の重複記事除外（ハイブリッド構成）
外部DBを使わず、蓄積された `data/digests/*.json` を活用した2段構えで重複掲載を抑制します。
- **第1段階（機械的除外）**: 過去7日分の掲載済みURLをトラッキングパラメータ（`utm_*`、`fbclid`、`gclid` 等）除去・正規化したうえで照合し、既出記事を要約前に除外します。
- **第2段階（意味的除外）**: 直近5日分の掲載済み記事タイトル一覧をプロンプトへ渡し、別メディアによる同一ニュースの再掲は原則除外しつつ、パッチ公開や正式リリースなど明確な続報がある場合のみ採用します。

### 3. 静的Web UI・過去記事検索
- **最新号＆日別アーカイブ**: 毎日のダイジェストを静的HTMLとして生成・蓄積します。
- **高速なクライアントサイド検索**: `search-index.json` を用いて、スペース区切りAND検索・カテゴリ／重要度／タグ絞り込み・「薬局視点ありのみ」フィルタ・並び替えに対応しています。
- **ライト／ダークテーマ切替**: ヘッダーの設定メニューからテーマを切り替えられます。

### 4. PWA・WebPush 通知
- **PWA 対応**: ホーム画面への追加（iOS / Android / デスクトップ）および専用アイコン・スプラッシュ表示に対応しています。
- **WebPush 自動配信**: 毎日のビルド・Cloudflare Pages デプロイ完了後、掲載件数と選定母数をまとめた更新通知を購読端末へ自動送信します。設定メニューから通知のオン／オフを切り替えられます。

---

## システム構成（アーキテクチャ）

- **収集・要約・ビルド**: GitHub Actions（Python） + Gemini API
- **静的ホスティング**: Cloudflare Pages（`docs/` ディレクトリを配信）
- **WebPush バックエンド**: Cloudflare Pages Functions（`functions/api/*`） + Workers KV（購読情報ストア）

```text
ai_news_digest_for_pharmacy/
├── .github/workflows/daily_digest.yml  # 収集・要約・ビルド・通知の定期実行ワークフロー
├── sources.yaml                        # 巡回するRSS・GitHub Releases・NVD設定
├── src/
│   ├── fetch.py                        # 一次情報の収集・URL正規化
│   ├── summarize.py                    # ハイブリッド重複除外・Gemini API要約
│   └── render_web.py                   # 静的HTML・検索インデックス・静的アセット生成
├── templates/
│   ├── index.html.j2                   # 最新号・アーカイブ用テンプレート
│   └── search.html.j2                  # 過去記事検索ページ用テンプレート
├── static/                             # CSS / JS / manifest.json / sw.js / icons/
├── functions/api/                      # Cloudflare Pages Functions（WebPush API）
│   ├── vapid-public-key.js             # VAPID公開鍵の返却
│   ├── subscribe.js                    # 購読情報のKV登録・削除
│   └── notify.js                       # 購読端末への一斉Push送信
├── data/                               # 収集生データ・日別ダイジェストJSON（自動蓄積）
└── docs/                               # Cloudflare Pages公開用ディレクトリ（自動生成）

```

---

## 環境変数・シークレット一覧

### GitHub Secrets（リポジトリ設定）

| 変数名 | 必須 | 用途 |
| --- | --- | --- |
| `GEMINI_API_KEY` | 必須 | Gemini API の認証キー（Google AI Studio で発行） |
| `CF_NOTIFY_URL` | 必須 | Cloudflare Pages Functions の通知エンドポイントURL（例: `https://<domain>/api/notify`） |
| `CF_NOTIFY_TOKEN` | 必須 | `/api/notify` 呼び出し時の Bearer 認証トークン（Cloudflare 側の `NOTIFY_API_TOKEN` と一致させる） |
| `GITHUB_TOKEN` | 自動 | GitHub Actions で自動付与（GitHub Releases API のレート制限緩和・自動コミット用） |

### GitHub Actions / ローカル実行用 環境変数（任意調整）

| 変数名 | デフォルト値 | 用途 |
| --- | --- | --- |
| `LOOKBACK_HOURS` | `72`（ワークフロー上は `48`） | ニュース収集の対象期間（時間） |
| `GEMINI_MODEL` | `gemini-4-hydrogen` | 要約に使用する優先モデル名 |
| `GEMINI_FALLBACK_MODELS` | `gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.8-flash` | 一時エラー時のフォールバック候補モデル（カンマ区切り） |
| `MAX_INPUT_ITEMS` | `60`（ワークフロー上は `120`） | Gemini API へ渡す最大記事数 |

### Cloudflare Pages（Environment Variables / Bindings）

| 設定項目 | 種別 | 用途 |
| --- | --- | --- |
| `VAPID_PUBLIC_KEY` | 環境変数 | WebPush 用の VAPID 公開鍵 |
| `VAPID_PRIVATE_KEY` | シークレット | WebPush 用の VAPID 秘密鍵 |
| `VAPID_SUBJECT` | 環境変数 | VAPID 識別子（例: `mailto:admin@example.com`） |
| `NOTIFY_API_TOKEN` | シークレット | `/api/notify` エンドポイント保護用の認証トークン |
| Workers KV バインディング | KV Namespace | 端末ごとの WebPush 購読情報（Subscription）を永続化 |

---

## セットアップ概要

1. **Cloudflare Pages 連携**: リポジトリを Cloudflare Pages に接続し、公開ディレクトリを `docs` に設定します。あわせて上記の環境変数・VAPID鍵・Workers KV バインディングを登録します。
2. **GitHub Secrets 登録**: リポジトリの **Settings → Secrets and variables → Actions** に `GEMINI_API_KEY`・`CF_NOTIFY_URL`・`CF_NOTIFY_TOKEN` を登録します。
3. **動作確認**: GitHub の **Actions → Daily AI News Digest → Run workflow** を手動実行し、ページの公開と WebPush 通知の到達を確認します。
4. **ローカル開発・テスト**:
```bash
pip install -r requirements.txt
python src/fetch.py
python src/summarize.py --mock   # APIキーなしでUI確認する場合
python src/render_web.py

```
