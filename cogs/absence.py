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


def build_absence_panel_embed() -> discord.Embed:
    return discord.Embed(
        title="参加・欠席申請 提出窓口",
        description=(
            "下のボタンを押して申請フォームを入力・送信してください。\n"
            "送信内容は運営チャンネルのみに届き、他のメンバーには表示されません。"
        ),
        color=discord.Color.green(),
    )


class AbsenceModal(discord.ui.Modal, title="参加・欠席申請フォーム"):
    period = discord.ui.TextInput(
        label="共闘枠期間",
        placeholder="例：1/10〜1/15（未定の場合は「未定」など）",
        required=True,
        max_length=100,
    )
    notes = discord.ui.TextInput(
        label="備考・詳細",
        style=discord.TextStyle.paragraph,
        placeholder="連絡事項や補足があれば入力してください（任意）",
        required=False,
        max_length=1000,
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "サーバー内から送信してください。",
                ephemeral=True,
            )
            return

        cfg = get_guild_config(interaction.guild.id)
        mod_channel_id = cfg.get("absence_mod_channel_id")
        mod_channel = await _resolve_sendable_channel(interaction.guild, mod_channel_id)

        if mod_channel is None:
            await interaction.response.send_message(
                "転送先チャンネルが未設定、またはアクセスできません。管理者に `/setting` での設定を確認してもらってください。",
                ephemeral=True,
            )
            return

        user = interaction.user
        embed = discord.Embed(
            title="参加・欠席申請が届きました",
            color=discord.Color.green(),
            timestamp=discord.utils.utcnow(),
        )
        embed.set_author(
            name=f"{user.display_name} ({user.name})",
            icon_url=user.display_avatar.url,
        )
        embed.add_field(name="提出者", value=f"{user.mention} (`{user.id}`)", inline=False)
        embed.add_field(name="共闘枠期間", value=self.period.value, inline=False)
        embed.add_field(
            name="備考・詳細",
            value=self.notes.value.strip() if self.notes.value.strip() else "なし",
            inline=False,
        )

        try:
            await mod_channel.send(embed=embed)
        except discord.Forbidden:
            await interaction.response.send_message(
                "転送先チャンネルへの送信権限が不足しています。管理者にBotのチャンネル権限を確認してもらってください。",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "申請を受け付けました。運営チャンネルへ送信済みです。",
            ephemeral=True,
        )


class AbsenceButtonView(discord.ui.View):
    """権限チェックなし。ボタンが見えるメンバーなら誰でも入力フォームを開ける。"""

    def __init__(self) -> None:
        super().__init__(timeout=None)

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