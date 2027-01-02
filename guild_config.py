import json
from pathlib import Path
from typing import Any, Optional

CONFIG_PATH = Path(__file__).parent / "guild_config.json"

DEFAULT_GUILD_CONFIG: dict[str, Optional[int]] = {
    "absence_button_channel_id": None,
    "absence_mod_channel_id": None,
    "absence_panel_channel_id": None,
    "absence_panel_message_id": None,
    "report_button_channel_id": None,
    "report_mod_channel_id": None,
    "report_panel_channel_id": None,
    "report_panel_message_id": None,
}


def load_all_configs() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {"guilds": {}}
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"guilds": {}}
    if not isinstance(data, dict) or not isinstance(data.get("guilds"), dict):
        return {"guilds": {}}
    return data


def save_all_configs(data: dict[str, Any]) -> None:
    CONFIG_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def get_guild_config(guild_id: int) -> dict[str, Optional[int]]:
    data = load_all_configs()
    saved = data["guilds"].get(str(guild_id), {})
    if not isinstance(saved, dict):
        saved = {}
    return {**DEFAULT_GUILD_CONFIG, **saved}


def update_guild_config(guild_id: int, **updates: Optional[int]) -> dict[str, Optional[int]]:
    data = load_all_configs()
    key = str(guild_id)
    current = {**DEFAULT_GUILD_CONFIG, **data["guilds"].get(key, {})}
    for field, value in updates.items():
        if field in DEFAULT_GUILD_CONFIG:
            current[field] = value
    data["guilds"][key] = current
    save_all_configs(data)
    return current


def reset_guild_config(guild_id: int) -> dict[str, Optional[int]]:
    data = load_all_configs()
    data["guilds"].pop(str(guild_id), None)
    save_all_configs(data)
    return dict(DEFAULT_GUILD_CONFIG)