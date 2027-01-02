import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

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


def _make_forbidden(message: str = "Missing Permissions") -> discord.Forbidden:
    response = SimpleNamespace(status=403, reason="Forbidden")
    return discord.Forbidden(response, message)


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


def _make_guild(guild_id: int = 1000, channels: dict[int, MagicMock] | None = None) -> MagicMock:
    channels = channels or {}
    guild = MagicMock(spec=discord.Guild)
    guild.id = guild_id
    guild.name = "Test Guild"
    guild.me = MagicMock(spec=discord.Member)
    guild.get_channel.side_effect = lambda cid: channels.get(cid)
    guild.get_channel_or_thread.side_effect = lambda cid: channels.get(cid)

    async def _fetch_channel(cid: int):
        if cid in channels:
            return channels[cid]
        raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Channel")

    guild.fetch_channel = AsyncMock(side_effect=_fetch_channel)
    return guild


def _make_member(*, user_id: int = 42, is_admin: bool = False) -> MagicMock:
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.name = f"user{user_id}"
    member.display_name = f"表示名{user_id}"
    member.mention = f"<@{user_id}>"
    member.display_avatar = SimpleNamespace(url="https://example.com/avatar.png")
    member.guild_permissions = SimpleNamespace(administrator=is_admin)
    return member


def _make_interaction(
    *,
    guild: MagicMock | None,
    user: MagicMock,
) -> MagicMock:
    interaction = MagicMock(spec=discord.Interaction)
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
        self.assertNotIn("unknown_key", cfg1)
        self.assertIsNone(cfg1["report_button_channel_id"])

        self.assertEqual(cfg2["report_button_channel_id"], 2001)
        self.assertIsNone(cfg2["absence_button_channel_id"])

    def test_corrupted_json_falls_back_safely(self) -> None:
        self.config_file.write_text("{broken json", encoding="utf-8")
        cfg = guild_config.get_guild_config(111)
        self.assertEqual(cfg, guild_config.DEFAULT_GUILD_CONFIG)

    def test_reset_only_clears_target_guild(self) -> None:
        guild_config.update_guild_config(111, absence_mod_channel_id=1002)
        guild_config.update_guild_config(222, absence_mod_channel_id=2002)

        reset_result = guild_config.reset_guild_config(111)
        self.assertEqual(reset_result, guild_config.DEFAULT_GUILD_CONFIG)
        self.assertIsNone(guild_config.get_guild_config(111)["absence_mod_channel_id"])
        self.assertEqual(guild_config.get_guild_config(222)["absence_mod_channel_id"], 2002)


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
        # 未指定キーはデフォルトへフォールバック
        self.assertEqual(
            message_loader.get_message("absence", "button_label"),
            "申請フォームを開く",
        )

    def test_corrupted_json_and_broken_placeholder_fall_back_safely(self) -> None:
        self.messages_file.write_text("{broken", encoding="utf-8")
        self.assertEqual(
            message_loader.get_message("report", "panel_title"),
            "通報・トラブル報告窓口",
        )

        message_loader.reset_message_cache()
        self.messages_file.write_text(
            json.dumps({"setting": {"panel_title": "{unknown_key} パネル"}}, ensure_ascii=False),
            encoding="utf-8",
        )
        self.assertEqual(
            message_loader.get_message("setting", "panel_title", guild_name="Aspiration"),
            "⚙️ Aspiration のBot設定パネル（管理者専用）",
        )


