import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from database import (
    DB_PATH,
    change_balance,
    ensure_player,
    get_last_daily,
    get_player,
    update_daily,
)

MAX_TRANSFER_AMOUNT = 10_000_000_000  # Tối đa 10 tỷ xu
DAILY_REWARD = 10_000  # Nhận 10,000 xu mỗi 24 giờ


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def _execute_transfer(sender_id: int, receiver_id: int, amount: int) -> tuple[bool, int]:
    ensure_player(sender_id)
    ensure_player(receiver_id)
    with closing(_connect()) as conn, conn:
        row = conn.execute(
            "SELECT balance FROM players WHERE user_id = ?",
            (int(sender_id),),
        ).fetchone()
        sender_bal = int(row[0]) if row else 0
        if sender_bal < amount:
            return False, sender_bal

        conn.execute(
            "UPDATE players SET balance = balance - ? WHERE user_id = ?",
            (int(amount), int(sender_id)),
        )
        conn.execute(
            "UPDATE players SET balance = balance + ? WHERE user_id = ?",
            (int(amount), int(receiver_id)),
        )
        new_row = conn.execute(
            "SELECT balance FROM players WHERE user_id = ?",
            (int(sender_id),),
        ).fetchone()
        return True, int(new_row[0]) if new_row else sender_bal - amount


class ConfirmTransferView(discord.ui.View):
    def __init__(self, sender_id: int, recipient: discord.Member, amount: int):
        super().__init__(timeout=60)
        self.sender_id = sender_id
        self.recipient = recipient
        self.amount = amount

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.sender_id:
            await interaction.response.send_message(
                "Đây không phải giao dịch của bạn.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Xác nhận", style=discord.ButtonStyle.success, emoji="✅")
    async def confirm_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        ok, new_bal = _execute_transfer(self.sender_id, self.recipient.id, self.amount)
        if not ok:
            await interaction.response.edit_message(
                content=(
                    f"❌ Giao dịch thất bại: bạn chỉ còn **{new_bal:,} xu**, "
                    f"không đủ để chuyển **{self.amount:,} xu**."
                ),
                embed=None,
                view=None,
            )
            return

        await interaction.response.edit_message(
            content=(
                f"💸 **Chuyển tiền thành công!**\n"
                f"Bạn đã chuyển **{self.amount:,} xu** cho {self.recipient.mention}.\n"
                f"Số dư còn lại của bạn: **{new_bal:,} xu**."
            ),
            embed=None,
            view=None,
        )

        if interaction.channel is not None:
            public_embed = discord.Embed(
                title="💸 GIAO DỊCH CHUYỂN TIỀN",
                description=(
                    f"**Người gửi:** {interaction.user.mention}\n"
                    f"**Người nhận:** {self.recipient.mention}\n"
                    f"**Số tiền:** **{self.amount:,} xu**"
                ),
                color=discord.Color.green(),
            )
            try:
                await interaction.channel.send(embed=public_embed)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Hủy", style=discord.ButtonStyle.danger, emoji="❌")
    async def cancel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            content="❌ Đã hủy giao dịch chuyển tiền.",
            embed=None,
            view=None,
        )


