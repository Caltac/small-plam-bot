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


def build_absence_panel_embed() -> discord.Embed:
    return discord.Embed(
        title=get_message("absence", "panel_title"),
        description=get_message("absence", "panel_description"),
        color=discord.Color.green(),
    )


class AbsenceModal(discord.ui.Modal):
    def __init__(self) -> None:
        super().__init__(title=get_message("absence", "modal_title"))
        self.period = discord.ui.TextInput(
            label=get_message("absence", "period_label"),
            placeholder=get_message("absence", "period_placeholder"),
            required=True,
            max_length=100,
        )
        self.notes = discord.ui.TextInput(
            label=get_message("absence", "notes_label"),
            style=discord.TextStyle.paragraph,
            placeholder=get_message("absence", "notes_placeholder"),
            required=False,
            max_length=1000,
        )
        self.add_item(self.period)
        self.add_item(self.notes)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                get_message("common", "guild_only_error"),
                ephemeral=True,
            )
            return

        cfg = get_guild_config(interaction.guild.id)
        mod_channel_id = cfg.get("absence_mod_channel_id")
        mod_channel = await _resolve_sendable_channel(interaction.guild, mod_channel_id)

        if mod_channel is None:
            await interaction.response.send_message(
                get_message("common", "mod_channel_unconfigured"),
                ephemeral=True,
            )
            return

        user = interaction.user
        embed = discord.Embed(
            title=get_message("absence", "mod_embed_title"),
            color=discord.Color.green(),
            timestamp=discord.utils.utcnow(),
        )
        embed.set_author(
            name=f"{user.display_name} ({user.name})",
            icon_url=user.display_avatar.url,
        )
        embed.add_field(
            name=get_message("absence", "mod_field_submitter"),
            value=f"{user.mention} (`{user.id}`)",
            inline=False,
        )
        embed.add_field(
            name=get_message("absence", "mod_field_period"),
            value=self.period.value,
            inline=False,
        )
        embed.add_field(
            name=get_message("absence", "mod_field_notes"),
            value=self.notes.value.strip() or get_message("absence", "notes_empty_fallback"),
            inline=False,
        )

        try:
            await mod_channel.send(embed=embed)
        except discord.Forbidden:
            await interaction.response.send_message(
                get_message("common", "mod_channel_forbidden"),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            get_message("absence", "submit_success"),
            ephemeral=True,
        )


class AbsenceButtonView(discord.ui.View):
    """権限チェックなし。ボタンが見えるメンバーなら誰でも入力フォームを開ける。"""

    def __init__(self) -> None:
        super().__init__(timeout=None)
        self.open_modal.label = get_message("absence", "button_label")
        emoji = get_message("absence", "button_emoji").strip()
        self.open_modal.emoji = emoji or None

    @discord.ui.button(
        label="申請フォームを開く",
        style=discord.ButtonStyle.success,
        emoji="📝",
        custom_id="persistent:absence_open_modal",
    )
    async def open_modal(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await interaction.response.send_modal(AbsenceModal())


class AbsenceCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        # Bot再起動後も既存ボタンがそのまま動作するよう永続ビューを登録
        self.bot.add_view(AbsenceButtonView())


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AbsenceCog(bot))