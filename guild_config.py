import json
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from utils.bot_helpers import get_bot_env

logger = logging.getLogger("bot.config")

_DEFAULT_CONFIG_PATH = Path(__file__).parent / "guild_config.json"
CONFIG_PATH = _DEFAULT_CONFIG_PATH

INT_FIELDS: tuple[str, ...] = (
    "absence_button_channel_id",
    "absence_mod_channel_id",
    "absence_panel_channel_id",
    "absence_panel_message_id",
    "report_button_channel_id",
    "report_mod_channel_id",
    "report_panel_channel_id",
    "report_panel_message_id",
)

ID_LIST_FIELDS: tuple[str, ...] = (
    "setting_allowed_role_ids",
    "setting_allowed_user_ids",
)


def get_active_config_path() -> Path:
    """BOT_ENV に応じた設定ファイルのパスを返す（test 時は guild_config.test.json）。"""
    if CONFIG_PATH != _DEFAULT_CONFIG_PATH:
        return CONFIG_PATH
    if get_bot_env() == "test":
        return CONFIG_PATH.with_name("guild_config.test.json")
    return CONFIG_PATH


def make_default_guild_config() -> dict[str, Any]:
    cfg: dict[str, Any] = {field: None for field in INT_FIELDS}
    for field in ID_LIST_FIELDS:
        cfg[field] = []
    return cfg


DEFAULT_GUILD_CONFIG: dict[str, Any] = make_default_guild_config()


def _normalize_id_list(value: Any) -> list[int]:
    if not isinstance(value, list):
        return []
    result: list[int] = []
    seen: set[int] = set()
    for item in value:
        if isinstance(item, int) and not isinstance(item, bool) and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _normalize_guild_entry(saved: Any) -> dict[str, Any]:
    cfg = make_default_guild_config()
    if not isinstance(saved, dict):
        return cfg
    for field in INT_FIELDS:
        val = saved.get(field)
        if isinstance(val, int) and not isinstance(val, bool):
            cfg[field] = val
    for field in ID_LIST_FIELDS:
        cfg[field] = _normalize_id_list(saved.get(field))
    return cfg


def _backup_corrupted_config(target_path: Path) -> None:
    """破損した設定ファイルを上書き前に .bak として退避する。"""
    if not target_path.exists():
        return
    backup_path = target_path.with_name(f"{target_path.name}.bak")
    try:
        shutil.copy2(target_path, backup_path)
        logger.warning(
            "破損した設定ファイルを %s に退避しました。",
            backup_path,
        )
    except OSError as exc:
        logger.warning("破損設定ファイルの退避に失敗しました: %s", exc)


def load_all_configs() -> dict[str, Any]:
    target_path = get_active_config_path()
    if not target_path.exists():
        return {"guilds": {}}
    try:
        data = json.loads(target_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        logger.warning("%s の解析に失敗しました: %s", target_path.name, exc)
        _backup_corrupted_config(target_path)
        return {"guilds": {}}
    except OSError as exc:
        logger.warning("%s の読み込みに失敗しました: %s", target_path.name, exc)
        return {"guilds": {}}
    if not isinstance(data, dict) or not isinstance(data.get("guilds"), dict):
        logger.warning("%s の構造が不正なためデフォルトを使用します。", target_path.name)
        _backup_corrupted_config(target_path)
        return {"guilds": {}}
    return data


def save_all_configs(data: dict[str, Any]) -> None:
    """一時ファイルへ書き出してから os.replace() でアトミックに差し替える。"""
    target_path = get_active_config_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target_path.parent,
            prefix=f".{target_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fp:
            tmp_path = Path(fp.name)
            fp.write(payload)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def get_guild_config(guild_id: int) -> dict[str, Any]:
    data = load_all_configs()
    return _normalize_guild_entry(data["guilds"].get(str(guild_id)))


def update_guild_config(guild_id: int, **updates: Any) -> dict[str, Any]:
    data = load_all_configs()
    key = str(guild_id)
    current = _normalize_guild_entry(data["guilds"].get(key))
    for field, value in updates.items():
        if field in INT_FIELDS:
            current[field] = value if (isinstance(value, int) and not isinstance(value, bool)) else None
        elif field in ID_LIST_FIELDS:
            current[field] = _normalize_id_list(value)
    data["guilds"][key] = current
    save_all_configs(data)
    return current


def reset_setting_permissions(guild_id: int) -> dict[str, Any]:
    return update_guild_config(
        guild_id,
        setting_allowed_role_ids=[],
        setting_allowed_user_ids=[],
    )


def reset_guild_config(guild_id: int) -> dict[str, Any]:
    data = load_all_configs()
    data["guilds"].pop(str(guild_id), None)
    save_all_configs(data)
    return make_default_guild_config()