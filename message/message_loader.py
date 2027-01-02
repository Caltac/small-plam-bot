import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("bot.messages")

MESSAGES_PATH = Path(__file__).parent / "message.json"

DEFAULT_MESSAGES: dict[str, dict[str, str | list[str]]] = {
    "absence": {
        "panel_title": "参加・欠席申請 提出窓口",
        "panel_description": [
            "下のボタンを押して申請フォームを入力・送信してください。",
            "送信内容は運営チャンネルのみに届き、他のメンバーには表示されません。",
        ],
        "forum_thread_title": "参加・欠席申請 提出窓口",
        "button_label": "申請フォームを開く",
        "button_emoji": "📝",
        "modal_title": "参加・欠席申請フォーム",
        "period_label": "共闘枠期間",
        "period_placeholder": "例：1/10〜1/15（未定の場合は「未定」など）",
        "notes_label": "備考・詳細",
        "notes_placeholder": "連絡事項や補足があれば入力してください（任意）",
        "notes_empty_fallback": "なし",
        "mod_embed_title": "参加・欠席申請が届きました",
        "mod_field_submitter": "提出者",
        "mod_field_period": "共闘枠期間",
        "mod_field_notes": "備考・詳細",
        "submit_success": "申請を受け付けました。運営チャンネルへ送信済みです。",
    },
    "report": {
        "panel_title": "通報・トラブル報告窓口",
        "panel_description": [
            "下のボタンを押して報告フォームを入力・送信してください。",
            "送信内容は運営チャンネルのみに届き、他のメンバーには表示されません。",
        ],
        "forum_thread_title": "通報・トラブル報告窓口",
        "button_label": "報告フォームを開く",
        "button_emoji": "🚨",
        "modal_title": "通報・トラブル報告フォーム",
        "subject_label": "件名・対象",
        "subject_placeholder": "例：〇〇の件について / チャンネル内のトラブル報告",
        "details_label": "詳しい内容",
        "details_placeholder": "状況や日時など、分かる範囲で記入してください。",
        "mod_embed_title": "通報・トラブル報告が届きました",
        "mod_field_reporter": "報告者",
        "mod_field_subject": "件名・対象",
        "mod_field_details": "詳しい内容",
        "submit_success": "報告を受け付けました。運営チャンネルへ送信済みです。",
    },
    "setting": {
        "panel_title": "⚙️ {guild_name} のBot設定パネル（管理者専用）",
        "panel_description": [
            "下のプルダウンでチャンネルを選び、最下段のボタンから窓口メッセージを設置します。",
            "設置されたフォーム呼び出しボタンは、チャンネルを見られるメンバー全員が利用できます。",
        ],
        "join_dm_title": "「{guild_name}」への導入ありがとうございます",
        "join_dm_description": [
            "初期設定はサーバー内の任意のチャンネルで **`/setting`** を実行してください。",
            "設定パネルは **管理者権限を持つメンバーのみ** 実行・閲覧できます（本人限定表示のため一般メンバーには見えません）。",
        ],
        "join_dm_steps_title": "初期設定の流れ",
        "join_dm_steps_body": [
            "1. サーバー内で `/setting` を実行",
            "2. プルダウンで「参加申請」「通報・報告」それぞれの設置先・転送先チャンネルを選択",
            "3. 下部の設置ボタンを押すと、指定チャンネルにフォーム呼び出しボタンが投稿されます",
        ],
        "join_dm_perms_title": "Botに必要なチャンネル権限（特に鍵付きチャンネル）",
        "join_dm_perms_body": [
            "・チャンネルを見る",
            "・メッセージを送信（フォーラムの場合はスレッドでメッセージを送信）",
            "・埋め込みリンク",
        ],
    },
"common": {
    "guild_only_error": "サーバー内から送信してください。",
    "mod_channel_unconfigured": "転送先チャンネルが未設定、またはアクセスできません。管理者に `/setting` での設定を確認してもらってください。",
    "mod_channel_forbidden": "転送先チャンネルへの送信権限が不足しています。管理者にBotのチャンネル権限を確認してもらってください。",
    "admin_only_error": "この操作はサーバーの「管理者」権限を持つメンバーのみ実行できます。",
    "setting_permission_error": "この設定パネルはサーバーの「管理者」、または `/setting` で許可されたロール・ユーザーのみ操作できます。",
    "owner_only_error": "このコマンドはBotオーナーのみ実行できます。",
    "permission_denied_error": "この操作を実行する権限がありません。",
    "discord_forbidden_error": "Botの権限が不足しているため処理できませんでした。管理者にチャンネル権限を確認してもらってください。",
    "discord_not_found_error": "対象のメッセージまたは操作の有効期限が切れています。コマンドを再実行してください。",
    "discord_http_error": "Discordとの通信エラーが発生しました（ステータス: {status}）。時間をおいて再試行してください。",
    "unexpected_error": "予期しないエラーが発生しました。時間をおいて再試行するか、管理者にログを確認してもらってください。",
    "cooldown_error": "短時間に連続して操作されています。あと {seconds} 秒ほど待ってから再度お試しください。"
  },
}

_cache_mtime: float | None = None
_cache_path: Path | None = None
_cache_data: dict[str, Any] = {}


def reset_message_cache() -> None:
    """テストや強制再読み込み用にキャッシュをクリアする。"""
    global _cache_mtime, _cache_path, _cache_data
    _cache_mtime = None
    _cache_path = None
    _cache_data = {}


def _normalize_text(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(line, str) for line in value):
        return "\n".join(value)
    return None


def _load_custom_messages() -> dict[str, Any]:
    global _cache_mtime, _cache_path, _cache_data

    if not MESSAGES_PATH.exists():
        _cache_mtime = None
        _cache_path = MESSAGES_PATH
        _cache_data = {}
        return _cache_data

    try:
        mtime = MESSAGES_PATH.stat().st_mtime
        if _cache_path == MESSAGES_PATH and _cache_mtime == mtime:
            return _cache_data

        raw = json.loads(MESSAGES_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            logger.warning("messages.json のルートがオブジェクトではないためデフォルト文言を使用します。")
            _cache_data = {}
        else:
            _cache_data = raw
        _cache_mtime = mtime
        _cache_path = MESSAGES_PATH
        return _cache_data
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("messages.json の読み込みに失敗したためデフォルト文言を使用します: %s", e)
        return {}


def get_message(section: str, key: str, **kwargs: Any) -> str:
    """messages.json から文言を取得。未定義・破損・フォーマット失敗時は DEFAULT_MESSAGES へフォールバック。"""
    default_raw = DEFAULT_MESSAGES.get(section, {}).get(key, "")
    default_text = _normalize_text(default_raw) or ""

    custom_section = _load_custom_messages().get(section)
    raw_value = custom_section.get(key) if isinstance(custom_section, dict) else None
    text = _normalize_text(raw_value)
    if text is None or text == "":
        text = default_text

    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, ValueError, IndexError) as e:
            logger.warning("文言フォーマット失敗 (%s.%s): %s / デフォルトへフォールバックします。", section, key, e)
            try:
                return default_text.format(**kwargs)
            except (KeyError, ValueError, IndexError):
                return default_text
    return text