class Economy(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="huongdan", description="Xem hướng dẫn sử dụng các lệnh của bot")
    async def huongdan(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="📖 HƯỚNG DẪN SỬ DỤNG BOT",
            description="Danh sách các lệnh dùng chung và mini-game hiện có.",
            color=discord.Color.blue(),
        )
        embed.add_field(
            name="💰 LỆNH KINH TẾ CHUNG",
            value=(
                "`/balance` - Xem số dư xu và thành tích.\n"
                f"`/daily` - Nhận {DAILY_REWARD:,} xu miễn phí mỗi 24 giờ.\n"
                "`/top [kieu]` - Xem bảng xếp hạng (Giàu nhất / Thắng nhiều).\n"
                "`/chuyentien [nguoinhan] [sotien]` - Chuyển xu cho người khác (tối đa 10 tỷ)."
            ),
            inline=False,
        )
        embed.add_field(
            name="🎮 MINI-GAME",
            value=(
                "**Xì Dách:** `/taoban`, `/thamgia`, `/batdau`, `/rut`, `/dung`, `/trangthai`\n"
                "**Bầu Cua:** Các lệnh của Bầu Cua đều dùng chung ví xu này."
            ),
            inline=False,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="balance", description="Xem số dư xu của bạn")
    async def balance(self, interaction: discord.Interaction):
        bal, wins, losses, draws = get_player(interaction.user.id)
        await interaction.response.send_message(
            f"💰 {interaction.user.mention}\n"
            f"Số dư: **{bal:,} xu**\n"
            f"Thắng: {wins} · Thua: {losses} · Hòa: {draws}",
            ephemeral=True,
        )

    @app_commands.command(name="daily", description="Nhận 10,000 xu miễn phí mỗi 24 giờ")
    async def daily(self, interaction: discord.Interaction):
        now_dt = datetime.now(timezone.utc)
        now_ts = int(now_dt.timestamp())
        last_ts = get_last_daily(interaction.user.id)

        if last_ts > 0:
            elapsed = now_ts - last_ts
            cooldown = int(timedelta(hours=24).total_seconds())
            if elapsed < cooldown:
                remain = cooldown - elapsed
                hours, remainder = divmod(remain, 3600)
                minutes, _ = divmod(remainder, 60)
                await interaction.response.send_message(
                    f"Bạn đã nhận xu trong 24 giờ qua rồi. Vui lòng quay lại sau **{hours} giờ {minutes} phút** nữa!",
                    ephemeral=True,
                )
                return

        update_daily(interaction.user.id, now_ts)
        bal = change_balance(interaction.user.id, DAILY_REWARD)
        await interaction.response.send_message(
            f"🎁 Bạn nhận được **{DAILY_REWARD:,} xu**! Số dư: **{bal:,} xu**."
        )

    @app_commands.command(name="chuyentien", description="Chuyển xu cho người chơi khác")
    @app_commands.describe(
        nguoinhan="Người bạn muốn chuyển xu",
        sotien="Số xu muốn chuyển (tối đa 10 tỷ)",
    )
    async def chuyentien(
        self,
        interaction: discord.Interaction,
        nguoinhan: discord.Member,
        sotien: app_commands.Range[int, 1, MAX_TRANSFER_AMOUNT],
    ):
        if nguoinhan.id == interaction.user.id:
            await interaction.response.send_message(
                "Bạn không thể tự chuyển tiền cho chính mình.", ephemeral=True
            )
            return
        if nguoinhan.bot:
            await interaction.response.send_message(
                "Bạn không thể chuyển tiền cho Bot.", ephemeral=True
            )
            return

        sender_bal = get_player(interaction.user.id)[0]
        if sender_bal < sotien:
            await interaction.response.send_message(
                f"Bạn chỉ có **{sender_bal:,} xu**, không đủ để chuyển **{sotien:,} xu**.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="💸 XÁC NHẬN CHUYỂN TIỀN",
            description=(
                f"**Người gửi:** {interaction.user.mention}\n"
                f"**Người nhận:** {nguoinhan.mention}\n"
                f"**Số tiền:** **{sotien:,} xu**\n\n"
                f"Số dư sau khi chuyển (dự kiến): **{sender_bal - sotien:,} xu**\n"
                f"*Bấm Xác nhận trong 60 giây để hoàn tất.*"
            ),
            color=discord.Color.blurple(),
        )
        await interaction.response.send_message(
            embed=embed,
            view=ConfirmTransferView(interaction.user.id, nguoinhan, int(sotien)),
            ephemeral=True,
        )

    @app_commands.command(name="top", description="Bảng xếp hạng người chơi")
    @app_commands.describe(kieu="Xếp theo số xu hoặc số ván thắng")
    @app_commands.choices(
        kieu=[
            app_commands.Choice(name="Giàu nhất", value="balance"),
            app_commands.Choice(name="Thắng nhiều nhất", value="wins"),
        ]
    )
    async def top(self, interaction: discord.Interaction, kieu: app_commands.Choice[str]):
        column = "balance" if kieu.value == "balance" else "wins"
        with closing(_connect()) as conn:
            rows = conn.execute(
                f"SELECT user_id, balance, wins FROM players ORDER BY {column} DESC LIMIT 10"
            ).fetchall()
        if not rows:
            await interaction.response.send_message("Chưa có dữ liệu xếp hạng.")
            return
        heading = "💰 **TOP 10 GIÀU NHẤT**" if column == "balance" else "🏆 **TOP 10 THẮNG NHIỀU NHẤT**"
        lines = [heading]
        for i, (uid, bal, wins) in enumerate(rows, 1):
            value = f"{bal:,} xu" if column == "balance" else f"{wins} trận thắng"
            lines.append(f"**{i}.** <@{uid}> — {value}")
        await interaction.response.send_message("\n".join(lines))


async def setup(bot: commands.Bot):
    await bot.add_cog(Economy(bot))
