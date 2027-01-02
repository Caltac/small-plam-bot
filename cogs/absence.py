import math

import discord
from discord.ext import commands

from message.message_loader import get_message
from utils.discord_helpers import build_submission_embed, forward_submission_to_mod_channel
from utils.error_handlers import SafeModal, SafeView, send_ephemeral
from utils.security_helpers import form_cooldown, sanitize_submission_text

COOLDOWN_SCOPE = "form:absence"


def build_absence_panel_embed() -> discord.Embed:
    return discord.Embed(
        title=get_message("absence", "panel_title"),
        description=get_message("absence", "panel_description"),
        color=discord.Color.green(),
    )


class AbsenceModal(SafeModal):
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
        user = interaction.user
        period_text = sanitize_submission_text(self.period.value, max_length=100, fallback="未入力")
        notes_text = sanitize_submission_text(
            self.notes.value,
            max_length=1000,
            fallback=get_message("absence", "notes_empty_fallback"),
        )
        embed = build_submission_embed(
            title=get_message("absence", "mod_embed_title"),
            color=discord.Color.green(),
            user=user,
            fields=[
                (get_message("absence", "mod_field_submitter"), f"{user.mention} (`{user.id}`)"),
                (get_message("absence", "mod_field_period"), period_text),
                (get_message("absence", "mod_field_notes"), notes_text),
            ],
        )
        await forward_submission_to_mod_channel(
            interaction=interaction,
            mod_channel_keys=("absence_mod_channel_id",),
            embed=embed,
            success_message=get_message("absence", "submit_success"),
            cooldown_scope=COOLDOWN_SCOPE,
        )


class AbsenceButtonView(SafeView):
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
        await interaction.response.send_modal(AbsenceModal())


class AbsenceCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_view(AbsenceButtonView())


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AbsenceCog(bot))