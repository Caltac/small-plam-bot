import logging
import os
from pathlib import Path
from typing import Optional

import discord
from discord.ext import commands
from dotenv import load_dotenv

from process_lock import LOCK_FILE_PATH, SingleInstanceError, SingleInstanceLock

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("bot")

COGS_DIR = Path(__file__).parent / "cogs"


def _get_dev_guild() -> Optional[discord.Object]:
    raw = os.getenv("DEV_GUILD_ID", "").strip()
    return discord.Object(id=int(raw)) if raw.isdigit() else None


def discover_extensions() -> list[str]:
    if not COGS_DIR.exists():
        return []
    extensions: list[str] = []
    for path in sorted(COGS_DIR.glob("*.py")):
        if path.name.startswith("_"):
            continue
        extensions.append(f"cogs.{path.stem}")
    return extensions


class MyBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        for ext in discover_extensions():
            try:
                await self.load_extension(ext)
                logger.info("拡張を読み込みました: %s", ext)
            except Exception:
                logger.exception("拡張の読み込みに失敗しました: %s", ext)

        synced = await self.tree.sync()
        logger.info("グローバルコマンドを同期しました（%d 件）", len(synced))

        dev_guild = _get_dev_guild()
        if dev_guild is not None:
            try:
                dev_synced = await self.tree.sync(guild=dev_guild)
                logger.info(
                    "管理サーバー (%s) 専用コマンドを同期しました（%d 件）",
                    dev_guild.id,
                    len(dev_synced),
                )
            except discord.HTTPException:
                logger.exception(
                    "管理サーバー (%s) のコマンド同期に失敗しました。DEV_GUILD_ID を確認してください。",
                    dev_guild.id,
                )

    async def on_ready(self) -> None:
        if self.user is not None:
            logger.info("ログインしました: %s (ID: %s)", self.user, self.user.id)


bot = MyBot()


def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError(
            ".env に DISCORD_TOKEN が設定されていません。値を確認してから再実行してください。"
        )

    try:
        with SingleInstanceLock(LOCK_FILE_PATH):
            bot.run(token, log_handler=None)
    except SingleInstanceError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()