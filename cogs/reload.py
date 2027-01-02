import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from message.message_loader import get_message
from utils.bot_helpers import discover_extensions, get_dev_guild
from utils.error_handlers import send_ephemeral

logger = logging.getLogger("bot.reload")


class NotBotOwner(app_commands.CheckFailure):
    """Botオーナー以外がオーナー限定コマンドを実行した際の例外。"""


async def is_bot_owner(interaction: discord.Interaction) -> bool:
    """Discord Developer Portal 上のBotオーナー（またはチームメンバー）のみ許可する。"""
    client = interaction.client
    if hasattr(client, "is_owner") and await client.is_owner(interaction.user):
        return True
    raise NotBotOwner(get_message("common", "owner_only_error"))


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


class ReloadCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="reload",
        description="Cogを再読み込みします（Botオーナー専用・未指定で全件）",
    )
    @app_commands.describe(
        cog="再読み込みするCog名（例: setting, absence, report）。空欄なら全て再読み込み",
        sync="スラッシュコマンドも再同期するか（デフォルト: True）",
    )
    @app_commands.autocomplete(cog=cog_name_autocomplete)
    @app_commands.default_permissions(administrator=True)
    @app_commands.check(is_bot_owner)
    async def reload_cogs(
        self,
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
                if ext in self.bot.extensions:
                    await self.bot.reload_extension(ext)
                    results.append(f"✅ 再読み込み: `{ext}`")
                else:
                    await self.bot.load_extension(ext)
                    results.append(f"🆕 新規読み込み: `{ext}`")
            except Exception as e:
                logger.exception("Cogの読み込みに失敗しました: %s", ext)
                results.append(f"❌ 失敗: `{ext}` ({type(e).__name__}: {e})")

        if sync:
            synced = await self.bot.tree.sync()
            results.append(f"🔄 グローバルコマンド同期完了（{len(synced)} 件）")
            dev_guild = get_dev_guild()
            if dev_guild is not None:
                dev_synced = await self.bot.tree.sync(guild=dev_guild)
                results.append(f"🔄 管理サーバーコマンド同期完了（{len(dev_synced)} 件）")

        await send_ephemeral(interaction, "\n".join(results))


async def setup(bot: commands.Bot) -> None:
    dev_guild = get_dev_guild()
    if dev_guild is not None:
        await bot.add_cog(ReloadCog(bot), guild=dev_guild)
    else:
        await bot.add_cog(ReloadCog(bot))