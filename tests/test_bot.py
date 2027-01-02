import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

# tests/ 配下に置いてもプロジェクト直下に置いても import できるようにパスを調整
_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent if (_HERE.parent / "guild_config.py").exists() else _HERE
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import discord

import guild_config
import main as bot_main
import process_lock
from cogs import absence, reload as reload_cog, report, setting
from message import message_loader
from utils import bot_helpers, discord_helpers, error_handlers, security_helpers


def _make_forbidden(message: str = "Missing Permissions") -> discord.Forbidden:
    response = SimpleNamespace(status=403, reason="Forbidden")
    return discord.Forbidden(response, message)


def _make_not_found(message: str = "Unknown Resource") -> discord.NotFound:
    response = SimpleNamespace(status=404, reason="Not Found")
    return discord.NotFound(response, message)


def _make_permissions(
    *,
    view_channel: bool = True,
    send_messages: bool = True,
    send_messages_in_threads: bool = True,
    embed_links: bool = True,
) -> SimpleNamespace:
    return SimpleNamespace(
        view_channel=view_channel,
        send_messages=send_messages,
        send_messages_in_threads=send_messages_in_threads,
        embed_links=embed_links,
    )


def _make_text_channel(
    channel_id: int,
    name: str = "test-channel",
    perms: SimpleNamespace | None = None,
) -> MagicMock:
    ch = MagicMock(spec=discord.TextChannel)
    ch.id = channel_id
    ch.name = name
    ch.mention = f"<#{channel_id}>"
    ch.type = discord.ChannelType.text
    ch.permissions_for.return_value = perms or _make_permissions()
    posted_msg = MagicMock()
    posted_msg.id = channel_id * 10 + 1
    posted_msg.edit = AsyncMock()
    posted_msg.delete = AsyncMock()
    ch.send = AsyncMock(return_value=posted_msg)
    ch.fetch_message = AsyncMock(return_value=posted_msg)
    return ch


def _make_forum_channel(
    channel_id: int,
    name: str = "test-forum",
    perms: SimpleNamespace | None = None,
    require_tag: bool = False,
) -> MagicMock:
    ch = MagicMock(spec=discord.ForumChannel)
    ch.id = channel_id
    ch.name = name
    ch.mention = f"<#{channel_id}>"
    ch.type = discord.ChannelType.forum
    ch.permissions_for.return_value = perms or _make_permissions()
    ch.flags = SimpleNamespace(require_tag=require_tag)
    ch.available_tags = [SimpleNamespace(id=999, name="申請")] if require_tag else []

    created_thread = MagicMock()
    created_thread.id = channel_id * 100 + 1
    created_thread.mention = f"<#{created_thread.id}>"
    created_message = MagicMock()
    created_message.id = channel_id * 100 + 2
    ch.create_thread = AsyncMock(
        return_value=SimpleNamespace(thread=created_thread, message=created_message)
    )
    return ch


def _make_role(role_id: int, name: str = "運営") -> MagicMock:
    role = MagicMock(spec=discord.Role)
    role.id = role_id
    role.name = name
    role.mention = f"<@&{role_id}>"
    return role


def _make_guild(
    guild_id: int = 1000,
    channels: dict[int, MagicMock] | None = None,
    roles: dict[int, MagicMock] | None = None,
    owner_id: int | None = None,
) -> MagicMock:
    channels = channels or {}
    roles = roles or {}
    guild = MagicMock(spec=discord.Guild)
    guild.id = guild_id
    guild.name = "Test Guild"
    guild.owner_id = owner_id
    guild.me = MagicMock(spec=discord.Member)
    guild.get_channel.side_effect = lambda cid: channels.get(cid)
    guild.get_channel_or_thread.side_effect = lambda cid: channels.get(cid)
    guild.get_role.side_effect = lambda rid: roles.get(rid)

    async def _fetch_channel(cid: int):
        if cid in channels:
            return channels[cid]
        raise _make_not_found("Unknown Channel")

    guild.fetch_channel = AsyncMock(side_effect=_fetch_channel)
    return guild


def _make_member(
    *,
    user_id: int = 42,
    is_admin: bool = False,
    role_ids: list[int] | None = None,
    bot: bool = False,
) -> MagicMock:
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.name = f"user{user_id}"
    member.display_name = f"表示名{user_id}"
    member.mention = f"<@{user_id}>"
    member.bot = bot
    member.display_avatar = SimpleNamespace(url="https://example.com/avatar.png")
    member.guild_permissions = SimpleNamespace(administrator=is_admin)
    member.roles = [_make_role(rid) for rid in (role_ids or [])]
    return member


def _make_interaction(
    *,
    guild: MagicMock | None,
    user: MagicMock,
) -> MagicMock:
    interaction = MagicMock(spec=discord.Interaction)
    interaction.id = 1234567890
    interaction.guild = guild
    interaction.user = user
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.is_done.return_value = False
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


class TestGuildConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.config_file = Path(self.tmp_dir.name) / "guild_config.json"
        self.patcher = patch.object(guild_config, "CONFIG_PATH", self.config_file)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.tmp_dir.cleanup()

    def test_default_config_when_file_missing(self) -> None:
        cfg = guild_config.get_guild_config(111)
        self.assertEqual(cfg, guild_config.DEFAULT_GUILD_CONFIG)
        self.assertFalse(self.config_file.exists())

    def test_update_and_multi_guild_isolation(self) -> None:
        guild_config.update_guild_config(
            111,
            absence_button_channel_id=1001,
            absence_mod_channel_id=1002,
            setting_allowed_role_ids=[3001, 3001, 3002],
            setting_allowed_user_ids=[4001],
            unknown_key=9999,
        )
        guild_config.update_guild_config(
            222,
            report_button_channel_id=2001,
        )

        cfg1 = guild_config.get_guild_config(111)
        cfg2 = guild_config.get_guild_config(222)

        self.assertEqual(cfg1["absence_button_channel_id"], 1001)
        self.assertEqual(cfg1["absence_mod_channel_id"], 1002)
        self.assertEqual(cfg1["setting_allowed_role_ids"], [3001, 3002])
        self.assertEqual(cfg1["setting_allowed_user_ids"], [4001])
        self.assertNotIn("unknown_key", cfg1)
        self.assertIsNone(cfg1["report_button_channel_id"])

        self.assertEqual(cfg2["report_button_channel_id"], 2001)
        self.assertEqual(cfg2["setting_allowed_role_ids"], [])
        self.assertEqual(cfg2["setting_allowed_user_ids"], [])
        self.assertIsNone(cfg2["absence_button_channel_id"])

        # アトミック保存後に一時ファイルが残らないことを確認
        self.assertEqual(list(Path(self.tmp_dir.name).glob("*.tmp")), [])

    def test_corrupted_json_falls_back_safely_and_creates_backup(self) -> None:
        self.config_file.write_text("{broken json", encoding="utf-8")
        with self.assertLogs("bot.config", level="WARNING"):
            cfg = guild_config.get_guild_config(111)
        self.assertEqual(cfg, guild_config.DEFAULT_GUILD_CONFIG)

        bak_file = Path(self.tmp_dir.name) / "guild_config.json.bak"
        self.assertTrue(bak_file.exists())
        self.assertEqual(bak_file.read_text(encoding="utf-8"), "{broken json")

    def test_reset_only_clears_target_guild(self) -> None:
        guild_config.update_guild_config(111, absence_mod_channel_id=1002)
        guild_config.update_guild_config(222, absence_mod_channel_id=2002)

        reset_result = guild_config.reset_guild_config(111)
        self.assertEqual(reset_result, guild_config.DEFAULT_GUILD_CONFIG)
        self.assertIsNone(guild_config.get_guild_config(111)["absence_mod_channel_id"])
        self.assertEqual(guild_config.get_guild_config(222)["absence_mod_channel_id"], 2002)

    def test_reset_setting_permissions_preserves_channel_config(self) -> None:
        guild_config.update_guild_config(
            111,
            absence_mod_channel_id=1002,
            setting_allowed_role_ids=[3001],
            setting_allowed_user_ids=[4001],
        )
        after = guild_config.reset_setting_permissions(111)
        self.assertEqual(after["absence_mod_channel_id"], 1002)
        self.assertEqual(after["setting_allowed_role_ids"], [])
        self.assertEqual(after["setting_allowed_user_ids"], [])


