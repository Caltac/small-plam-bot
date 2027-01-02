import logging

import discord
from discord.ext import commands
from dotenv import load_dotenv

from guild_config import get_active_config_path
from process_lock import SingleInstanceError, SingleInstanceLock, get_lock_file_path
from utils.bot_helpers import discover_extensions, get_bot_env, get_bot_token, get_dev_guild
from utils.error_handlers import handle_interaction_error

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("bot")


class MyBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        # 全スラッシュコマンド共通のエラーハンドラを登録
        self.tree.on_error = handle_interaction_error  # type: ignore[assignment]

        for ext in discover_extensions():
            try:
                await self.load_extension(ext)
                logger.info("拡張を読み込みました: %s", ext)
            except Exception:
                logger.exception("拡張の読み込みに失敗しました: %s", ext)

        synced = await self.tree.sync()
        logger.info("グローバルコマンドを同期しました（%d 件）", len(synced))

        dev_guild = get_dev_guild()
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
                    "管理サーバー (%s) のコマンド同期に失敗しました。DEV_GUILD_ID / TEST_DEV_GUILD_ID を確認してください。",
                    dev_guild.id,
                )

    async def on_ready(self) -> None:
        if self.user is not None:
            logger.info(
                "ログインしました [%s]: %s (ID: %s)",
                get_bot_env().upper(),
                self.user,
                self.user.id,
            )


bot = MyBot()


def main() -> None:
    env = get_bot_env()
    token = get_bot_token()
    lock_path = get_lock_file_path()
    config_path = get_active_config_path()

    logger.info(
        "Botを起動します (BOT_ENV=%s, config=%s, lock=%s)",
        env,
        config_path.name,
        lock_path.name,
    )

    try:
        with SingleInstanceLock(lock_path):
            bot.run(token, log_handler=None)
    except SingleInstanceError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()