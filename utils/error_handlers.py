import logging

import discord
from discord import app_commands

from message.message_loader import get_message

logger = logging.getLogger("bot.error")


async def send_ephemeral(interaction: discord.Interaction, message: str) -> bool:
    """defer 済みかどうかに応じて本人限定メッセージを安全に送信する。"""
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
        return True
    except (discord.NotFound, discord.HTTPException):
        logger.warning(
            "ephemeral応答の送信に失敗しました (interaction_id=%s)",
            getattr(interaction, "id", "unknown"),
        )
        return False


def describe_discord_error(error: Exception) -> str:
    """Discord API例外・予期せぬ例外を共通のユーザー向けメッセージへ変換する。"""
    if isinstance(error, discord.Forbidden):
        return get_message("common", "discord_forbidden_error")
    if isinstance(error, discord.NotFound):
        return get_message("common", "discord_not_found_error")
    if isinstance(error, discord.HTTPException):
        return get_message(
            "common",
            "discord_http_error",
            status=getattr(error, "status", "不明"),
        )
    return get_message("common", "unexpected_error")


async def safe_edit_interaction_message(
    interaction: discord.Interaction,
    *,
    embed: discord.Embed,
    view: discord.ui.View,
    deferred: bool = False,
) -> bool:
    """設定パネル等のメッセージ更新を安全に行い、期限切れ・更新失敗時は共通エラーを返す。"""
    try:
        if deferred or interaction.response.is_done():
            await interaction.edit_original_response(embed=embed, view=view)
        else:
            await interaction.response.edit_message(embed=embed, view=view)
        return True
    except (discord.Forbidden, discord.NotFound, discord.HTTPException) as exc:
        logger.warning("メッセージ更新に失敗しました: %s", exc)
        await send_ephemeral(interaction, describe_discord_error(exc))
        return False


async def handle_interaction_error(
    interaction: discord.Interaction,
    error: Exception,
) -> None:
    """スラッシュコマンド・View・Modal 共通のエラーハンドラ。"""
    if isinstance(error, app_commands.CommandInvokeError) and error.original is not None:
        error = error.original

    if isinstance(error, app_commands.NoPrivateMessage):
        await send_ephemeral(interaction, get_message("common", "guild_only_error"))
        return

    if isinstance(error, app_commands.MissingPermissions):
        await send_ephemeral(interaction, get_message("common", "admin_only_error"))
        return

    if isinstance(error, app_commands.CheckFailure):
        message = str(error).strip() or get_message("common", "permission_denied_error")
        await send_ephemeral(interaction, message)
        return

    if isinstance(error, (discord.Forbidden, discord.NotFound, discord.HTTPException)):
        logger.warning("Discord APIエラーが発生しました: %s", error)
        await send_ephemeral(interaction, describe_discord_error(error))
        return

    logger.exception("未処理の例外が発生しました", exc_info=error)
    await send_ephemeral(interaction, describe_discord_error(error))


class SafeView(discord.ui.View):
    """View 内で発生した例外を共通ハンドラへ委譲する基底クラス。"""

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ) -> None:
        await handle_interaction_error(interaction, error)


class SafeModal(discord.ui.Modal):
    """Modal 送信時に発生した例外を共通ハンドラへ委譲する基底クラス。"""

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
    ) -> None:
        await handle_interaction_error(interaction, error)