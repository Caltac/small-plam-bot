import os
from datetime import datetime, timezone, timedelta

import discord
from discord import app_commands
from discord.ext import commands

JST = timezone(timedelta(hours=+9), 'JST')


def get_mod_channel_id() -> int:
    return int(os.getenv("MOD_CHANNEL_ID"))


# 参加申請フォーム（モーダル）
class AbsenceModal(discord.ui.Modal, title="共闘枠参加先"):
    period = discord.ui.TextInput(
        label="共闘枠期間",
        placeholder="例：1/10〜1/15（未定の場合は「未定」など）",
        required=True,
        max_length=100,
    )
    reason = discord.ui.TextInput(
        label="備考・連絡事項（任意）",
        style=discord.TextStyle.paragraph,
        placeholder="例：期間延長の可能性あり",
        required=False,
        max_length=500,
    )

    async def on_submit(self, interaction: discord.Interaction):
        mod_channel = interaction.client.get_channel(get_mod_channel_id())
        if mod_channel is None:
            await interaction.response.send_message(
                "エラー：転送先チャンネルが見つかりません。管理者に連絡してください。",
                ephemeral=True,
            )
            return

        now = datetime.now(JST)
        embed = discord.Embed(
            title="共闘枠参加のお知らせ",
            color=discord.Color.blue(),
            timestamp=now,
        )
        embed.set_author(
            name=interaction.user.display_name,
            icon_url=interaction.user.display_avatar.url,
        )
        embed.add_field(name="提出者", value=interaction.user.mention, inline=True)
        embed.add_field(name="参加期間", value=self.period.value, inline=True)
        embed.add_field(
            name="備考・連絡事項",
            value=self.reason.value if self.reason.value else "なし",
            inline=False,
        )
        embed.set_footer(text=f"User ID: {interaction.user.id}")

        await mod_channel.send(embed=embed)
        await interaction.response.send_message(
            f"共闘枠参加申請を受け付けました。\n**参加期間:** {self.period.value}",
            ephemeral=True,
        )


# 参加申請 常設ボタン（View）
class AbsenceButtonView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="参加届を提出する",
        style=discord.ButtonStyle.primary,
        emoji="📝",
        custom_id="persistent_view:absence_submit_button",
    )
    async def submit_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await interaction.response.send_modal(AbsenceModal())


# Cog本体
class AbsenceCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="setup_absence", description="共闘枠参加申請の提出ボタンを設置します"
    )
    @app_commands.default_permissions(administrator=True)
    async def setup_absence(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="📝 参加申請 提出窓口",
            description=(
                "総力戦・大決戦共闘枠に参加する場合、下のボタンから届け出てください。\n"
                "※提出内容はモデレーターのみに共有され、他のメンバーには見えません。"
            ),
            color=discord.Color.green(),
        )
        await interaction.channel.send(embed=embed, view=AbsenceButtonView())
        await interaction.response.send_message("提出ボタンを設置しました。", ephemeral=True)


async def setup(bot: commands.Bot):
    bot.add_view(AbsenceButtonView())
    await bot.add_cog(AbsenceCog(bot))
