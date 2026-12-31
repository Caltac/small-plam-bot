# Discord 共闘枠参加申請 & 問題通報 Bot

共闘枠の参加申請と問題・トラブルの通報を、永続ボタン＋モーダルフォームで受け付け、モデレーター専用チャンネルへ転送する Discord Bot です。

## ファイル構成

```text
.
├── main.py            # Bot本体・Cog読み込み・/reloadコマンド
├── cogs/
│   ├── absence.py     # 共闘枠参加申請機能
│   └── report.py      # 問題通報機能
├── requirements.txt   # 依存ライブラリ
├── .env.example       # 環境変数のテンプレート
└── .gitignore         # Git除外設定
```

## セットアップ手順

1. 仮想環境を作成し、依存ライブラリをインストールします。
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # Windowsの場合は venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. `.env.example` をコピーして `.env` を作成し、トークンとチャンネルIDを設定します。
   ```bash
   cp .env.example .env
   ```

3. Botを起動します。
   ```bash
   python main.py
   ```

## コマンド一覧（管理者のみ）

- `/setup_absence` : 共闘枠参加申請の提出ボタンを設置
- `/setup_report` : 問題・トラブル通報ボタンを設置
- `/reload` : Botを再起動せずに各Cogを再読み込み
