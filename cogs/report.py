import math

import discord
from discord.ext import commands

from message.message_loader import get_message
from utils.discord_helpers import build_submission_embed, forward_submission_to_mod_channel
from utils.error_handlers import SafeModal, SafeView, send_ephemeral
from utils.security_helpers import form_cooldown, sanitize_submission_text

COOLDOWN_SCOPE = "form:report"


def build_report_panel_embed() -> discord.Embed:
    return discord.Embed(
        title=get_message("report", "panel_title"),
        description=get_message("report", "panel_description"),
        color=discord.Color.red(),
    )


class ReportModal(SafeModal):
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
            max_length=1000,
        )
        self.add_item(self.subject)
        self.add_item(self.details)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        user = interaction.user
        subject_text = sanitize_submission_text(self.subject.value, max_length=100, fallback="未入力")
        details_text = sanitize_submission_text(self.details.value, max_length=1000, fallback="未入力")
        embed = build_submission_embed(
            title=get_message("report", "mod_embed_title"),
            color=discord.Color.red(),
            user=user,
            fields=[
                (get_message("report", "mod_field_reporter"), f"{user.mention} (`{user.id}`)"),
                (get_message("report", "mod_field_subject"), subject_text),
                (get_message("report", "mod_field_details"), details_text),
            ],
        )
        await forward_submission_to_mod_channel(
            interaction=interaction,
            mod_channel_keys=("report_mod_channel_id", "absence_mod_channel_id"),
            embed=embed,
            success_message=get_message("report", "submit_success"),
            cooldown_scope=COOLDOWN_SCOPE,
        )


class ReportButtonView(SafeView):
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
        if interaction.guild is not None:
            remaining = form_cooldown.check_remaining(
                COOLDOWN_SCOPE,
                interaction.guild.id,
                interaction.user.id,
            )
            if remaining > 0:
                await send_ephemeral(
                    interaction,
                    get_message("common", "cooldown_error", seconds=math.ceil(remaining)),
                )
                return
        await interaction.response.send_modal(ReportModal())


class ReportCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_view(ReportButtonView())


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ReportCog(bot))