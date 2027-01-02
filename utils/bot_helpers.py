import os
from pathlib import Path
from typing import Literal, Optional

import discord

BASE_DIR = Path(__file__).resolve().parent.parent
COGS_DIR = BASE_DIR / "cogs"

BotEnv = Literal["prod", "test"]


def get_bot_env() -> BotEnv:
    """環境変数 BOT_ENV を解釈して 'prod' または 'test' を返す（未設定時は 'prod'）。"""
    raw = os.getenv("BOT_ENV", "").strip().lower()
    if raw in ("", "prod"):
        return "prod"
    if raw == "test":
        return "test"
    raise ValueError(
        f"BOT_ENV には 'prod' または 'test' を指定してください（現在値: {raw!r}）"
    )


def get_bot_token() -> str:
    """現在の BOT_ENV に対応する Discord Bot トークンを取得する。"""
    env = get_bot_env()
    env_key = "TEST_DISCORD_TOKEN" if env == "test" else "DISCORD_TOKEN"
    token = os.getenv(env_key, "").strip()
    if not token:
        raise RuntimeError(
            f".env に {env_key} が設定されていません（現在のモード: BOT_ENV={env}）。"
            "値を確認してから再実行してください。"
        )
    return token


def get_dev_guild() -> Optional[discord.Object]:
    """現在の BOT_ENV に対応する DEV_GUILD_ID が数字なら discord.Object を返す。"""
    env = get_bot_env()
    env_key = "TEST_DEV_GUILD_ID" if env == "test" else "DEV_GUILD_ID"
    raw = os.getenv(env_key, "").strip()
    return discord.Object(id=int(raw)) if raw.isdigit() else None


def discover_extensions(cogs_dir: Optional[Path] = None) -> list[str]:
    """cogs/ 配下の拡張モジュール名一覧を取得する（_ 始まりのファイルは除外）。"""
    target_dir = COGS_DIR if cogs_dir is None else cogs_dir
    if not target_dir.exists():
        return []
    extensions: list[str] = []
    for path in sorted(target_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        extensions.append(f"cogs.{path.stem}")
    return extensions