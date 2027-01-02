import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from cogs.absence import AbsenceButtonView, build_absence_panel_embed
from cogs.report import ReportButtonView, build_report_panel_embed
from guild_config import get_guild_config, reset_guild_config, update_guild_config
from message.message_loader import get_message

logger = logging.getLogger("bot.setting")


async def _resolve_guild_channel(
    guild: discord.Guild,
    channel_id: Optional[int],
) -> Optional[discord.abc.GuildChannel | discord.Thread]:
    if not channel_id:
        return None
    ch = guild.get_channel_or_thread(channel_id)
    if ch is not None:
        return ch
    try:
        return await guild.fetch_channel(channel_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None


def _check_missing_permissions(
    guild: discord.Guild,
    channel: discord.abc.GuildChannel,
) -> list[str]:
    me = guild.me
    if me is None:
        return []
    perms = channel.permissions_for(me)
    missing: list[str] = []
    if not perms.view_channel:
        missing.append("チャンネルを見る")
    if isinstance(channel, discord.ForumChannel):
        if not perms.send_messages_in_threads:
            missing.append("スレッドでメッセージを送信")
    else:
        if not perms.send_messages:
            missing.append("メッセージを送信")
    if not perms.embed_links:
        missing.append("埋め込みリンク")
    return missing


def _format_channel(guild: discord.Guild, channel_id: Optional[int]) -> str:
    if not channel_id:
        return "未設定"
    ch = guild.get_channel_or_thread(channel_id)
    return ch.mention if ch else f"ID: `{channel_id}`（未取得・削除済みの可能性）"


def _build_setting_embed(
    guild: discord.Guild,
    status_note: Optional[str] = None,
) -> discord.Embed:
    cfg = get_guild_config(guild.id)

    warnings: list[str] = []
    check_targets = [
        ("申請ボタン設置先", cfg.get("absence_button_channel_id")),
        ("申請転送先", cfg.get("absence_mod_channel_id")),
        ("通報ボタン設置先", cfg.get("report_button_channel_id")),
        ("通報転送先", cfg.get("report_mod_channel_id")),
    ]
    for label, ch_id in check_targets:
        if not ch_id:
            continue
        ch = guild.get_channel(ch_id)
        if ch is not None:
            missing = _check_missing_permissions(guild, ch)
            if missing:
                warnings.append(f"- {label} ({ch.mention}): {', '.join(missing)} が不足")

    embed = discord.Embed(
        title=get_message("setting", "panel_title", guild_name=guild.name),
        description=get_message("setting", "panel_description"),
        color=discord.Color.orange() if warnings else discord.Color.blurple(),
    )

    absence_status = "設置済み" if cfg.get("absence_panel_message_id") else "未設置"
    report_status = "設置済み" if cfg.get("report_panel_message_id") else "未設置"

    embed.add_field(
        name="📝 参加・欠席申請",
        value=(
            f"・ボタン設置先: {_format_channel(guild, cfg.get('absence_button_channel_id'))}\n"
            f"・転送先（運営）: {_format_channel(guild, cfg.get('absence_mod_channel_id'))}\n"
            f"・現在の状態: {absence_status}"
        ),
        inline=False,
    )
    embed.add_field(
        name="🚨 通報・トラブル報告",
        value=(
            f"・ボタン設置先: {_format_channel(guild, cfg.get('report_button_channel_id'))}\n"
            f"・転送先（運営）: {_format_channel(guild, cfg.get('report_mod_channel_id'))}\n"
            f"・現在の状態: {report_status}"
        ),
        inline=False,
    )

    if warnings:
        embed.add_field(
            name="⚠️ Botの権限が不足しているチャンネル",
            value="\n".join(warnings),
            inline=False,
        )

    if status_note:
        embed.add_field(name="処理結果", value=status_note, inline=False)

    return embed


async def _delete_previous_panel(
    guild: discord.Guild,
    old_channel_id: Optional[int],
    old_message_id: Optional[int],
) -> None:
    """以前設置したボタンメッセージが残っていれば削除を試みる。"""
    if not old_channel_id or not old_message_id:
        return
    old_ch = await _resolve_guild_channel(guild, old_channel_id)
    if not isinstance(old_ch, (discord.TextChannel, discord.Thread)):
        return
    try:
        old_msg = await old_ch.fetch_message(old_message_id)
        await old_msg.delete()
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass


async def _deploy_panel(
    guild: discord.Guild,
    kind: str,
) -> tuple[bool, str]:
    """kind ('absence' または 'report') のボタンメッセージを保存先チャンネルへ設置する。"""
    cfg = get_guild_config(guild.id)

    if kind == "absence":
        label = "参加・欠席申請"
        target_id = cfg.get("absence_button_channel_id")
        old_ch_id = cfg.get("absence_panel_channel_id")
        old_msg_id = cfg.get("absence_panel_message_id")
        embed = build_absence_panel_embed()
        view: discord.ui.View = AbsenceButtonView()
        forum_title = get_message("absence", "forum_thread_title")
        panel_ch_key = "absence_panel_channel_id"
        panel_msg_key = "absence_panel_message_id"
    else:
        label = "通報・トラブル報告"
        target_id = cfg.get("report_button_channel_id")
        old_ch_id = cfg.get("report_panel_channel_id")
        old_msg_id = cfg.get("report_panel_message_id")
        embed = build_report_panel_embed()
        view = ReportButtonView()
        forum_title = get_message("report", "forum_thread_title")
        panel_ch_key = "report_panel_channel_id"
        panel_msg_key = "report_panel_message_id"

    if not target_id:
        return False, f"❌ {label}: ボタン設置先チャンネルが未選択です。"

    target = await _resolve_guild_channel(guild, target_id)
    if target is None or not isinstance(target, (discord.TextChannel, discord.ForumChannel)):
        return False, f"❌ {label}: 設置先チャンネルが見つからないか、アクセス権限がありません。"

    missing = _check_missing_permissions(guild, target)
    if missing:
        return (
            False,
            f"❌ {label} ({target.mention}): Botに {', '.join(missing)} の権限がありません。",
        )

    # 旧パネルがあれば削除してから新しく設置（引っ越し対応）
    await _delete_previous_panel(guild, old_ch_id, old_msg_id)

    try:
        if isinstance(target, discord.ForumChannel):
            kwargs: dict[str, object] = {
                "name": forum_title,
                "embed": embed,
                "view": view,
            }
            if target.flags.require_tag and target.available_tags:
                kwargs["applied_tags"] = [target.available_tags[0]]
            created = await target.create_thread(**kwargs)  # type: ignore[arg-type]
            posted_channel_id = created.thread.id
            posted_message_id = created.message.id
            destination = created.thread.mention
        else:
            msg = await target.send(embed=embed, view=view)
            posted_channel_id = target.id
            posted_message_id = msg.id
            destination = target.mention
    except discord.Forbidden:
        return False, f"❌ {label} ({target.mention}): 権限不足で投稿できませんでした。"
    except discord.HTTPException as e:
        return False, f"❌ {label} ({target.mention}): 投稿エラー ({e.text})"

    update_guild_config(
        guild.id,
        **{
            panel_ch_key: posted_channel_id,
            panel_msg_key: posted_message_id,
        },
    )
    return True, f"✅ {label}: {destination} に設置しました。"


async def _refresh_deployed_panel(guild: discord.Guild, kind: str) -> str:
    """設置済みの窓口メッセージを削除せず、messages.json の最新文言で上書き更新する。"""
    cfg = get_guild_config(guild.id)

    if kind == "absence":
        label = "参加・欠席申請"
        ch_id = cfg.get("absence_panel_channel_id")
        msg_id = cfg.get("absence_panel_message_id")
        embed = build_absence_panel_embed()
        view: discord.ui.View = AbsenceButtonView()
    else:
        label = "通報・トラブル報告"
        ch_id = cfg.get("report_panel_channel_id")
        msg_id = cfg.get("report_panel_message_id")
        embed = build_report_panel_embed()
        view = ReportButtonView()

    if not ch_id or not msg_id:
        return f"➖ {label}: 未設置のためスキップ"

    ch = await _resolve_guild_channel(guild, ch_id)
    if not isinstance(ch, (discord.TextChannel, discord.Thread)):
        return f"❌ {label}: 設置先チャンネルが見つかりません"

    try:
        msg = await ch.fetch_message(msg_id)
        await msg.edit(embed=embed, view=view)
        return f"🔄 {label}: 文言を更新しました"
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return f"❌ {label}: メッセージの更新に失敗しました（再設置してください）"


class _ChannelConfigSelect(discord.ui.ChannelSelect):
    def __init__(
        self,
        *,
        guild: discord.Guild,
        config_key: str,
        placeholder: str,
        channel_types: list[discord.ChannelType],
        row: int,
    ) -> None:
        cfg = get_guild_config(guild.id)
        saved_id = cfg.get(config_key)
        default_values: list[discord.abc.GuildChannel] = []
        if saved_id:
            ch = guild.get_channel(saved_id)
            if ch is not None and ch.type in channel_types:
                default_values = [ch]

        super().__init__(
            placeholder=placeholder,
            channel_types=channel_types,
            min_values=1,
            max_values=1,
            default_values=default_values,
            row=row,
        )
        self.config_key = config_key

    async def callback(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        selected_id = self.values[0].id
        update_guild_config(interaction.guild.id, **{self.config_key: selected_id})
        selected_ch = interaction.guild.get_channel(selected_id)
        mention = selected_ch.mention if selected_ch else f"`{selected_id}`"

        new_view = SettingPanelView(interaction.guild)
        embed = _build_setting_embed(
            interaction.guild,
            status_note=f"設定を保存しました（選択: {mention}）。下のボタンから窓口を設置できます。",
        )
        await interaction.response.edit_message(embed=embed, view=new_view)


class SettingPanelView(discord.ui.View):
    """管理者のみが操作できる設定パネル（/setting で本人限定表示）。"""

    def __init__(self, guild: discord.Guild) -> None:
        super().__init__(timeout=600)

        self.add_item(
            _ChannelConfigSelect(
                guild=guild,
                config_key="absence_button_channel_id",
                placeholder="① 参加申請：ボタンを設置するチャンネルを選択",
                channel_types=[discord.ChannelType.text, discord.ChannelType.forum],
                row=0,
            )
        )
        self.add_item(
            _ChannelConfigSelect(
                guild=guild,
                config_key="absence_mod_channel_id",
                placeholder="② 参加申請：転送先（運営）チャンネルを選択",
                channel_types=[discord.ChannelType.text],
                row=1,
            )
        )
        self.add_item(
            _ChannelConfigSelect(
                guild=guild,
                config_key="report_button_channel_id",
                placeholder="③ 通報・報告：ボタンを設置するチャンネルを選択",
                channel_types=[discord.ChannelType.text, discord.ChannelType.forum],
                row=2,
            )
        )
        self.add_item(
            _ChannelConfigSelect(
                guild=guild,
                config_key="report_mod_channel_id",
                placeholder="④ 通報・報告：転送先（運営）チャンネルを選択",
                channel_types=[discord.ChannelType.text],
                row=3,
            )
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if (
            interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
            or not interaction.user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                get_message("common", "admin_only_error"),
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="申請ボタンを設置", style=discord.ButtonStyle.success, row=4)
    async def deploy_absence(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        await interaction.response.defer()
        _, message = await _deploy_panel(interaction.guild, "absence")
        new_view = SettingPanelView(interaction.guild)
        embed = _build_setting_embed(interaction.guild, status_note=message)
        await interaction.edit_original_response(embed=embed, view=new_view)

    @discord.ui.button(label="通報ボタンを設置", style=discord.ButtonStyle.danger, row=4)
    async def deploy_report(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        await interaction.response.defer()
        _, message = await _deploy_panel(interaction.guild, "report")
        new_view = SettingPanelView(interaction.guild)
        embed = _build_setting_embed(interaction.guild, status_note=message)
        await interaction.edit_original_response(embed=embed, view=new_view)

    @discord.ui.button(label="両方まとめて設置", style=discord.ButtonStyle.primary, row=4)
    async def deploy_both(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        await interaction.response.defer()
        _, msg_absence = await _deploy_panel(interaction.guild, "absence")
        _, msg_report = await _deploy_panel(interaction.guild, "report")
        new_view = SettingPanelView(interaction.guild)
        embed = _build_setting_embed(
            interaction.guild,
            status_note=f"{msg_absence}\n{msg_report}",
        )
        await interaction.edit_original_response(embed=embed, view=new_view)

    @discord.ui.button(label="文言を更新", style=discord.ButtonStyle.secondary, row=4)
    async def refresh_texts(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        await interaction.response.defer()
        msg_absence = await _refresh_deployed_panel(interaction.guild, "absence")
        msg_report = await _refresh_deployed_panel(interaction.guild, "report")
        new_view = SettingPanelView(interaction.guild)
        embed = _build_setting_embed(
            interaction.guild,
            status_note=f"{msg_absence}\n{msg_report}",
        )
        await interaction.edit_original_response(embed=embed, view=new_view)

    @discord.ui.button(label="設定リセット", style=discord.ButtonStyle.secondary, row=4)
    async def reset_all(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        reset_guild_config(interaction.guild.id)
        new_view = SettingPanelView(interaction.guild)
        embed = _build_setting_embed(
            interaction.guild,
            status_note="このサーバーの設定を初期化しました。（すでに設置済みのメッセージは残ります）",
        )
        await interaction.response.edit_message(embed=embed, view=new_view)


class SettingCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Bot導入時にサーバーオーナーへDMで初期設定手順を案内する（サーバー内には投稿しない）。"""
        owner = guild.owner
        if owner is None and guild.owner_id is not None:
            try:
                owner = await self.bot.fetch_user(guild.owner_id)
            except (discord.NotFound, discord.HTTPException):
                owner = None

        if owner is None:
            logger.warning(
                "サーバー参加 (%s / %s) 時にオーナーを取得できなかったためDM案内をスキップしました。",
                guild.name,
                guild.id,
            )
            return

        embed = discord.Embed(
            title=get_message("setting", "join_dm_title", guild_name=guild.name),
            description=get_message("setting", "join_dm_description"),
            color=discord.Color.blurple(),
        )
        embed.add_field(
            name=get_message("setting", "join_dm_steps_title"),
            value=get_message("setting", "join_dm_steps_body"),
            inline=False,
        )
        embed.add_field(
            name=get_message("setting", "join_dm_perms_title"),
            value=get_message("setting", "join_dm_perms_body"),
            inline=False,
        )

        try:
            await owner.send(embed=embed)
            logger.info("サーバーオーナー (%s) へ初期設定案内DMを送信しました。", owner.id)
        except (discord.Forbidden, discord.HTTPException):
            logger.warning(
                "サーバーオーナー (%s) のDMが閉じているため初期設定案内を送信できませんでした。サーバー内で /setting を実行してください。",
                owner.id,
            )

    @app_commands.command(
        name="setting",
        description="フォームボタンの設置先・転送先チャンネルを設定します（管理者専用）",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def open_setting_panel(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        embed = _build_setting_embed(interaction.guild)
        view = SettingPanelView(interaction.guild)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @open_setting_panel.error
    async def open_setting_panel_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message(
                get_message("common", "admin_only_error"),
                ephemeral=True,
            )
            return
        raise error


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SettingCog(bot))