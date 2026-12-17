# DaikokuScheduleViewer

大黒予定（OneDrive 上の Excel 予定表）から基準日前後のスケジュールを Python で抽出し、GitHub Pages 経由で iPhone の PWA（縦画面）から参照するためのプロジェクトです。

## フォルダ構成

```text
DaikokuScheduleViewer/
├── .github/workflows/
│   └── deploy-pages.yml      # GitHub Pages へ pwa/ を自動デプロイ
├── backend/
│   ├── .env.example          # 環境変数テンプレート（Excel URL など）
│   ├── extract_schedule.py   # Excel 取得・JSON 抽出スクリプト
│   ├── requirements.txt      # Python 依存パッケージ
│   └── update_schedule.ps1   # 抽出〜GitHub push 用補助スクリプト
├── pwa/                      # iPhone 向け PWA（GitHub Pages 公開対象）
│   ├── data/                 # 出力先 schedule.json の配置ディレクトリ
│   ├── icons/                # PWA・iOS ホーム画面用アイコン
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   ├── manifest.webmanifest
│   └── sw.js
├── docs/
│   └── design.md             # システム設計書
├── tests/
│   └── test_extract_schedule.py
├── .gitignore
├── README.md
└── ツール要件.txt
```

## セットアップ手順（Windows 11）

1. **依存パッケージのインストール**
   ```powershell
   py -m pip install -r backend/requirements.txt
   ```
2. **環境変数の設定**
   `backend/.env.example` をコピーして `backend/.env` を作成し、以下を設定します（`.env` は `.gitignore` により Git 管理対象外です）。
   - `DAIKOKU_EXCEL_URL`: OneDrive 上の Excel 共有 URL
   - `DAIKOKU_PASSCODE`: PWA 閲覧時に要求するパスコード（AES-256-GCM 暗号化に使用）

## 使い方

### 1. スケジュール JSON の抽出
- 実行日を基準日として取得する場合:
  ```powershell
  py backend/extract_schedule.py
  ```
- 基準日を指定する場合:
  ```powershell
  py backend/extract_schedule.py --date 2026-12-17
  ```
- ローカルの Excel ファイルを使ってテストする場合:
  ```powershell
  py backend/extract_schedule.py --file path/to/schedule.xlsx --date 2026-12-17
  ```
- 抽出と同時に GitHub へ commit & push する場合:
  ```powershell
  .\backend\update_schedule.ps1 -Push
  ```

### 2. GitHub Pages への公開設定（初回のみ）
1. GitHub 上にリポジトリを作成し、このプロジェクトを push します。
   > **注意**: `ツール要件.txt` に共有 URL が含まれているため、公開範囲を限定したい場合は **Private リポジトリ** を使うか、Public にする前に `ツール要件.txt` 内の URL を削除してください。
2. GitHub リポジトリの **Settings → Pages → Build and deployment → Source** で **GitHub Actions** を選択します。
3. `.github/workflows/deploy-pages.yml` により、`pwa/` 配下が自動デプロイされます。

### 3. iPhone での利用方法
1. iPhone の Safari で公開された GitHub Pages URL を開きます。
2. 共有ボタン → **「ホーム画面に追加」** をタップします。
3. ホーム画面のアイコンから起動すると、上部に日付・曜日ボタン、左に名前一覧、右に「タイトル・詳細・車番」が表示されます。

## テストの実行

```powershell
py -m unittest discover -s tests -v
```
