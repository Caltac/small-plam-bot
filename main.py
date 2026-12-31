import os
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

# === .envファイルから設定を読み込む ===
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
MOD_CHANNEL_ID_STR = os.getenv("MOD_CHANNEL_ID")

if not TOKEN or not MOD_CHANNEL_ID_STR:
    raise ValueError(".envファイルに DISCORD_TOKEN と MOD_CHANNEL_ID を設定してください。")

# 読み込むCogのリスト
INITIAL_EXTENSIONS = [
    "cogs.absence",
    "cogs.report",
]


class MyBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        # 各機能（Cog）を読み込む
        for extension in INITIAL_EXTENSIONS:
            await self.load_extension(extension)

        # スラッシュコマンドをDiscordに同期（必ずload_extensionの後に実行）
        await self.tree.sync()

    async def on_ready(self):
        print(f"ログインしました: {self.user} (ID: {self.user.id})")


bot = MyBot()


# === Cog再読み込み用スラッシュコマンド（管理者のみ） ===
@bot.tree.command(name="reload", description="指定した機能（Cog）を再読み込みします")
@app_commands.default_permissions(administrator=True)
@app_commands.describe(target="再読み込みする対象を選択してください")
@app_commands.choices(
    target=[
        app_commands.Choice(name="すべて (all)", value="all"),
        app_commands.Choice(name="共闘枠参加申請 (cogs.absence)", value="cogs.absence"),
        app_commands.Choice(name="問題通報 (cogs.report)", value="cogs.report"),
    ]
)
async def reload_cog(
    interaction: discord.Interaction,
    target: app_commands.Choice[str],
):
    # 処理に少し時間がかかる場合があるため先に応答を保留（本人だけに見える）
    await interaction.response.defer(ephemeral=True)

    targets = INITIAL_EXTENSIONS if target.value == "all" else [target.value]
    results = []

    for ext in targets:
        try:
            await bot.reload_extension(ext)
            results.append(f"✅ `{ext}` を再読み込みしました。")
        except Exception as e:
            results.append(f"❌ `{ext}` の再読み込みに失敗しました:\n```py\n{e}\n```")

    # コマンド定義の変更も反映させるため再同期
    try:
        await bot.tree.sync()
        results.append("🔄 スラッシュコマンドを同期しました。")
    except Exception as e:
        results.append(f"⚠️ コマンド同期に失敗しました: `{e}`")

    await interaction.followup.send("\n".join(results), ephemeral=True)


bot.run(TOKEN)
