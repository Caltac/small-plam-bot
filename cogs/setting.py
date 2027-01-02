from dataclasses import dataclass
import logging
import math
from typing import Callable, Optional

import discord
from discord import app_commands
from discord.ext import commands

from cogs.absence import AbsenceButtonView, build_absence_panel_embed
from cogs.report import ReportButtonView, build_report_panel_embed
from guild_config import (
    get_guild_config,
    reset_guild_config,
    reset_setting_permissions,
    update_guild_config,
)
from message.message_loader import get_message
from utils.discord_helpers import (
    check_missing_permissions,
    post_panel_message,
    resolve_guild_channel,
)
from utils.error_handlers import (
    SafeView,
    describe_discord_error,
    safe_edit_interaction_message,
    send_ephemeral,
)
from utils.security_helpers import deploy_cooldown

logger = logging.getLogger("bot.setting")

# 既存テストとの互換エイリアス
_check_missing_permissions = check_missing_permissions

DEPLOY_COOLDOWN_SCOPE = "setting:deploy"


@dataclass(frozen=True)
class _PanelSpec:
    label: str
    emoji: str
    short_label: str
    section: str
    button_channel_key: str
    mod_channel_key: str
    panel_channel_key: str
    panel_message_key: str
    button_select_placeholder: str
    mod_select_placeholder: str
    embed_factory: Callable[[], discord.Embed]
    view_factory: Callable[[], discord.ui.View]


_PANEL_SPECS: dict[str, _PanelSpec] = {
    "absence": _PanelSpec(
        label="参加・欠席申請",
        emoji="📝",
        short_label="申請",
        section="absence",
        button_channel_key="absence_button_channel_id",
        mod_channel_key="absence_mod_channel_id",
        panel_channel_key="absence_panel_channel_id",
        panel_message_key="absence_panel_message_id",
        button_select_placeholder="① 参加申請：ボタンを設置するチャンネルを選択",
        mod_select_placeholder="② 参加申請：転送先（運営）チャンネルを選択",
        embed_factory=build_absence_panel_embed,
        view_factory=AbsenceButtonView,
    ),
    "report": _PanelSpec(
        label="通報・トラブル報告",
        emoji="🚨",
        short_label="通報",
        section="report",
        button_channel_key="report_button_channel_id",
        mod_channel_key="report_mod_channel_id",
        panel_channel_key="report_panel_channel_id",
        panel_message_key="report_panel_message_id",
        button_select_placeholder="③ 通報・報告：ボタンを設置するチャンネルを選択",
        mod_select_placeholder="④ 通報・報告：転送先（運営）チャンネルを選択",
        embed_factory=build_report_panel_embed,
        view_factory=ReportButtonView,
    ),
}


class SettingPermissionError(app_commands.CheckFailure):
    """管理者でも許可ロール・ユーザーでもないメンバーが /setting を実行した際の例外。"""


def _audit_setting_change(
    interaction: discord.Interaction,
    action: str,
    detail: str,
) -> None:
    """設定変更・設置・リセット操作の監査ログを記録する。"""
    guild_id = interaction.guild.id if interaction.guild is not None else None
    logger.info(
        "[AUDIT] guild=%s user=%s (%s) action=%s %s",
        guild_id,
        interaction.user.id,
        getattr(interaction.user, "name", "unknown"),
        action,
        detail,
    )


def _is_guild_admin(guild: discord.Guild, user: discord.abc.User) -> bool:
    """サーバーオーナーまたは管理者権限を持つメンバーなら True。"""
    if not isinstance(user, discord.Member):
        return False
    if guild.owner_id is not None and user.id == guild.owner_id:
        return True
    return bool(user.guild_permissions.administrator)


def can_manage_setting(guild: discord.Guild, user: discord.abc.User) -> bool:
    """/setting パネルの操作権限を持つか判定する（管理者は常に許可）。"""
    if not isinstance(user, discord.Member):
        return False
    if _is_guild_admin(guild, user):
        return True

    cfg = get_guild_config(guild.id)
    allowed_users = set(cfg.get("setting_allowed_user_ids") or [])
    if user.id in allowed_users:
        return True

    allowed_roles = set(cfg.get("setting_allowed_role_ids") or [])
    if allowed_roles:
        user_role_ids = {role.id for role in getattr(user, "roles", [])}
        if user_role_ids & allowed_roles:
            return True

    return False


