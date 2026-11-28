import asyncio
import os
import threading

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from database import init_db, set_balance

# ---------- Web server Flask giữ bot hoạt động trên Web Service ----------
try:
    from flask import Flask

    app = Flask(__name__)

    @app.route("/")
    def home():
        return "Bot đang chạy!"

    @app.route("/health")
    def health():
        return "OK", 200

    def run_web():
        port = int(os.getenv("PORT", "8080"))
        try:
            app.run(host="0.0.0.0", port=port, use_reloader=False)
        except OSError as exc:
            print(f"⚠️ Không mở được Flask ở cổng {port}: {exc}")

    threading.Thread(target=run_web, daemon=True).start()
except ImportError:
    print("⚠️ Chưa cài flask — bỏ qua web server, bot Discord vẫn chạy bình thường.")

# ---------- Cấu hình Discord Bot ----------
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = 1575569261521408090
VIP_USER_ID = 934956145947320391
VIP_BALANCE = 9_000_000_000_000_000_000

if not TOKEN:
    raise RuntimeError("Thiếu DISCORD_TOKEN trong file .env")

intents = discord.Intents.default()
intents.members = True


class CasinoBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)
        self._loaded_once = False

    async def setup_hook(self):
        if self._loaded_once:
            return
        self._loaded_once = True

        # 1. Khởi tạo database tiền tệ chung & cập nhật số dư VIP cho terix
        try:
            init_db()
            print("✅ Đã khởi tạo database tiền tệ chung.")
            set_balance(VIP_USER_ID, VIP_BALANCE)
            print(f"✅ Đã cập nhật số dư VIP cho terix ({VIP_USER_ID}).")
        except Exception as exc:
            print(f"❌ Lỗi khởi tạo database / cập nhật VIP: {exc}")

        # 2. Nạp từng extension độc lập: game nào lỗi thì game kia vẫn chạy
        extensions = [
            ("economy", "Kinh tế chung"),
            ("xidach", "Xì Dách"),
            ("baucua", "Bầu Cua"),
        ]
        for ext_name, label in extensions:
            try:
                await self.load_extension(ext_name)
                print(f"✅ Đã tải thành công {label} ({ext_name}).")
            except Exception as exc:
                print(f"❌ Lỗi khi tải {label} ({ext_name}): {type(exc).__name__}: {exc}")

        # 3. Đồng bộ slash command lên server
        try:
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            print(f"🔄 Đã đồng bộ {len(synced)} lệnh lên Server.")
        except Exception as exc:
            print(f"❌ Lỗi đồng bộ slash command: {type(exc).__name__}: {exc}")


bot = CasinoBot()


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    original = getattr(error, "original", error)
    cmd_name = getattr(interaction.command, "name", "unknown")
    print(f"⚠️ Lỗi lệnh /{cmd_name}: {type(original).__name__}: {original}")
    msg = "❌ Đã xảy ra lỗi khi xử lý lệnh này. Vui lòng thử lại sau."
    try:
        if not interaction.response.is_done():
            await interaction.response.send_message(msg, ephemeral=True)
        else:
            await interaction.followup.send(msg, ephemeral=True)
    except discord.HTTPException:
        pass


@bot.event
async def on_ready():
    print(f"Đã đăng nhập {bot.user}")


async def main():
    async with bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Đã dừng bot.")