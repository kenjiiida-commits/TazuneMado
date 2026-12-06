# 今週のLinuxニュース（たずね窓が読み込むファイル）

週に一度の自動収集が `latest.json` を書き換えます。過去の分は `YYYY-MM-DD.json` として残します。
たずね窓は起動時に `latest.json` を読み込み、最初の画面に出し、AIへの説明にも使います。

## latest.json の形

```json
{
  "updated": "2026-12-07",
  "items": [
    {
      "category": "Ubuntu / ディストリ / カーネル / デスクトップ / セキュリティ / ソフト / その他",
      "title": "見出し（40字以内）",
      "summary": "初心者にもわかる説明（2〜3文）",
      "beginner_tip": "初心者がすること・気をつけること（なければ省略）",
      "url": "元の記事のURL",
      "date": "記事の日付 YYYY-MM-DD"
    }
  ]
}
```
