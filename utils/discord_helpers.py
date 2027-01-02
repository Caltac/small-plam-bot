from collections.abc import Sequence
import math
from typing import Optional

import discord

from guild_config import get_guild_config
from message.message_loader import get_message
from utils.error_handlers import describe_discord_error, send_ephemeral
from utils.security_helpers import form_cooldown


async def resolve_guild_channel(
    guild: discord.Guild,
    channel_id: Optional[int],
) -> Optional[discord.abc.GuildChannel | discord.Thread]:
    """キャッシュ優先でチャンネルまたはスレッドを取得し、無ければ API から取得する。"""
    if not channel_id:
        return None
    channel = guild.get_channel_or_thread(channel_id)
    if channel is not None:
        return channel
    try:
        return await guild.fetch_channel(channel_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None


async def resolve_sendable_channel(
    guild: discord.Guild,
    channel_id: Optional[int],
) -> Optional[discord.TextChannel | discord.Thread]:
    """メッセージ送信可能な TextChannel または Thread のみを解決して返す。"""
    channel = await resolve_guild_channel(guild, channel_id)
    if isinstance(channel, (discord.TextChannel, discord.Thread)):
        return channel
    return None


def check_missing_permissions(
    guild: discord.Guild,
    channel: discord.abc.GuildChannel,
) -> list[str]:
    """Botに不足しているチャンネル権限（Text / Forum 差分対応）を返す。"""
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


async def post_panel_message(
    target: discord.TextChannel | discord.ForumChannel,
    *,
    embed: discord.Embed,
    view: discord.ui.View,
    forum_title: str,
) -> tuple[int, int, str]:
    """TextChannel または ForumChannel へパネルを投稿し、(channel_id, message_id, mention) を返す。"""
    if isinstance(target, discord.ForumChannel):
        kwargs: dict[str, object] = {
            "name": forum_title,
            "embed": embed,
            "view": view,
        }
        if target.flags.require_tag and target.available_tags:
            kwargs["applied_tags"] = [target.available_tags[0]]
        created = await target.create_thread(**kwargs)  # type: ignore[arg-type]
        return created.thread.id, created.message.id, created.thread.mention

    msg = await target.send(embed=embed, view=view)
    return target.id, msg.id, target.mention


def build_submission_embed(
    *,
    title: str,
    color: discord.Color,
    user: discord.abc.User,
    fields: Sequence[tuple[str, str]],
) -> discord.Embed:
    """運営チャンネル転送用の申請・報告Embedを組み立てる（各フィールド1024文字上限を保証）。"""
    embed = discord.Embed(
        title=title[:256],
        color=color,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_author(
        name=f"{user.display_name} ({user.name})",
        icon_url=user.display_avatar.url,
    )
    for name, value in fields:
        safe_value = value if len(value) <= 1024 else value[:1023] + "…"
        embed.add_field(name=name[:256], value=safe_value, inline=False)
    return embed


async def forward_submission_to_mod_channel(
    *,
    interaction: discord.Interaction,
    mod_channel_keys: Sequence[str],
    embed: discord.Embed,
    success_message: str,
    cooldown_scope: Optional[str] = None,
) -> bool:
    """設定済みの運営チャンネルへEmbedを転送し、本人限定（ephemeral）で結果を返信する。"""
    if interaction.guild is None:
        await send_ephemeral(interaction, get_message("common", "guild_only_error"))
        return False

    if cooldown_scope is not None:
        remaining = form_cooldown.check_remaining(
            cooldown_scope,
            interaction.guild.id,
            interaction.user.id,
        )
        if remaining > 0:
            await send_ephemeral(
                interaction,
                get_message("common", "cooldown_error", seconds=math.ceil(remaining)),
            )
            return False

    cfg = get_guild_config(interaction.guild.id)
    channel_id = next((cfg.get(key) for key in mod_channel_keys if cfg.get(key)), None)
    mod_channel = await resolve_sendable_channel(interaction.guild, channel_id)

    if mod_channel is None:
        await send_ephemeral(interaction, get_message("common", "mod_channel_unconfigured"))
        return False

    try:
        await mod_channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.Forbidden:
        await send_ephemeral(interaction, get_message("common", "mod_channel_forbidden"))
        return False
    except discord.HTTPException as exc:
        await send_ephemeral(interaction, describe_discord_error(exc))
        return False

    if cooldown_scope is not None:
        form_cooldown.record(
            cooldown_scope,
            interaction.guild.id,
            interaction.user.id,
        )

    await send_ephemeral(interaction, success_message)
    return True