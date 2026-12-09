# AIニュースダイジェスト自動配信システム（フェーズ1: Web公開版）

GitHub Actions 上で毎朝 07:00 JST に最新のAI技術ニュース・医療／調剤薬局DXニュースを自動収集し、Gemini API で重複統合・分類・要約して GitHub Pages へ自動公開するサーバーレス構成です。

## ファイル構成

```text
ai-news-digest/
├── .github/workflows/daily_digest.yml  # 毎朝7:00 JST自動実行＆公開
├── sources.yaml                        # 巡回するRSS・GitHub Releases・NVD設定
├── requirements.txt                    # Python依存ライブラリ
├── src/
│   ├── fetch.py                        # 直近72時間の一次情報を収集
│   ├── summarize.py                    # Gemini APIでJSON形式に要約・分類
│   └── render_web.py                   # JSONからWebページ（最新号＋過去アーカイブ）を生成
├── templates/
│   └── index.html.j2                   # Webページ用HTMLテンプレート
├── data/                               # 生成されたJSON（自動蓄積）
└── docs/                               # GitHub Pages公開用HTML（自動生成）
```

## セットアップ手順（5ステップ）

### 1. GitHubリポジトリを作成してファイルを配置
1. GitHubで新しいリポジトリ（例: `ai-news-digest`）を作成します。
   - **GitHub Pagesを無料で使う場合**: Publicリポジトリにするか、Cloudflare Pages（Privateリポジトリ対応・無料）と連携してください。
2. このフォルダの中身一式をリポジトリにアップロード（または `git push`）します。

### 2. Gemini APIキーを取得してGitHub Secretsへ登録
1. [Google AI Studio](https://aistudio.google.com/) でAPIキーを発行します。
2. GitHubリポジトリの **Settings → Secrets and variables → Actions → New repository secret** を開きます。
3. Name に `GEMINI_API_KEY`、Secret に発行したAPIキーを入力して保存します。
   - 使用モデルは `.github/workflows/daily_digest.yml` 内の `GEMINI_MODEL`（初期値: `gemini-3.5-flash-lite`）から自由に変更できます。

### 3. GitHub Pagesを有効化
1. リポジトリの **Settings → Pages** を開きます。
2. **Build and deployment → Source** を `Deploy from a branch` にし、Branch を `main`、フォルダを `/docs` に設定して Save します。

### 4. 手動テスト実行
1. リポジトリの **Actions** タブ → **Daily AI News Digest** → **Run workflow** をクリックします。
2. 1〜2分で完了し、`https://<GitHubユーザー名>.github.io/<リポジトリ名>/` に最新ダイジェストが公開されます。

### 5. 巡回先のカスタマイズ
`sources.yaml` を編集するだけで、RSSフィードの追加・削除や `lookback_hours`（収集対象時間、初期値72時間）を変更できます。

## フェーズ2（LINEプッシュ通知）を後から追加する方法

本構成では要約結果が毎回 `data/latest.json` に保存されます。後からLINE通知を追加する場合は、`data/latest.json` を読み込んで LINE Messaging API の Flex Message を送信する `src/notify_line.py` を1ファイル追加し、`.github/workflows/daily_digest.yml` のコメントアウト箇所を有効化するだけで連携できます。