async def check_setting_access(interaction: discord.Interaction) -> bool:
    if interaction.guild is not None and can_manage_setting(interaction.guild, interaction.user):
        return True
    raise SettingPermissionError(get_message("common", "setting_permission_error"))


def _format_channel(guild: discord.Guild, channel_id: Optional[int]) -> str:
    if not channel_id:
        return "未設定"
    ch = guild.get_channel_or_thread(channel_id)
    return ch.mention if ch else f"ID: `{channel_id}`（未取得・削除済みの可能性）"


def _format_roles(guild: discord.Guild, role_ids: list[int]) -> str:
    if not role_ids:
        return "なし（管理者のみ）"
    parts: list[str] = []
    for rid in role_ids:
        role = guild.get_role(rid)
        parts.append(role.mention if role is not None else f"ID: `{rid}`（削除済みの可能性）")
    return ", ".join(parts)


def _format_users(user_ids: list[int]) -> str:
    if not user_ids:
        return "なし（管理者のみ）"
    return ", ".join(f"<@{uid}>" for uid in user_ids)


def _build_setting_embed(
    guild: discord.Guild,
    status_note: Optional[str] = None,
) -> discord.Embed:
    cfg = get_guild_config(guild.id)

    warnings: list[str] = []
    for spec in _PANEL_SPECS.values():
        for suffix, key in (
            ("ボタン設置先", spec.button_channel_key),
            ("転送先", spec.mod_channel_key),
        ):
            ch_id = cfg.get(key)
            if not ch_id:
                continue
            ch = guild.get_channel(ch_id)
            if ch is not None:
                missing = check_missing_permissions(guild, ch)
                if missing:
                    warnings.append(
                        f"- {spec.short_label}{suffix} ({ch.mention}): {', '.join(missing)} が不足"
                    )

    embed = discord.Embed(
        title=get_message("setting", "panel_title", guild_name=guild.name),
        description=get_message("setting", "panel_description"),
        color=discord.Color.orange() if warnings else discord.Color.blurple(),
    )

    for spec in _PANEL_SPECS.values():
        status = "設置済み" if cfg.get(spec.panel_message_key) else "未設置"
        embed.add_field(
            name=f"{spec.emoji} {spec.label}",
            value=(
                f"・ボタン設置先: {_format_channel(guild, cfg.get(spec.button_channel_key))}\n"
                f"・転送先（運営）: {_format_channel(guild, cfg.get(spec.mod_channel_key))}\n"
                f"・現在の状態: {status}"
            ),
            inline=False,
        )

    embed.add_field(
        name="🔐 /setting 操作許可（管理者は常に許可）",
        value=(
            f"・許可ロール: {_format_roles(guild, cfg.get('setting_allowed_role_ids', []))}\n"
            f"・許可ユーザー: {_format_users(cfg.get('setting_allowed_user_ids', []))}"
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


def _build_permission_embed(
    guild: discord.Guild,
    status_note: Optional[str] = None,
) -> discord.Embed:
    cfg = get_guild_config(guild.id)
    embed = discord.Embed(
        title=get_message("setting", "permission_panel_title", guild_name=guild.name),
        description=get_message("setting", "permission_panel_description"),
        color=discord.Color.blurple(),
    )
    embed.add_field(
        name="許可ロール",
        value=_format_roles(guild, cfg.get("setting_allowed_role_ids", [])),
        inline=False,
    )
    embed.add_field(
        name="許可ユーザー",
        value=_format_users(cfg.get("setting_allowed_user_ids", [])),
        inline=False,
    )
    if status_note:
        embed.add_field(name="処理結果", value=status_note, inline=False)
    return embed


async def _render_setting_panel(
    interaction: discord.Interaction,
    status_note: Optional[str] = None,
    *,
    deferred: bool = False,
) -> None:
    assert interaction.guild is not None
    await safe_edit_interaction_message(
        interaction,
        embed=_build_setting_embed(interaction.guild, status_note=status_note),
        view=SettingPanelView(interaction.guild),
        deferred=deferred,
    )


async def _render_permission_panel(
    interaction: discord.Interaction,
    status_note: Optional[str] = None,
    *,
    deferred: bool = False,
) -> None:
    assert interaction.guild is not None
    await safe_edit_interaction_message(
        interaction,
        embed=_build_permission_embed(interaction.guild, status_note=status_note),
        view=PermissionSettingView(interaction.guild),
        deferred=deferred,
    )


async def _delete_previous_panel(
    guild: discord.Guild,
    old_channel_id: Optional[int],
    old_message_id: Optional[int],
) -> None:
    """以前設置したボタンメッセージが残っていれば削除を試みる。"""
    if not old_channel_id or not old_message_id:
        return
    old_ch = await resolve_guild_channel(guild, old_channel_id)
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
    spec = _PANEL_SPECS[kind]
    cfg = get_guild_config(guild.id)

    target_id = cfg.get(spec.button_channel_key)
    if not target_id:
        return False, f"❌ {spec.label}: ボタン設置先チャンネルが未選択です。"

    target = await resolve_guild_channel(guild, target_id)
    if target is None or not isinstance(target, (discord.TextChannel, discord.ForumChannel)):
        return False, f"❌ {spec.label}: 設置先チャンネルが見つからないか、アクセス権限がありません。"

    missing = check_missing_permissions(guild, target)
    if missing:
        return (
            False,
            f"❌ {spec.label} ({target.mention}): Botに {', '.join(missing)} の権限がありません。",
        )

    # 旧パネルがあれば削除してから新しく設置（引っ越し対応）
    await _delete_previous_panel(
        guild,
        cfg.get(spec.panel_channel_key),
        cfg.get(spec.panel_message_key),
    )

    try:
        posted_channel_id, posted_message_id, destination = await post_panel_message(
            target,
            embed=spec.embed_factory(),
            view=spec.view_factory(),
            forum_title=get_message(spec.section, "forum_thread_title"),
        )
    except (discord.Forbidden, discord.HTTPException) as exc:
        return False, f"❌ {spec.label} ({target.mention}): {describe_discord_error(exc)}"

    update_guild_config(
        guild.id,
        **{
            spec.panel_channel_key: posted_channel_id,
            spec.panel_message_key: posted_message_id,
        },
    )
    return True, f"✅ {spec.label}: {destination} に設置しました。"


async def _refresh_deployed_panel(guild: discord.Guild, kind: str) -> str:
    """設置済みの窓口メッセージを削除せず、message.json の最新文言で上書き更新する。"""
    spec = _PANEL_SPECS[kind]
    cfg = get_guild_config(guild.id)

    ch_id = cfg.get(spec.panel_channel_key)
    msg_id = cfg.get(spec.panel_message_key)
    if not ch_id or not msg_id:
        return f"➖ {spec.label}: 未設置のためスキップ"

    ch = await resolve_guild_channel(guild, ch_id)
    if not isinstance(ch, (discord.TextChannel, discord.Thread)):
        return f"❌ {spec.label}: 設置先チャンネルが見つかりません"

    try:
        msg = await ch.fetch_message(msg_id)
        await msg.edit(embed=spec.embed_factory(), view=spec.view_factory())
        return f"🔄 {spec.label}: 文言を更新しました"
    except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
        return f"❌ {spec.label}: {describe_discord_error(exc)}"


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
        _audit_setting_change(interaction, "update_channel", f"key={self.config_key} channel_id={selected_id}")
        selected_ch = interaction.guild.get_channel(selected_id)
        mention = selected_ch.mention if selected_ch else f"`{selected_id}`"
        await _render_setting_panel(
            interaction,
            status_note=f"設定を保存しました（選択: {mention}）。下のボタンから窓口を設置できます。",
        )


class _AllowedRolesSelect(discord.ui.RoleSelect):
    def __init__(self, *, guild: discord.Guild, row: int) -> None:
        cfg = get_guild_config(guild.id)
        saved_ids: list[int] = cfg.get("setting_allowed_role_ids", [])
        default_values = [
            discord.SelectDefaultValue(id=rid, type=discord.SelectDefaultValueType.role)
            for rid in saved_ids
            if guild.get_role(rid) is not None
        ][:25]

        super().__init__(
            placeholder="① /setting を操作できるロールを選択（複数可・全解除で空）",
            min_values=0,
            max_values=25,
            default_values=default_values,
            row=row,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        selected_ids = [role.id for role in self.values]
        update_guild_config(interaction.guild.id, setting_allowed_role_ids=selected_ids)
        _audit_setting_change(interaction, "update_allowed_roles", f"role_ids={selected_ids}")
        note = (
            f"許可ロールを更新しました（{len(selected_ids)} 件）。"
            if selected_ids
            else "許可ロールをすべて解除しました（管理者のみ操作可）。"
        )
        await _render_permission_panel(interaction, status_note=note)


class _AllowedUsersSelect(discord.ui.UserSelect):
    def __init__(self, *, guild: discord.Guild, row: int) -> None:
        cfg = get_guild_config(guild.id)
        saved_ids: list[int] = cfg.get("setting_allowed_user_ids", [])
        default_values = [
            discord.SelectDefaultValue(id=uid, type=discord.SelectDefaultValueType.user)
            for uid in saved_ids
        ][:25]

        super().__init__(
            placeholder="② /setting を操作できるユーザーを選択（複数可・全解除で空）",
            min_values=0,
            max_values=25,
            default_values=default_values,
            row=row,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        selected_ids = [user.id for user in self.values if not getattr(user, "bot", False)]
        skipped_bots = len(self.values) - len(selected_ids)
        update_guild_config(interaction.guild.id, setting_allowed_user_ids=selected_ids)
        _audit_setting_change(interaction, "update_allowed_users", f"user_ids={selected_ids}")

        note = (
            f"許可ユーザーを更新しました（{len(selected_ids)} 名）。"
            if selected_ids
            else "許可ユーザーをすべて解除しました。"
        )
        if skipped_bots:
            note += f"（※Botアカウント {skipped_bots} 件は除外しました）"
        await _render_permission_panel(interaction, status_note=note)


class SettingPanelView(SafeView):
    """ページ1: チャンネル設定・窓口設置パネル（管理者および許可ロール・ユーザーが操作可）。"""

    def __init__(self, guild: discord.Guild) -> None:
        super().__init__(timeout=600)

        for idx, spec in enumerate(_PANEL_SPECS.values()):
            self.add_item(
                _ChannelConfigSelect(
                    guild=guild,
                    config_key=spec.button_channel_key,
                    placeholder=spec.button_select_placeholder,
                    channel_types=[discord.ChannelType.text, discord.ChannelType.forum],
                    row=idx * 2,
                )
            )
            self.add_item(
                _ChannelConfigSelect(
                    guild=guild,
                    config_key=spec.mod_channel_key,
                    placeholder=spec.mod_select_placeholder,
                    channel_types=[discord.ChannelType.text],
                    row=idx * 2 + 1,
                )
            )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None or not can_manage_setting(interaction.guild, interaction.user):
            await send_ephemeral(interaction, get_message("common", "setting_permission_error"))
            return False
        return True

    async def _check_deploy_cooldown(self, interaction: discord.Interaction) -> bool:
        assert interaction.guild is not None
        remaining = deploy_cooldown.check_remaining(
            DEPLOY_COOLDOWN_SCOPE,
            interaction.guild.id,
            interaction.user.id,
        )
        if remaining > 0:
            await send_ephemeral(
                interaction,
                get_message("common", "cooldown_error", seconds=math.ceil(remaining)),
            )
            return False
        return True

    async def _handle_deploy(
        self,
        interaction: discord.Interaction,
        kinds: tuple[str, ...],
    ) -> None:
        assert interaction.guild is not None
        if not await self._check_deploy_cooldown(interaction):
            return
        deploy_cooldown.record(DEPLOY_COOLDOWN_SCOPE, interaction.guild.id, interaction.user.id)
        await interaction.response.defer()
        messages = [(await _deploy_panel(interaction.guild, kind))[1] for kind in kinds]
        _audit_setting_change(interaction, "deploy_panel", f"kinds={list(kinds)}")
        await _render_setting_panel(interaction, status_note="\n".join(messages), deferred=True)

    @discord.ui.button(label="申請ボタンを設置", style=discord.ButtonStyle.success, row=4)
    async def deploy_absence(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._handle_deploy(interaction, ("absence",))

    @discord.ui.button(label="通報ボタンを設置", style=discord.ButtonStyle.danger, row=4)
    async def deploy_report(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._handle_deploy(interaction, ("report",))

    @discord.ui.button(label="両方まとめて設置", style=discord.ButtonStyle.primary, row=4)
    async def deploy_both(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._handle_deploy(interaction, tuple(_PANEL_SPECS.keys()))

    @discord.ui.button(label="文言を更新", style=discord.ButtonStyle.secondary, row=4)
    async def refresh_texts(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        if not await self._check_deploy_cooldown(interaction):
            return
        deploy_cooldown.record(DEPLOY_COOLDOWN_SCOPE, interaction.guild.id, interaction.user.id)
        await interaction.response.defer()
        messages = [
            await _refresh_deployed_panel(interaction.guild, kind)
            for kind in _PANEL_SPECS
        ]
        _audit_setting_change(interaction, "refresh_panel_texts", "kinds=['absence', 'report']")
        await _render_setting_panel(interaction, status_note="\n".join(messages), deferred=True)

    @discord.ui.button(label="権限・管理へ ▶", style=discord.ButtonStyle.secondary, row=4)
    async def open_permissions(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        if not _is_guild_admin(interaction.guild, interaction.user):
            await send_ephemeral(interaction, get_message("common", "admin_only_error"))
            return
        await _render_permission_panel(interaction)


class PermissionSettingView(SafeView):
    """ページ2: /setting の操作許可ロール・ユーザーおよび設定リセット（管理者専用）。"""

    def __init__(self, guild: discord.Guild) -> None:
        super().__init__(timeout=600)
        self.add_item(_AllowedRolesSelect(guild=guild, row=0))
        self.add_item(_AllowedUsersSelect(guild=guild, row=1))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None or not _is_guild_admin(interaction.guild, interaction.user):
            await send_ephemeral(interaction, get_message("common", "admin_only_error"))
            return False
        return True

    @discord.ui.button(label="◀ チャンネル設定へ", style=discord.ButtonStyle.primary, row=2)
    async def back_to_channels(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await _render_setting_panel(interaction)

    @discord.ui.button(label="権限設定をクリア", style=discord.ButtonStyle.secondary, row=2)
    async def clear_permissions(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        reset_setting_permissions(interaction.guild.id)
        _audit_setting_change(interaction, "clear_setting_permissions", "")
        await _render_permission_panel(
            interaction,
            status_note="許可ロール・許可ユーザーを初期化しました（管理者のみ操作可）。",
        )

    @discord.ui.button(label="全設定リセット", style=discord.ButtonStyle.danger, row=2)
    async def reset_all(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        assert interaction.guild is not None
        reset_guild_config(interaction.guild.id)
        _audit_setting_change(interaction, "reset_guild_config", "")
        await _render_permission_panel(
            interaction,
            status_note="このサーバーの全設定（チャンネル・操作権限）を初期化しました。（設置済みメッセージは残ります）",
        )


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
        description="フォームボタンの設置先・転送先チャンネルや操作権限を設定します",
    )
    @app_commands.guild_only()
    @app_commands.check(check_setting_access)
    async def open_setting_panel(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        embed = _build_setting_embed(interaction.guild)
        view = SettingPanelView(interaction.guild)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SettingCog(bot))