class TestMainUtilitiesAndSecurity(unittest.IsolatedAsyncioTestCase):
    def test_discover_extensions_ignores_underscore_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cogs_dir = Path(tmp)
            (cogs_dir / "__init__.py").write_text("", encoding="utf-8")
            (cogs_dir / "_helper.py").write_text("", encoding="utf-8")
            (cogs_dir / "reload.py").write_text("", encoding="utf-8")
            (cogs_dir / "setting.py").write_text("", encoding="utf-8")
            (cogs_dir / "absence.py").write_text("", encoding="utf-8")
            (cogs_dir / "report.py").write_text("", encoding="utf-8")

            with patch.object(bot_main, "COGS_DIR", cogs_dir):
                exts = bot_main.discover_extensions()

        self.assertEqual(exts, ["cogs.absence", "cogs.reload", "cogs.report", "cogs.setting"])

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

        with patch.dict(os.environ, {"DEV_GUILD_ID": "999999"}, clear=False):
            await reload_cog.setup(bot)
        _, kwargs = bot.add_cog.call_args
        self.assertEqual(kwargs["guild"].id, 999999)

        bot.add_cog.reset_mock()
        with patch.dict(os.environ, {"DEV_GUILD_ID": ""}, clear=False):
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

            # 解放後はコンテキストマネージャで再取得でき、保持中は別ロックを拒否する
            with lock2:
                with self.assertRaises(process_lock.SingleInstanceError):
                    lock3.acquire()

            # Windowsの強制ファイルロックを避けるため、解放後にPID書き込み内容を確認
            self.assertEqual(lock_path.read_text(encoding="utf-8").strip(), str(os.getpid()))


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

    def tearDown(self) -> None:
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

        # 初回設置
        guild_config.update_guild_config(1000, absence_button_channel_id=101)
        ok1, _ = await setting._deploy_panel(guild, "absence")
        self.assertTrue(ok1)
        old_ch.send.assert_awaited_once()
        cfg1 = guild_config.get_guild_config(1000)
        self.assertEqual(cfg1["absence_panel_channel_id"], 101)
        self.assertEqual(cfg1["absence_panel_message_id"], 1011)

        # 別チャンネルへ引っ越し再設置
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

        await cog.on_guild_join(guild)
        owner.send.assert_awaited_once()

        owner.send = AsyncMock(side_effect=_make_forbidden("Cannot send messages to this user"))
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

    def tearDown(self) -> None:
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

        # 未設定
        inter1 = _make_interaction(guild=guild, user=_make_member(is_admin=False))
        await modal.on_submit(inter1)
        self.assertIn("未設定", inter1.response.send_message.call_args.args[0])
        self.assertTrue(inter1.response.send_message.call_args.kwargs.get("ephemeral"))

        # 送信権限不足（403）
        mod_ch = _make_text_channel(500)
        mod_ch.send = AsyncMock(side_effect=_make_forbidden())
        guild2 = _make_guild(1000, {500: mod_ch})
        guild_config.update_guild_config(1000, absence_mod_channel_id=500)

        inter2 = _make_interaction(guild=guild2, user=_make_member(is_admin=False))
        await modal.on_submit(inter2)
        self.assertIn("送信権限が不足", inter2.response.send_message.call_args.args[0])
        self.assertTrue(inter2.response.send_message.call_args.kwargs.get("ephemeral"))

    async def test_report_modal_uses_report_channel_and_falls_back_to_absence_channel(self) -> None:
        absence_mod_ch = _make_text_channel(500)
        report_mod_ch = _make_text_channel(600)
        guild = _make_guild(1000, {500: absence_mod_ch, 600: report_mod_ch})

        modal = report.ReportModal()
        modal.subject._value = "テスト件名"
        modal.details._value = "詳細な報告内容"

        # report_mod_channel_id 未設定 → absence_mod_channel_id へフォールバック
        guild_config.update_guild_config(1000, absence_mod_channel_id=500)
        inter1 = _make_interaction(guild=guild, user=_make_member(user_id=77, is_admin=False))
        await modal.on_submit(inter1)
        absence_mod_ch.send.assert_awaited_once()
        report_mod_ch.send.assert_not_awaited()

        # report_mod_channel_id 設定あり → report_mod_channel_id 優先
        guild_config.update_guild_config(1000, report_mod_channel_id=600)
        inter2 = _make_interaction(guild=guild, user=_make_member(user_id=77, is_admin=False))
        await modal.on_submit(inter2)
        report_mod_ch.send.assert_awaited_once()
        sent_embed = report_mod_ch.send.call_args.kwargs["embed"]
        fields = {f.name: f.value for f in sent_embed.fields}
        self.assertEqual(fields["件名・対象"], "テスト件名")
        self.assertEqual(fields["詳しい内容"], "詳細な報告内容")


if __name__ == "__main__":
    unittest.main()