# システム設計書 — DaikokuScheduleViewer

## 1. 全体構成とデータフロー

```text
[OneDrive: 大黒予定.xlsx]
        │  (HTTPS download=1 / ローカル --file)
        ▼
[Windows 11: backend/ Python スクリプト]
        │  基準日 -1日 〜 +7日（計9日間）を抽出
        ▼
[pwa/data/schedule.json]
        │  (GitHub Pages 等の静的ホスティング / LAN配信)
        ▼
[iPhone Safari: PWA]
        └─ 縦画面 UI（上部: 日付ボタン / 左: 名前 / 右: 詳細）
```

> **採用した配信方式（案A＋簡易パスコード暗号化）**
> - **GitHub Pages** へ `pwa/` ディレクトリを公開し、Windows 11 で Python 抽出スクリプトを実行して暗号化済み `pwa/data/schedule.enc.json` を更新・GitHub へ push する運用を採用する。
> - `backend/extract_schedule.py` は `DAIKOKU_PASSCODE` を使ってスケジュール JSON を **PBKDF2-SHA256 + AES-256-GCM** で暗号化し、PWA 側はブラウザ内の Web Crypto API でパスコード入力時にのみ復号する。
> - 検索エンジン避けとして `pwa/robots.txt` と `<meta name="robots" content="noindex, nofollow">` を配置する。
> - `.github/workflows/deploy-pages.yml` により `main` ブランチ更新時に `pwa/` を自動デプロイする。

---

## 2. Excel 読み取り仕様（参考ソース `get_calendar.py` の知見を反映）

### 2.1 ファイル取得
- OneDrive の共有 URL に対し、`download=1` パラメータを付与して `requests.Session`（`User-Agent` ヘッダー付き、`allow_redirects=True`）でダウンロードする。
- 応答の `Content-Type` が `text/html` の場合はダウンロード失敗とみなし、フォールバックまたはエラーメッセージを表示する。
- テスト・オフライン検証用に `--file` オプションでローカル `.xlsx` ファイルも指定可能にする。

### 2.2 シートおよびセル構造
`openpyxl.load_workbook(..., data_only=True)` で数式結果を読み取る。

- **シート名検索パターン**: `rf"{year}年{month:02d}月[ー－―\-]?予定表"`
  - 長音記号やハイフンの表記揺れ（`ー`, `－`, `―`, `-`）を許容する。
- **ヘッダー行**:
  - 1行目・2行目: トピック
  - 3行目: 日付
  - 4行目: 曜日
- **人別データ行（5行目から3行単位）**:
  - C列（3列目）: 名前（空セルに到達するまで走査）
  - 1行目（`row + 0`）: **タイトル**
  - 2行目（`row + 1`）: **詳細**
  - 3行目（`row + 2`）: **車番**
- **日付列**:
  - E列（5列目）が 1日に対応し、`column = 5 + day - 1` で算出する（3行目の実値との整合チェックも推奨）。

### 2.3 月跨ぎへの対応
抽出対象は「基準日の前1日〜7日先」の連続する **9日間** のため、月末・月初付近では 2 つの月別シートに跨ぐ。
- 各対象日 `(year, month, day)` ごとに必要なシートをキャッシュしながら取得する。
- 片方の月シートが未作成の場合でも、存在する日付分は出力し、警告ログを残す設計とする。

---

## 3. 出力 JSON スキーマ案（`pwa/data/schedule.json`）

PWA 側で「日付選択 → 名前選択 → タイトル・詳細・車番表示」を高速に行えるよう、日付別・名前別に整理した JSON を出力する。

```json
{
  "generated_at": "2026-12-17T15:50:00+09:00",
  "base_date": "2026-12-17",
  "days": [
    {
      "date": "2026-12-16",
      "label": "12/16",
      "weekday": "水",
      "is_base_date": false,
      "schedules": [
        {
          "name": "山田 太郎",
          "title": "配送A",
          "detail": "午前9時 積込",
          "vehicle": "1234"
        }
      ]
    }
  ]
}
```

- **空欄日の扱い**: タイトル・詳細・車番がすべて空の人物については、UI 上でグレーアウト表示（全員表示）するか非表示フィルタを切り替えられるよう、JSON には原則全員分または `has_schedule` 相当の判定が可能な形で保持する方針とする。

---

## 4. PWA UI 設計（iPhone 縦画面向け）

1. **画面上部（日付・曜日バー）**
   - 9日分の「日付（例: `12/17`）＋曜日（例: `木`）」ボタンを配置（横スクロールまたは折り返しでタップしやすいサイズを確保）。
   - 初期表示時は **基準日** を自動選択状態にする。
   - 土曜・日曜・基準日は色分けして視認性を高める。
2. **メイン領域（左右2ペイン構成）**
   - **左列（幅 約35%）**: 名前一覧を縦スクロールで表示。予定がある人はインジケータ等で判別しやすくする。
   - **右列（幅 約65%）**: 選択した人物の「タイトル」「詳細」「車番」をカード形式で大きく見やすく表示。
3. **PWA 要件**
   - `manifest.webmanifest`（`display: standalone`, テーマカラー・アイコン設定）
   - `sw.js`（Service Worker）：アプリ本体（HTML/CSS/JS）はキャッシュ、JSON データは **Network-First**（通信成功時は最新取得、オフライン時は直近キャッシュを表示）とし、最終更新日時を画面に表示する。
   - iOS Safari 向けに `apple-mobile-web-app-capable` / `apple-touch-icon` / `viewport-fit=cover`（セーフエリア対応）を設定する。

---

## 5. 今後の実装フェーズ

1. **Phase 1: Backend 実装（Python）**
   - OneDrive ダウンロード、9日間抽出（月跨ぎ対応）、JSON 出力 CLI の実装
   - ローカルテスト用サンプル Excel / 単体テストの作成
2. **Phase 2: PWA 実装（HTML / CSS / JS）**
   - iPhone 縦画面レイアウト、日付・名前選択、詳細表示、Service Worker の実装
3. **Phase 3: 運用・デプロイ整備**
   - iPhone への配信方法（GitHub Pages 等）の確定と更新バッチ化
