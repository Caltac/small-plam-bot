from typing import Optional

import discord
from discord.ext import commands

from guild_config import get_guild_config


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
        title="通報・トラブル報告窓口",
        description=(
            "下のボタンを押して報告フォームを入力・送信してください。\n"
            "送信内容は運営チャンネルのみに届き、他のメンバーには表示されません。"
        ),
        color=discord.Color.red(),
    )


class ReportModal(discord.ui.Modal, title="通報・トラブル報告フォーム"):
    subject = discord.ui.TextInput(
        label="件名・対象",
        placeholder="例：〇〇の件について / チャンネル内のトラブル報告",
        required=True,
        max_length=100,
    )
    details = discord.ui.TextInput(
        label="詳しい内容",
        style=discord.TextStyle.paragraph,
        placeholder="状況や日時など、分かる範囲で記入してください。",
        required=True,
        max_length=1500,
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "サーバー内から送信してください。",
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
                "転送先チャンネルが未設定、またはアクセスできません。管理者に `/setting` での設定を確認してもらってください。",
                ephemeral=True,
            )
            return

        user = interaction.user
        embed = discord.Embed(
            title="通報・トラブル報告が届きました",
            color=discord.Color.red(),
            timestamp=discord.utils.utcnow(),
        )
        embed.set_author(
            name=f"{user.display_name} ({user.name})",
            icon_url=user.display_avatar.url,
        )
        embed.add_field(name="報告者", value=f"{user.mention} (`{user.id}`)", inline=False)
        embed.add_field(name="件名・対象", value=self.subject.value, inline=False)
        embed.add_field(name="詳しい内容", value=self.details.value, inline=False)

        try:
            await report_channel.send(embed=embed)
        except discord.Forbidden:
            await interaction.response.send_message(
                "転送先チャンネルへの送信権限が不足しています。管理者にBotのチャンネル権限を確認してもらってください。",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "報告を受け付けました。運営チャンネルへ送信済みです。",
            ephemeral=True,
        )


class ReportButtonView(discord.ui.View):
    """権限チェックなし。ボタンが見えるメンバーなら誰でも入力フォームを開ける。"""

    def __init__(self) -> None:
        super().__init__(timeout=None)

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