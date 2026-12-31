import os
from datetime import datetime, timezone, timedelta

import discord
from discord import app_commands
from discord.ext import commands

JST = timezone(timedelta(hours=+9), 'JST')


def get_report_channel_id() -> int:
    # REPORT_CHANNEL_ID が未設定の場合は MOD_CHANNEL_ID を使用
    channel_id_str = os.getenv("REPORT_CHANNEL_ID") or os.getenv("MOD_CHANNEL_ID")
    return int(channel_id_str)


# 通報フォーム（モーダル）
class ReportModal(discord.ui.Modal, title="問題・トラブルの通報"):
    category = discord.ui.TextInput(
        label="問題の種類",
        placeholder="例：暴言・荒らし、ルール違反、トラブル、その他",
        required=True,
        max_length=100,
    )
    target = discord.ui.TextInput(
        label="対象者・発生場所（任意）",
        placeholder="例：〇〇さん / #雑談チャンネル など",
        required=False,
        max_length=100,
    )
    details = discord.ui.TextInput(
        label="詳細・経緯",
        style=discord.TextStyle.paragraph,
        placeholder="いつ・どのような問題があったか、具体的にご記入ください。",
        required=True,
        max_length=1000,
    )

    async def on_submit(self, interaction: discord.Interaction):
        report_channel = interaction.client.get_channel(get_report_channel_id())
        if report_channel is None:
            await interaction.response.send_message(
                "エラー：通報の転送先チャンネルが見つかりません。管理者に連絡してください。",
                ephemeral=True,
            )
            return

        now = datetime.now(JST)
        embed = discord.Embed(
            title="🚨 問題通報のお知らせ",
            color=discord.Color.red(),
            timestamp=now,
        )
        embed.set_author(
            name=interaction.user.display_name,
            icon_url=interaction.user.display_avatar.url,
        )
        embed.add_field(name="通報者", value=interaction.user.mention, inline=True)
        embed.add_field(name="問題の種類", value=self.category.value, inline=True)
        embed.add_field(
            name="対象者・発生場所",
            value=self.target.value if self.target.value else "指定なし",
            inline=False,
        )
        embed.add_field(name="詳細・経緯", value=self.details.value, inline=False)
        embed.set_footer(text=f"Reporter User ID: {interaction.user.id}")

        await report_channel.send(embed=embed)
        await interaction.response.send_message(
            "通報を受け付けました。モデレーターが確認のうえ対応いたします。\n"
            "※この内容が他のメンバーに公開されることはありません。",
            ephemeral=True,
        )


# 通報 常設ボタン（View）
class ReportButtonView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="問題を報告・通報する",
        style=discord.ButtonStyle.danger,
        emoji="🚨",
        custom_id="persistent_view:report_submit_button",
    )
    async def report_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await interaction.response.send_modal(ReportModal())


# Cog本体
class ReportCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="setup_report", description="問題・トラブルの通報ボタンを設置します"
    )
    @app_commands.default_permissions(administrator=True)
    async def setup_report(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="🚨 問題・トラブル 通報窓口",
            description=(
                "サーバー内でのルール違反やトラブル、困りごとがあれば下のボタンからご報告ください。\n"
                "※通報内容はモデレーターのみに共有され、他のメンバーには一切見えません。"
            ),
            color=discord.Color.red(),
        )
        await interaction.channel.send(embed=embed, view=ReportButtonView())
        await interaction.response.send_message("通報ボタンを設置しました。", ephemeral=True)


async def setup(bot: commands.Bot):
    bot.add_view(ReportButtonView())
    await bot.add_cog(ReportCog(bot))
