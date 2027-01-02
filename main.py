import logging
import os
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("bot")

COGS_DIR = Path(__file__).parent / "cogs"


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
        logger.info("スラッシュコマンドを同期しました（%d 件）", len(synced))

    async def on_ready(self) -> None:
        if self.user is not None:
            logger.info("ログインしました: %s (ID: %s)", self.user, self.user.id)


bot = MyBot()


async def cog_name_autocomplete(
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    choices: list[app_commands.Choice[str]] = []
    for ext in discover_extensions():
        short_name = ext.removeprefix("cogs.")
        if current.lower() in short_name.lower():
            choices.append(app_commands.Choice(name=short_name, value=short_name))
    return choices[:25]


@bot.tree.command(name="reload", description="Cogを再読み込みします（管理者専用・未指定で全件）")
@app_commands.describe(
    cog="再読み込みするCog名（例: setting, absence, report）。空欄なら全て再読み込み",
    sync="スラッシュコマンドも再同期するか（デフォルト: True）",
)
@app_commands.autocomplete(cog=cog_name_autocomplete)
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def reload_cogs(
    interaction: discord.Interaction,
    cog: Optional[str] = None,
    sync: bool = True,
) -> None:
    await interaction.response.defer(ephemeral=True)

    if cog:
        ext_name = cog if cog.startswith("cogs.") else f"cogs.{cog}"
        targets = [ext_name]
    else:
        targets = discover_extensions()

    results: list[str] = []
    for ext in targets:
        try:
            if ext in bot.extensions:
                await bot.reload_extension(ext)
                results.append(f"✅ 再読み込み: `{ext}`")
            else:
                await bot.load_extension(ext)
                results.append(f"🆕 新規読み込み: `{ext}`")
        except Exception as e:
            logger.exception("Cogの読み込みに失敗しました: %s", ext)
            results.append(f"❌ 失敗: `{ext}` ({type(e).__name__}: {e})")

    if sync:
        synced = await bot.tree.sync()
        results.append(f"🔄 コマンド同期完了（{len(synced)} 件）")

    await interaction.followup.send("\n".join(results), ephemeral=True)


@reload_cogs.error
async def reload_cogs_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
) -> None:
    if isinstance(error, app_commands.MissingPermissions):
        message = "このコマンドはサーバーの「管理者」権限を持つメンバーのみ実行できます。"
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
        return
    raise error


def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError(
            ".env に DISCORD_TOKEN が設定されていません。値を確認してから再実行してください。"
        )
    bot.run(token, log_handler=None)


if __name__ == "__main__":
    main()