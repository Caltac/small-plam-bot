from typing import Optional

import discord
from discord.ext import commands

from guild_config import get_guild_config
from message.message_loader import get_message


async def _resolve_sendable_channel(
    guild: discord.Guild,
    channel_id: Optional[int],
) -> Optional[discord.TextChannel | discord.Thread]:
    if not channel_id:
        return None
    channel = guild.get_channel_or_thread(channel_id)
    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None
    if isinstance(channel, (discord.TextChannel, discord.Thread)):
        return channel
    return None


def build_report_panel_embed() -> discord.Embed:
    return discord.Embed(
        title=get_message("report", "panel_title"),
        description=get_message("report", "panel_description"),
        color=discord.Color.red(),
    )


class ReportModal(discord.ui.Modal):
    def __init__(self) -> None:
        super().__init__(title=get_message("report", "modal_title"))
        self.subject = discord.ui.TextInput(
            label=get_message("report", "subject_label"),
            placeholder=get_message("report", "subject_placeholder"),
            required=True,
            max_length=100,
        )
        self.details = discord.ui.TextInput(
            label=get_message("report", "details_label"),
            style=discord.TextStyle.paragraph,
            placeholder=get_message("report", "details_placeholder"),
            required=True,
            max_length=1500,
        )
        self.add_item(self.subject)
        self.add_item(self.details)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                get_message("common", "guild_only_error"),
                ephemeral=True,
            )
            return

        cfg = get_guild_config(interaction.guild.id)
        report_channel_id = (
            cfg.get("report_mod_channel_id") or cfg.get("absence_mod_channel_id")
        )
        report_channel = await _resolve_sendable_channel(interaction.guild, report_channel_id)

        if report_channel is None:
            await interaction.response.send_message(
                get_message("common", "mod_channel_unconfigured"),
                ephemeral=True,
            )
            return

        user = interaction.user
        embed = discord.Embed(
            title=get_message("report", "mod_embed_title"),
            color=discord.Color.red(),
            timestamp=discord.utils.utcnow(),
        )
        embed.set_author(
            name=f"{user.display_name} ({user.name})",
            icon_url=user.display_avatar.url,
        )
        embed.add_field(
            name=get_message("report", "mod_field_reporter"),
            value=f"{user.mention} (`{user.id}`)",
            inline=False,
        )
        embed.add_field(
            name=get_message("report", "mod_field_subject"),
            value=self.subject.value,
            inline=False,
        )
        embed.add_field(
            name=get_message("report", "mod_field_details"),
            value=self.details.value,
            inline=False,
        )

        try:
            await report_channel.send(embed=embed)
        except discord.Forbidden:
            await interaction.response.send_message(
                get_message("common", "mod_channel_forbidden"),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            get_message("report", "submit_success"),
            ephemeral=True,
        )


class ReportButtonView(discord.ui.View):
    """権限チェックなし。ボタンが見えるメンバーなら誰でも入力フォームを開ける。"""

    def __init__(self) -> None:
        super().__init__(timeout=None)
        self.open_modal.label = get_message("report", "button_label")
        emoji = get_message("report", "button_emoji").strip()
        self.open_modal.emoji = emoji or None

    @discord.ui.button(
        label="報告フォームを開く",
        style=discord.ButtonStyle.danger,
        emoji="🚨",
        custom_id="persistent:report_open_modal",
    )
    async def open_modal(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await interaction.response.send_modal(ReportModal())


class ReportCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        # Bot再起動後も既存ボタンがそのまま動作するよう永続ビューを登録
        self.bot.add_view(ReportButtonView())


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ReportCog(bot))