class TestMessageLoader(unittest.TestCase):
    def setUp(self) -> None:
        self.orig_messages_path = message_loader.MESSAGES_PATH
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.messages_file = Path(self.tmp_dir.name) / "message.json"
        self.patcher = patch.object(message_loader, "MESSAGES_PATH", self.messages_file)
        self.patcher.start()
        message_loader.reset_message_cache()

    def tearDown(self) -> None:
        message_loader.reset_message_cache()
        self.patcher.stop()
        self.tmp_dir.cleanup()

    def test_default_messages_path_points_to_message_dir(self) -> None:
        self.assertEqual(self.orig_messages_path.parent.name, "message")
        self.assertEqual(self.orig_messages_path.name, "message.json")

    def test_missing_file_uses_default_messages(self) -> None:
        self.assertEqual(
            message_loader.get_message("absence", "panel_title"),
            "参加・欠席申請 提出窓口",
        )
        self.assertIn("\n", message_loader.get_message("absence", "panel_description"))

    def test_partial_override_and_list_join(self) -> None:
        self.messages_file.write_text(
            json.dumps(
                {
                    "absence": {
                        "panel_title": "カスタム申請窓口",
                        "panel_description": ["1行目の案内", "2行目の案内"],
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.assertEqual(
            message_loader.get_message("absence", "panel_title"),
            "カスタム申請窓口",
        )
        self.assertEqual(
            message_loader.get_message("absence", "panel_description"),
            "1行目の案内\n2行目の案内",
        )
        self.assertEqual(
            message_loader.get_message("absence", "button_label"),
            "申請フォームを開く",
        )

    def test_corrupted_json_and_broken_placeholder_fall_back_safely(self) -> None:
        self.messages_file.write_text("{broken", encoding="utf-8")
        with self.assertLogs("bot.messages", level="WARNING"):
            self.assertEqual(
                message_loader.get_message("report", "panel_title"),
                "通報・トラブル報告窓口",
            )

        message_loader.reset_message_cache()
        self.messages_file.write_text(
            json.dumps({"setting": {"panel_title": "{unknown_key} パネル"}}, ensure_ascii=False),
            encoding="utf-8",
        )
        with self.assertLogs("bot.messages", level="WARNING"):
            self.assertEqual(
                message_loader.get_message("setting", "panel_title", guild_name="Aspiration"),
                "⚙️ Aspiration のBot設定パネル（管理者専用）",
            )


class TestUtilsHelpersAndSecurity(unittest.IsolatedAsyncioTestCase):
    def test_bot_env_resolution_defaults_to_prod_and_rejects_invalid(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(bot_helpers.get_bot_env(), "prod")

        with patch.dict(os.environ, {"BOT_ENV": "prod"}, clear=True):
            self.assertEqual(bot_helpers.get_bot_env(), "prod")

        with patch.dict(os.environ, {"BOT_ENV": "TEST"}, clear=True):
            self.assertEqual(bot_helpers.get_bot_env(), "test")

        with patch.dict(os.environ, {"BOT_ENV": "staging"}, clear=True):
            with self.assertRaises(ValueError):
                bot_helpers.get_bot_env()

    def test_get_bot_token_and_dev_guild_switch_by_bot_env(self) -> None:
        env_vars = {
            "DISCORD_TOKEN": "prod-token",
            "DEV_GUILD_ID": "111111111",
            "TEST_DISCORD_TOKEN": "test-token",
            "TEST_DEV_GUILD_ID": "222222222",
        }

        with patch.dict(os.environ, {**env_vars, "BOT_ENV": "prod"}, clear=True):
            self.assertEqual(bot_helpers.get_bot_token(), "prod-token")
            prod_guild = bot_helpers.get_dev_guild()
            self.assertIsNotNone(prod_guild)
            assert prod_guild is not None
            self.assertEqual(prod_guild.id, 111111111)

        with patch.dict(os.environ, {**env_vars, "BOT_ENV": "test"}, clear=True):
            self.assertEqual(bot_helpers.get_bot_token(), "test-token")
            test_guild = bot_helpers.get_dev_guild()
            self.assertIsNotNone(test_guild)
            assert test_guild is not None
            self.assertEqual(test_guild.id, 222222222)

        with patch.dict(os.environ, {"BOT_ENV": "test", "DISCORD_TOKEN": "prod-only"}, clear=True):
            with self.assertRaises(RuntimeError) as ctx:
                bot_helpers.get_bot_token()
            self.assertIn("TEST_DISCORD_TOKEN", str(ctx.exception))

    def test_config_and_lock_paths_switch_by_bot_env(self) -> None:
        with patch.dict(os.environ, {"BOT_ENV": "prod"}, clear=True):
            self.assertEqual(guild_config.get_active_config_path().name, "guild_config.json")
            self.assertEqual(process_lock.get_lock_file_path().name, ".bot.lock")

        with patch.dict(os.environ, {"BOT_ENV": "test"}, clear=True):
            self.assertEqual(guild_config.get_active_config_path().name, "guild_config.test.json")
            self.assertEqual(process_lock.get_lock_file_path().name, ".bot.test.lock")

    def test_discover_extensions_ignores_underscore_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cogs_dir = Path(tmp)
            (cogs_dir / "__init__.py").write_text("", encoding="utf-8")
            (cogs_dir / "_helper.py").write_text("", encoding="utf-8")
            (cogs_dir / "reload.py").write_text("", encoding="utf-8")
            (cogs_dir / "setting.py").write_text("", encoding="utf-8")
            (cogs_dir / "absence.py").write_text("", encoding="utf-8")
            (cogs_dir / "report.py").write_text("", encoding="utf-8")

            with patch.object(bot_helpers, "COGS_DIR", cogs_dir):
                exts = bot_helpers.discover_extensions()

        self.assertEqual(exts, ["cogs.absence", "cogs.reload", "cogs.report", "cogs.setting"])

    def test_get_dev_guild_parses_numeric_env_only(self) -> None:
        with patch.dict(os.environ, {"BOT_ENV": "prod", "DEV_GUILD_ID": "123456789"}, clear=True):
            guild_obj = bot_helpers.get_dev_guild()
            self.assertIsNotNone(guild_obj)
            assert guild_obj is not None
            self.assertEqual(guild_obj.id, 123456789)

        with patch.dict(os.environ, {"BOT_ENV": "prod", "DEV_GUILD_ID": "invalid"}, clear=True):
            self.assertIsNone(bot_helpers.get_dev_guild())

    async def test_resolve_sendable_channel_filters_non_text_channels(self) -> None:
        text_ch = _make_text_channel(101)
        forum_ch = _make_forum_channel(201)
        guild = _make_guild(1000, {101: text_ch, 201: forum_ch})

        self.assertIs(await discord_helpers.resolve_sendable_channel(guild, 101), text_ch)
        self.assertIsNone(await discord_helpers.resolve_sendable_channel(guild, 201))
        self.assertIsNone(await discord_helpers.resolve_sendable_channel(guild, 999))

    def test_main_raises_when_token_missing(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                bot_main.main()

    async def test_is_bot_owner_allows_owner_and_blocks_other_admins(self) -> None:
        guild = _make_guild(1000)
        owner_inter = _make_interaction(guild=guild, user=_make_member(user_id=1, is_admin=True))
        other_admin_inter = _make_interaction(
            guild=guild, user=_make_member(user_id=2, is_admin=True)
        )

        owner_inter.client = MagicMock()
        owner_inter.client.is_owner = AsyncMock(return_value=True)
        self.assertTrue(await reload_cog.is_bot_owner(owner_inter))

        other_admin_inter.client = MagicMock()
        other_admin_inter.client.is_owner = AsyncMock(return_value=False)
        with self.assertRaises(reload_cog.NotBotOwner):
            await reload_cog.is_bot_owner(other_admin_inter)

    async def test_reload_cog_setup_scopes_to_dev_guild_when_configured(self) -> None:
        bot = MagicMock()
        bot.add_cog = AsyncMock()

        with patch.dict(os.environ, {"BOT_ENV": "prod", "DEV_GUILD_ID": "999999"}, clear=True):
            await reload_cog.setup(bot)
        _, kwargs = bot.add_cog.call_args
        self.assertEqual(kwargs["guild"].id, 999999)

        bot.add_cog.reset_mock()
        with patch.dict(os.environ, {"BOT_ENV": "test", "TEST_DEV_GUILD_ID": "888888"}, clear=True):
            await reload_cog.setup(bot)
        _, kwargs_test = bot.add_cog.call_args
        self.assertEqual(kwargs_test["guild"].id, 888888)

        bot.add_cog.reset_mock()
        with patch.dict(os.environ, {"BOT_ENV": "prod", "DEV_GUILD_ID": ""}, clear=True):
            await reload_cog.setup(bot)
        _, kwargs2 = bot.add_cog.call_args
        self.assertNotIn("guild", kwargs2)

    def test_single_instance_lock_blocks_second_process_and_releases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / ".bot.lock"
            lock1 = process_lock.SingleInstanceLock(lock_path)
            lock2 = process_lock.SingleInstanceLock(lock_path)
            lock3 = process_lock.SingleInstanceLock(lock_path)

            lock1.acquire()
            try:
                with self.assertRaises(process_lock.SingleInstanceError):
                    lock2.acquire()
            finally:
                lock1.release()

            with lock2:
                with self.assertRaises(process_lock.SingleInstanceError):
                    lock3.acquire()

            self.assertEqual(lock_path.read_text(encoding="utf-8").strip(), str(os.getpid()))

    def test_sanitize_submission_text_compresses_newlines_strips_bidi_and_caps_length(self) -> None:
        raw = "行1\r\n\r\n\r\n\r\n行2\u202e逆転\x00"
        self.assertEqual(security_helpers.sanitize_submission_text(raw), "行1\n\n行2逆転")

        long_text = "あ" * 1500
        sanitized = security_helpers.sanitize_submission_text(long_text, max_length=1000)
        self.assertEqual(len(sanitized), 1000)
        self.assertTrue(sanitized.endswith("…"))

        capped = security_helpers.sanitize_submission_text("a" * 2000, max_length=2000)
        self.assertEqual(len(capped), 1024)

    def test_cooldown_tracker_enforces_and_expires(self) -> None:
        now = [100.0]
        tracker = security_helpers.CooldownTracker(30.0, clock=lambda: now[0])

        self.assertEqual(tracker.check_remaining("form:absence", 1000, 1), 0.0)
        tracker.record("form:absence", 1000, 1)
        self.assertEqual(tracker.check_remaining("form:absence", 1000, 1), 30.0)
        self.assertEqual(tracker.check_remaining("form:report", 1000, 1), 0.0)
        self.assertEqual(tracker.check_remaining("form:absence", 1000, 2), 0.0)

        now[0] = 112.5
        self.assertEqual(tracker.check_remaining("form:absence", 1000, 1), 17.5)

        now[0] = 130.0
        self.assertEqual(tracker.check_remaining("form:absence", 1000, 1), 0.0)


class TestSettingCogAndDeploy(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.config_file = Path(self.tmp_dir.name) / "guild_config.json"
        self.messages_file = Path(self.tmp_dir.name) / "message.json"
        self.cfg_patcher = patch.object(guild_config, "CONFIG_PATH", self.config_file)
        self.msg_patcher = patch.object(message_loader, "MESSAGES_PATH", self.messages_file)
        self.cfg_patcher.start()
        self.msg_patcher.start()
        message_loader.reset_message_cache()
        security_helpers.deploy_cooldown.clear()

    def tearDown(self) -> None:
        security_helpers.deploy_cooldown.clear()
        message_loader.reset_message_cache()
        self.msg_patcher.stop()
        self.cfg_patcher.stop()
        self.tmp_dir.cleanup()

    def test_check_missing_permissions_text_and_forum(self) -> None:
        text_ch = _make_text_channel(
            10,
            perms=_make_permissions(view_channel=True, send_messages=False, embed_links=False),
        )
        forum_ch = _make_forum_channel(
            20,
            perms=_make_permissions(
                view_channel=False, send_messages_in_threads=False, embed_links=True
            ),
        )
        guild = _make_guild(1000, {10: text_ch, 20: forum_ch})

        self.assertEqual(
            setting._check_missing_permissions(guild, text_ch),
            ["メッセージを送信", "埋め込みリンク"],
        )
        self.assertEqual(
            setting._check_missing_permissions(guild, forum_ch),
            ["チャンネルを見る", "スレッドでメッセージを送信"],
        )

    def test_build_setting_embed_shows_permission_warning(self) -> None:
        ch = _make_text_channel(101, perms=_make_permissions(embed_links=False))
        guild = _make_guild(1000, {101: ch})
        guild_config.update_guild_config(1000, absence_mod_channel_id=101)

        embed = setting._build_setting_embed(guild)
        field_names = [f.name for f in embed.fields]
        self.assertEqual(embed.color, discord.Color.orange())
        self.assertIn("⚠️ Botの権限が不足しているチャンネル", field_names)

    async def test_setting_panel_view_allows_admin_and_blocks_regular_member(self) -> None:
        guild = _make_guild(1000)
        view = setting.SettingPanelView(guild)

        admin_interaction = _make_interaction(guild=guild, user=_make_member(is_admin=True))
        member_interaction = _make_interaction(guild=guild, user=_make_member(is_admin=False))

        self.assertTrue(await view.interaction_check(admin_interaction))
        admin_interaction.response.send_message.assert_not_awaited()

        self.assertFalse(await view.interaction_check(member_interaction))
        member_interaction.response.send_message.assert_awaited_once()
        _, kwargs = member_interaction.response.send_message.call_args
        self.assertTrue(kwargs.get("ephemeral"))

    async def test_setting_access_allows_delegated_role_and_user_but_blocks_permission_page(self) -> None:
        role = _make_role(5001, "副リーダー")
        guild = _make_guild(1000, roles={5001: role}, owner_id=1)
        guild_config.update_guild_config(
            1000,
            setting_allowed_role_ids=[5001],
            setting_allowed_user_ids=[6001],
        )

        owner_member = _make_member(user_id=1, is_admin=False)
        role_member = _make_member(user_id=2, is_admin=False, role_ids=[5001])
        allowed_user = _make_member(user_id=6001, is_admin=False)
        regular_member = _make_member(user_id=9999, is_admin=False)

        self.assertTrue(
            await setting.check_setting_access(_make_interaction(guild=guild, user=owner_member))
        )
        self.assertTrue(
            await setting.check_setting_access(_make_interaction(guild=guild, user=role_member))
        )
        self.assertTrue(
            await setting.check_setting_access(_make_interaction(guild=guild, user=allowed_user))
        )
        with self.assertRaises(setting.SettingPermissionError):
            await setting.check_setting_access(_make_interaction(guild=guild, user=regular_member))

        channel_view = setting.SettingPanelView(guild)
        role_inter = _make_interaction(guild=guild, user=role_member)
        self.assertTrue(await channel_view.interaction_check(role_inter))

        perm_view = setting.PermissionSettingView(guild)
        self.assertTrue(
            await perm_view.interaction_check(_make_interaction(guild=guild, user=owner_member))
        )
        self.assertFalse(await perm_view.interaction_check(role_inter))
        role_inter.response.send_message.assert_awaited_once()
        self.assertTrue(role_inter.response.send_message.call_args.kwargs.get("ephemeral"))

    async def test_permission_select_views_save_roles_and_filter_bots(self) -> None:
        role1 = _make_role(5001, "運営")
        guild = _make_guild(1000, roles={5001: role1})
        admin_user = _make_member(user_id=10, is_admin=True)

        role_select = setting._AllowedRolesSelect(guild=guild, row=0)
        inter_role = _make_interaction(guild=guild, user=admin_user)
        with patch.object(
            setting._AllowedRolesSelect,
            "values",
            new_callable=PropertyMock,
            return_value=[role1],
        ), self.assertLogs("bot.setting", level="INFO") as role_logs:
            await role_select.callback(inter_role)
        self.assertEqual(guild_config.get_guild_config(1000)["setting_allowed_role_ids"], [5001])
        self.assertTrue(any("[AUDIT]" in line for line in role_logs.output))
        inter_role.response.edit_message.assert_awaited_once()

        human = _make_member(user_id=6001, bot=False)
        bot_acc = _make_member(user_id=6002, bot=True)
        user_select = setting._AllowedUsersSelect(guild=guild, row=1)
        inter_user = _make_interaction(guild=guild, user=admin_user)
        with patch.object(
            setting._AllowedUsersSelect,
            "values",
            new_callable=PropertyMock,
            return_value=[human, bot_acc],
        ), self.assertLogs("bot.setting", level="INFO") as user_logs:
            await user_select.callback(inter_user)
        self.assertEqual(guild_config.get_guild_config(1000)["setting_allowed_user_ids"], [6001])
        self.assertTrue(any("[AUDIT]" in line for line in user_logs.output))
        inter_user.response.edit_message.assert_awaited_once()

    async def test_setting_deploy_button_enforces_cooldown(self) -> None:
        ch = _make_text_channel(101)
        guild = _make_guild(1000, {101: ch})
        guild_config.update_guild_config(1000, absence_button_channel_id=101)
        admin = _make_member(user_id=10, is_admin=True)
        view = setting.SettingPanelView(guild)

        inter1 = _make_interaction(guild=guild, user=admin)
        with self.assertLogs("bot.setting", level="INFO"):
            await view._handle_deploy(inter1, ("absence",))
        ch.send.assert_awaited_once()

        inter2 = _make_interaction(guild=guild, user=admin)
        await view._handle_deploy(inter2, ("absence",))
        self.assertEqual(ch.send.await_count, 1)
        inter2.response.send_message.assert_awaited_once()
        self.assertIn("連続して操作", inter2.response.send_message.call_args.args[0])

    async def test_deploy_panel_fails_when_channel_not_configured(self) -> None:
        guild = _make_guild(1000)
        ok, msg = await setting._deploy_panel(guild, "absence")
        self.assertFalse(ok)
        self.assertIn("未選択", msg)

    async def test_deploy_panel_fails_when_missing_permissions(self) -> None:
        ch = _make_text_channel(101, perms=_make_permissions(embed_links=False))
        guild = _make_guild(1000, {101: ch})
        guild_config.update_guild_config(1000, absence_button_channel_id=101)

        ok, msg = await setting._deploy_panel(guild, "absence")
        self.assertFalse(ok)
        self.assertIn("埋め込みリンク", msg)
        ch.send.assert_not_awaited()

    async def test_deploy_panel_to_text_channel_and_relocation_deletes_old_message(self) -> None:
        old_ch = _make_text_channel(101)
        old_msg = MagicMock()
        old_msg.delete = AsyncMock()
        old_ch.fetch_message = AsyncMock(return_value=old_msg)

        new_ch = _make_text_channel(102)
        guild = _make_guild(1000, {101: old_ch, 102: new_ch})

        guild_config.update_guild_config(1000, absence_button_channel_id=101)
        ok1, _ = await setting._deploy_panel(guild, "absence")
        self.assertTrue(ok1)
        old_ch.send.assert_awaited_once()
        cfg1 = guild_config.get_guild_config(1000)
        self.assertEqual(cfg1["absence_panel_channel_id"], 101)
        self.assertEqual(cfg1["absence_panel_message_id"], 1011)

        guild_config.update_guild_config(1000, absence_button_channel_id=102)
        ok2, _ = await setting._deploy_panel(guild, "absence")
        self.assertTrue(ok2)
        old_ch.fetch_message.assert_awaited_once_with(1011)
        old_msg.delete.assert_awaited_once()
        new_ch.send.assert_awaited_once()

        cfg2 = guild_config.get_guild_config(1000)
        self.assertEqual(cfg2["absence_panel_channel_id"], 102)
        self.assertEqual(cfg2["absence_panel_message_id"], 1021)

    async def test_refresh_deployed_panel_updates_existing_message(self) -> None:
        ch = _make_text_channel(101)
        posted_msg = MagicMock()
        posted_msg.edit = AsyncMock()
        ch.fetch_message = AsyncMock(return_value=posted_msg)
        guild = _make_guild(1000, {101: ch})

        guild_config.update_guild_config(
            1000,
            absence_panel_channel_id=101,
            absence_panel_message_id=1011,
        )
        self.messages_file.write_text(
            json.dumps({"absence": {"panel_title": "更新後タイトル"}}, ensure_ascii=False),
            encoding="utf-8",
        )

        result = await setting._refresh_deployed_panel(guild, "absence")
        self.assertIn("文言を更新しました", result)
        posted_msg.edit.assert_awaited_once()
        self.assertEqual(posted_msg.edit.call_args.kwargs["embed"].title, "更新後タイトル")

    async def test_deploy_panel_to_forum_channel_with_required_tag(self) -> None:
        forum_ch = _make_forum_channel(201, require_tag=True)
        guild = _make_guild(1000, {201: forum_ch})
        guild_config.update_guild_config(1000, report_button_channel_id=201)

        ok, msg = await setting._deploy_panel(guild, "report")
        self.assertTrue(ok)
        self.assertIn("設置しました", msg)
        forum_ch.create_thread.assert_awaited_once()
        _, kwargs = forum_ch.create_thread.call_args
        self.assertEqual(kwargs["applied_tags"], forum_ch.available_tags[:1])

        cfg = guild_config.get_guild_config(1000)
        self.assertEqual(cfg["report_panel_channel_id"], 20101)
        self.assertEqual(cfg["report_panel_message_id"], 20102)

    async def test_on_guild_join_sends_dm_to_owner_and_handles_closed_dm(self) -> None:
        bot = MagicMock()
        cog = setting.SettingCog(bot)

        owner = MagicMock()
        owner.id = 777
        owner.send = AsyncMock()
        guild = _make_guild(1000)
        guild.owner = owner
        guild.owner_id = 777

        with self.assertLogs("bot.setting", level="INFO"):
            await cog.on_guild_join(guild)
        owner.send.assert_awaited_once()

        owner.send = AsyncMock(side_effect=_make_forbidden("Cannot send messages to this user"))
        with self.assertLogs("bot.setting", level="WARNING"):
            await cog.on_guild_join(guild)
        owner.send.assert_awaited_once()


class TestAbsenceAndReportForms(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.config_file = Path(self.tmp_dir.name) / "guild_config.json"
        self.messages_file = Path(self.tmp_dir.name) / "message.json"
        self.cfg_patcher = patch.object(guild_config, "CONFIG_PATH", self.config_file)
        self.msg_patcher = patch.object(message_loader, "MESSAGES_PATH", self.messages_file)
        self.cfg_patcher.start()
        self.msg_patcher.start()
        message_loader.reset_message_cache()
        security_helpers.form_cooldown.clear()

    def tearDown(self) -> None:
        security_helpers.form_cooldown.clear()
        message_loader.reset_message_cache()
        self.msg_patcher.stop()
        self.cfg_patcher.stop()
        self.tmp_dir.cleanup()

    async def test_persistent_views_open_modal_for_regular_members(self) -> None:
        guild = _make_guild(1000)
        regular_member = _make_member(user_id=99, is_admin=False)

        absence_view = absence.AbsenceButtonView()
        self.assertIsNone(absence_view.timeout)
        self.assertEqual(absence_view.open_modal.custom_id, "persistent:absence_open_modal")

        inter1 = _make_interaction(guild=guild, user=regular_member)
        await absence_view.open_modal.callback(inter1)
        inter1.response.send_modal.assert_awaited_once()
        self.assertIsInstance(inter1.response.send_modal.call_args.args[0], absence.AbsenceModal)

        report_view = report.ReportButtonView()
        self.assertIsNone(report_view.timeout)
        self.assertEqual(report_view.open_modal.custom_id, "persistent:report_open_modal")

        inter2 = _make_interaction(guild=guild, user=regular_member)
        await report_view.open_modal.callback(inter2)
        inter2.response.send_modal.assert_awaited_once()
        self.assertIsInstance(inter2.response.send_modal.call_args.args[0], report.ReportModal)

    async def test_cogs_register_persistent_views_on_load(self) -> None:
        bot = MagicMock()
        await absence.AbsenceCog(bot).cog_load()
        await report.ReportCog(bot).cog_load()
        self.assertEqual(bot.add_view.call_count, 2)
        self.assertIsInstance(bot.add_view.call_args_list[0].args[0], absence.AbsenceButtonView)
        self.assertIsInstance(bot.add_view.call_args_list[1].args[0], report.ReportButtonView)

    async def test_absence_modal_submit_sends_embed_to_mod_channel(self) -> None:
        mod_ch = _make_text_channel(500)
        guild = _make_guild(1000, {500: mod_ch})
        guild_config.update_guild_config(1000, absence_mod_channel_id=500)

        modal = absence.AbsenceModal()
        modal.period._value = "1/10〜1/15"
        modal.notes._value = "   "

        interaction = _make_interaction(guild=guild, user=_make_member(user_id=55, is_admin=False))
        await modal.on_submit(interaction)

        mod_ch.send.assert_awaited_once()
        sent_embed = mod_ch.send.call_args.kwargs["embed"]
        allowed_mentions = mod_ch.send.call_args.kwargs["allowed_mentions"]
        self.assertFalse(allowed_mentions.everyone)
        self.assertFalse(allowed_mentions.users)
        self.assertFalse(allowed_mentions.roles)

        fields = {f.name: f.value for f in sent_embed.fields}
        self.assertIn("<@55>", fields["提出者"])
        self.assertEqual(fields["共闘枠期間"], "1/10〜1/15")
        self.assertEqual(fields["備考・詳細"], "なし")

        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.call_args.kwargs.get("ephemeral"))

    async def test_absence_modal_handles_unconfigured_and_forbidden_channel(self) -> None:
        guild = _make_guild(1000)
        modal = absence.AbsenceModal()
        modal.period._value = "未定"
        modal.notes._value = ""

        inter1 = _make_interaction(guild=guild, user=_make_member(user_id=88, is_admin=False))
        await modal.on_submit(inter1)
        self.assertIn("未設定", inter1.response.send_message.call_args.args[0])
        self.assertTrue(inter1.response.send_message.call_args.kwargs.get("ephemeral"))
        self.assertEqual(
            security_helpers.form_cooldown.check_remaining(absence.COOLDOWN_SCOPE, 1000, 88),
            0.0,
        )

        mod_ch = _make_text_channel(500)
        mod_ch.send = AsyncMock(side_effect=_make_forbidden())
        guild2 = _make_guild(1000, {500: mod_ch})
        guild_config.update_guild_config(1000, absence_mod_channel_id=500)

        inter2 = _make_interaction(guild=guild2, user=_make_member(user_id=88, is_admin=False))
        await modal.on_submit(inter2)
        self.assertIn("送信権限が不足", inter2.response.send_message.call_args.args[0])
        self.assertTrue(inter2.response.send_message.call_args.kwargs.get("ephemeral"))

    async def test_report_modal_uses_report_channel_and_falls_back_to_absence_channel(self) -> None:
        absence_mod_ch = _make_text_channel(500)
        report_mod_ch = _make_text_channel(600)
        guild = _make_guild(1000, {500: absence_mod_ch, 600: report_mod_ch})

        modal = report.ReportModal()
        self.assertEqual(modal.details.max_length, 1000)
        modal.subject._value = "テスト件名"
        modal.details._value = "詳細な報告内容"

        guild_config.update_guild_config(1000, absence_mod_channel_id=500)
        inter1 = _make_interaction(guild=guild, user=_make_member(user_id=77, is_admin=False))
        await modal.on_submit(inter1)
        absence_mod_ch.send.assert_awaited_once()
        report_mod_ch.send.assert_not_awaited()

        guild_config.update_guild_config(1000, report_mod_channel_id=600)
        inter2 = _make_interaction(guild=guild, user=_make_member(user_id=78, is_admin=False))
        await modal.on_submit(inter2)
        report_mod_ch.send.assert_awaited_once()
        sent_embed = report_mod_ch.send.call_args.kwargs["embed"]
        fields = {f.name: f.value for f in sent_embed.fields}
        self.assertEqual(fields["件名・対象"], "テスト件名")
        self.assertEqual(fields["詳しい内容"], "詳細な報告内容")

    async def test_form_cooldown_blocks_rapid_resubmission_and_button_press(self) -> None:
        mod_ch = _make_text_channel(500)
        guild = _make_guild(1000, {500: mod_ch})
        guild_config.update_guild_config(1000, absence_mod_channel_id=500)
        member = _make_member(user_id=300, is_admin=False)

        modal = absence.AbsenceModal()
        modal.period._value = "1/20〜1/25"
        modal.notes._value = "テスト"

        inter1 = _make_interaction(guild=guild, user=member)
        await modal.on_submit(inter1)
        mod_ch.send.assert_awaited_once()

        view = absence.AbsenceButtonView()
        inter_btn = _make_interaction(guild=guild, user=member)
        await view.open_modal.callback(inter_btn)
        inter_btn.response.send_modal.assert_not_awaited()
        self.assertIn("連続して操作", inter_btn.response.send_message.call_args.args[0])

        inter2 = _make_interaction(guild=guild, user=member)
        await modal.on_submit(inter2)
        self.assertEqual(mod_ch.send.await_count, 1)
        self.assertIn("連続して操作", inter2.response.send_message.call_args.args[0])

    async def test_report_modal_sanitizes_newlines_and_caps_overlong_value(self) -> None:
        mod_ch = _make_text_channel(600)
        guild = _make_guild(1000, {600: mod_ch})
        guild_config.update_guild_config(1000, report_mod_channel_id=600)

        modal = report.ReportModal()
        modal.subject._value = "件名\u202eテスト"
        modal.details._value = ("あ\n\n\n\n" * 400)

        inter = _make_interaction(guild=guild, user=_make_member(user_id=301, is_admin=False))
        await modal.on_submit(inter)

        sent_embed = mod_ch.send.call_args.kwargs["embed"]
        fields = {f.name: f.value for f in sent_embed.fields}
        self.assertEqual(fields["件名・対象"], "件名テスト")
        self.assertNotIn("\n\n\n", fields["詳しい内容"])
        self.assertLessEqual(len(fields["詳しい内容"]), 1000)


class TestErrorHandlers(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.messages_file = Path(self.tmp_dir.name) / "message.json"
        self.msg_patcher = patch.object(message_loader, "MESSAGES_PATH", self.messages_file)
        self.msg_patcher.start()
        message_loader.reset_message_cache()

    def tearDown(self) -> None:
        message_loader.reset_message_cache()
        self.msg_patcher.stop()
        self.tmp_dir.cleanup()

    async def test_send_ephemeral_switches_between_send_and_followup(self) -> None:
        guild = _make_guild(1000)
        user = _make_member(user_id=1)

        inter1 = _make_interaction(guild=guild, user=user)
        inter1.response.is_done.return_value = False
        self.assertTrue(await error_handlers.send_ephemeral(inter1, "初回メッセージ"))
        inter1.response.send_message.assert_awaited_once_with("初回メッセージ", ephemeral=True)

        inter2 = _make_interaction(guild=guild, user=user)
        inter2.response.is_done.return_value = True
        self.assertTrue(await error_handlers.send_ephemeral(inter2, "フォローアップ"))
        inter2.followup.send.assert_awaited_once_with("フォローアップ", ephemeral=True)

        inter3 = _make_interaction(guild=guild, user=user)
        inter3.response.send_message = AsyncMock(side_effect=_make_not_found("Unknown Interaction"))
        with self.assertLogs("bot.error", level="WARNING"):
            self.assertFalse(await error_handlers.send_ephemeral(inter3, "失敗テスト"))

    async def test_safe_edit_interaction_message_notifies_on_not_found(self) -> None:
        guild = _make_guild(1000)
        inter = _make_interaction(guild=guild, user=_make_member(is_admin=True))
        inter.response.edit_message = AsyncMock(side_effect=_make_not_found("Unknown Message"))

        with self.assertLogs("bot.error", level="WARNING"):
            ok = await error_handlers.safe_edit_interaction_message(
                inter,
                embed=discord.Embed(title="test"),
                view=discord.ui.View(),
            )
        self.assertFalse(ok)
        inter.response.send_message.assert_awaited_once()
        sent_text = inter.response.send_message.call_args.args[0]
        self.assertIn("有効期限", sent_text)
        self.assertTrue(inter.response.send_message.call_args.kwargs.get("ephemeral"))

    async def test_handle_interaction_error_unifies_check_api_and_unexpected_errors(self) -> None:
        guild = _make_guild(1000)
        user = _make_member(user_id=2)

        inter1 = _make_interaction(guild=guild, user=user)
        await error_handlers.handle_interaction_error(
            inter1,
            reload_cog.NotBotOwner("オーナー限定テスト"),
        )
        self.assertEqual(inter1.response.send_message.call_args.args[0], "オーナー限定テスト")

        inter2 = _make_interaction(guild=guild, user=user)
        await error_handlers.handle_interaction_error(
            inter2,
            discord.app_commands.MissingPermissions(["administrator"]),
        )
        self.assertIn("管理者", inter2.response.send_message.call_args.args[0])

        inter3 = _make_interaction(guild=guild, user=user)
        wrapped = discord.app_commands.CommandInvokeError(MagicMock(), _make_forbidden())
        with self.assertLogs("bot.error", level="WARNING"):
            await error_handlers.handle_interaction_error(inter3, wrapped)
        self.assertIn("権限が不足", inter3.response.send_message.call_args.args[0])

        inter4 = _make_interaction(guild=guild, user=user)
        with self.assertLogs("bot.error", level="ERROR"):
            await error_handlers.handle_interaction_error(inter4, ValueError("boom"))
        self.assertIn("予期しないエラー", inter4.response.send_message.call_args.args[0])

    async def test_safe_view_and_safe_modal_delegate_on_error(self) -> None:
        guild = _make_guild(1000)
        user = _make_member(user_id=3)

        view = absence.AbsenceButtonView()
        inter1 = _make_interaction(guild=guild, user=user)
        with self.assertLogs("bot.error", level="ERROR"):
            await view.on_error(inter1, RuntimeError("view error"), view.open_modal)
        self.assertIn("予期しないエラー", inter1.response.send_message.call_args.args[0])

        modal = absence.AbsenceModal()
        inter2 = _make_interaction(guild=guild, user=user)
        with self.assertLogs("bot.error", level="WARNING"):
            await modal.on_error(inter2, _make_forbidden())
        self.assertIn("権限が不足", inter2.response.send_message.call_args.args[0])


if __name__ == "__main__":
    unittest.main()