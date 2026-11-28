import io
import random
from dataclasses import dataclass, field
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

from database import change_balance, ensure_player, get_balance, is_negative_balance, record_result

MIN_BET = 1
MAX_BET = 10_000_000
MAX_PLAYERS = 5
MAX_CHOICES = 3

ITEMS = [
    ("bau", "BẦU", "#16A34A", "#DCFCE7"),
    ("cua", "CUA", "#DC2626", "#FEE2E2"),
    ("tom", "TÔM", "#EA580C", "#FFEDD5"),
    ("ca", "CÁ", "#0284C7", "#E0F2FE"),
    ("ga", "GÀ", "#CA8A04", "#FEF9C3"),
    ("nai", "NAI", "#9333EA", "#F3E8FF"),
]
ITEM_MAP: dict[str, tuple[str, str, str]] = {
    key: (label, accent, soft) for key, label, accent, soft in ITEMS
}
ITEM_KEYS = [key for key, _, _, _ in ITEMS]


def get_item_label(key: str) -> str:
    info = ITEM_MAP.get(key)
    if not info:
        return key.upper()
    label = info[0]
    if str(label).startswith("#"):
        for k, lbl, _, _ in ITEMS:
            if k == key:
                return lbl
    return str(label)


def format_player_bets_summary(player: "BCPlayer") -> str:
    if not player.bets:
        return "Chưa đặt con nào."
    parts = [f"**{get_item_label(k)}**: `{amt:,} xu`" for k, amt in player.bets.items()]
    status = "✅ Đã Cược xong" if player.done else "⏳ Chưa bấm Cược xong"
    return f"{', '.join(parts)} · Tổng: **{player.total_bet():,} xu** ({status})"


def is_dealer_out_of_money(host_id: int) -> bool:
    return get_balance(host_id) <= 0


# ---------- Vẽ bàn Bầu Cua & đĩa lắc bằng Pillow ----------
def _load_font(size: int, bold: bool = False):
    candidates = [
        "arialbd.ttf" if bold else "arial.ttf",
        "segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _draw_symbol(draw_ctx: ImageDraw.ImageDraw, key: str, cx: int, cy: int, size: int = 34):
    if key == "bau":
        draw_ctx.ellipse([cx - size // 2, cy - size // 4, cx + size // 2, cy + size // 2 + 4], fill="#15803D", outline="#052E16", width=2)
        draw_ctx.ellipse([cx - size // 3, cy - size // 2 - 6, cx + size // 3, cy + 2], fill="#16A34A", outline="#052E16", width=2)
        draw_ctx.line([(cx, cy - size // 2 - 6), (cx + 5, cy - size // 2 - 13)], fill="#713F12", width=3)
    elif key == "cua":
        draw_ctx.ellipse([cx - size // 2, cy - size // 4, cx + size // 2, cy + size // 3], fill="#DC2626", outline="#450A0A", width=2)
        draw_ctx.line([(cx - size // 2 - 8, cy - size // 2), (cx - size // 3, cy - size // 4)], fill="#991B1B", width=4)
        draw_ctx.line([(cx + size // 2 + 8, cy - size // 2), (cx + size // 3, cy - size // 4)], fill="#991B1B", width=4)
        for offset in (-12, -4, 4, 12):
            draw_ctx.line([(cx + offset, cy + size // 3), (cx + offset * 1.3, cy + size // 2 + 8)], fill="#7F1D1D", width=2)
    elif key == "tom":
        draw_ctx.arc([cx - size // 2, cy - size // 3, cx + size // 2, cy + size // 2], start=190, end=350, fill="#EA580C", width=8)
        draw_ctx.ellipse([cx + size // 4 - 4, cy - size // 4 - 4, cx + size // 4 + 8, cy - size // 4 + 8], fill="#C2410C", outline="#431407", width=2)
        draw_ctx.line([(cx + size // 4 + 6, cy - size // 4), (cx + size // 2 + 10, cy - size // 2 - 6)], fill="#EA580C", width=2)
    elif key == "ca":
        draw_ctx.ellipse([cx - size // 2 + 4, cy - size // 4, cx + size // 3, cy + size // 4], fill="#0284C7", outline="#082F49", width=2)
        draw_ctx.polygon([(cx - size // 2 + 6, cy), (cx - size // 2 - 10, cy - 12), (cx - size // 2 - 10, cy + 12)], fill="#0369A1", outline="#082F49")
        draw_ctx.ellipse([cx + size // 5, cy - 5, cx + size // 5 + 4, cy - 1], fill="#FFFFFF")
    elif key == "ga":
        draw_ctx.ellipse([cx - size // 3, cy - size // 5, cx + size // 3, cy + size // 3], fill="#EAB308", outline="#422006", width=2)
        draw_ctx.ellipse([cx + size // 6, cy - size // 2, cx + size // 2, cy - 2], fill="#FACC15", outline="#422006", width=2)
        draw_ctx.polygon([(cx + size // 6, cy - size // 2 - 6), (cx + size // 4, cy - size // 2 - 1), (cx + size // 3, cy - size // 2 - 6)], fill="#DC2626")
        draw_ctx.polygon([(cx + size // 2, cy - 10), (cx + size // 2 + 8, cy - 7), (cx + size // 2, cy - 4)], fill="#EA580C")
    elif key == "nai":
        draw_ctx.ellipse([cx - size // 3, cy - size // 5, cx + size // 3, cy + size // 3], fill="#A855F7", outline="#3B0764", width=2)
        draw_ctx.line([(cx - 8, cy - size // 5), (cx - 14, cy - size // 2 - 8), (cx - 20, cy - size // 2 - 4)], fill="#6B21A8", width=3)
        draw_ctx.line([(cx + 8, cy - size // 5), (cx + 14, cy - size // 2 - 8), (cx + 20, cy - size // 2 - 4)], fill="#6B21A8", width=3)


def _draw_dice_box(draw_ctx: ImageDraw.ImageDraw, x: int, y: int, size: int, item_key: Optional[str], shaking: bool):
    draw_ctx.rounded_rectangle([x, y, x + size, y + size], radius=14, fill="#F8FAFC", outline="#CBD5E1", width=3)
    if shaking or item_key is None:
        draw_ctx.rounded_rectangle([x + 8, y + 8, x + size - 8, y + size - 8], radius=10, fill="#1E293B", outline="#F59E0B", width=2)
        f_q = _load_font(28, bold=True)
        txt = "?"
        bbox = draw_ctx.textbbox((0, 0), txt, font=f_q)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw_ctx.text((x + (size - tw) // 2, y + (size - th) // 2 - 2), txt, fill="#FBBF24", font=f_q)
        return

    label = get_item_label(item_key)
    _, accent, soft = ITEM_MAP[item_key]
    draw_ctx.rounded_rectangle([x + 6, y + 6, x + size - 6, y + size - 6], radius=10, fill=soft, outline=accent, width=2)
    _draw_symbol(draw_ctx, item_key, x + size // 2, y + size // 2 - 8, size=34)
    f_lbl = _load_font(15, bold=True)
    bbox = draw_ctx.textbbox((0, 0), label, font=f_lbl)
    tw = bbox[2] - bbox[0]
    draw_ctx.text((x + (size - tw) // 2, y + size - 24), label, fill=accent, font=f_lbl)


def render_baucua_image(bot, game: "BauCuaGame") -> io.BytesIO:
    player_rows = max(1, len(game.players))
    width = 920
    height = 500 + player_rows * 44

    img = Image.new("RGBA", (width, height), "#0B1120")
    ctx = ImageDraw.Draw(img)

    f_title = _load_font(26, bold=True)
    f_sub = _load_font(15, bold=False)
    f_section = _load_font(19, bold=True)
    f_cell_title = _load_font(18, bold=True)
    f_cell_bet = _load_font(14, bold=True)
    f_row = _load_font(15, bold=False)
    f_row_b = _load_font(15, bold=True)

    ctx.rounded_rectangle([24, 18, width - 24, 86], radius=14, fill="#111827", outline="#1E293B", width=2)
    ctx.text((42, 26), f"BẦU CUA TÔM CÁ · VÁN #{game.round_num}", fill="#F8FAFC", font=f_title)

    status_map = {
        "waiting": ("ĐANG NHẬN CƯỢC (TỐI ĐA 5 NGƯỜI · BẤM CƯỢC XONG ĐỂ CHỐT)", "#38BDF8"),
        "shaking": ("ĐĨA ĐANG XÓC — CHỜ NHÀ CÁI BẤM DỪNG", "#FBBF24"),
        "finished": ("ĐÃ MỞ ĐĨA & CHỐT KẾT QUẢ", "#4ADE80"),
        "ended": ("BÀN ĐÃ KẾT THÚC DO NHÀ CÁI HẾT TIỀN", "#F87171"),
    }
    st_text, st_color = status_map.get(game.phase, ("ĐANG CHỜ", "#38BDF8"))
    ctx.text((42, 58), st_text, fill=st_color, font=f_sub)

    host_user = bot.get_user(game.host_id)
    host_name = getattr(host_user, "display_name", host_user.name) if host_user else f"User_{game.host_id}"
    host_bal = get_balance(game.host_id)
    host_info = f"Nhà cái: {host_name} ({host_bal:,} xu)"
    hbbox = ctx.textbbox((0, 0), host_info, font=f_sub)
    ctx.text((width - 42 - (hbbox[2] - hbbox[0]), 42), host_info, fill="#CBD5E1", font=f_sub)

    ctx.rounded_rectangle([24, 100, width - 24, 212], radius=14, fill="#111827", outline="#1E293B", width=2)
    ctx.text((42, 110), "ĐĨA LẮC", fill="#F8FAFC", font=f_section)

    dice_size = 82
    dice_gap = 22
    total_dice_w = 3 * dice_size + 2 * dice_gap
    dice_start_x = (width - total_dice_w) // 2

    for i in range(3):
        key = game.dice[i] if (game.phase in ("finished", "ended") and len(game.dice) == 3) else None
        _draw_dice_box(
            ctx,
            dice_start_x + i * (dice_size + dice_gap),
            116,
            dice_size,
            key,
            shaking=(game.phase == "shaking"),
        )

    board_top = 226
    pad_x = 24
    col_gap = 14
    row_gap = 12
    cell_w = (width - 2 * pad_x - 2 * col_gap) // 3
    cell_h = 98

    totals_per_item = {k: 0 for k in ITEM_KEYS}
    if game.phase in ("finished", "ended"):
        for p in game.players.values():
            for k, amt in p.bets.items():
                totals_per_item[k] += amt

    for idx, (key, label, accent, soft) in enumerate(ITEMS):
        r = idx // 3
        c = idx % 3
        x0 = pad_x + c * (cell_w + col_gap)
        y0 = board_top + r * (cell_h + row_gap)
        x1 = x0 + cell_w
        y1 = y0 + cell_h

        hit_count = game.dice.count(key) if game.phase in ("finished", "ended") else 0
        border_col = "#22C55E" if hit_count > 0 else accent
        border_w = 3 if hit_count > 0 else 2

        ctx.rounded_rectangle([x0, y0, x1, y1], radius=12, fill="#111827", outline=border_col, width=border_w)
        ctx.rounded_rectangle([x0 + 10, y0 + 12, x0 + 78, y0 + cell_h - 12], radius=10, fill=soft)
        _draw_symbol(ctx, key, x0 + 44, y0 + cell_h // 2, size=32)

        ctx.text((x0 + 92, y0 + 18), label, fill="#F8FAFC", font=f_cell_title)
        if game.phase in ("finished", "ended"):
            total_amt = totals_per_item[key]
            bet_line = f"Tổng cược: {total_amt:,} xu" if total_amt > 0 else "Không có cược"
            ctx.text((x0 + 92, y0 + 48), bet_line, fill="#FACC15" if total_amt > 0 else "#94A3B8", font=f_cell_bet)
            if hit_count > 0:
                ctx.text((x0 + 92, y0 + 70), f"Ra x{hit_count}", fill="#4ADE80", font=f_cell_bet)
        else:
            ctx.text((x0 + 92, y0 + 48), "Đang ẩn cược", fill="#94A3B8", font=f_cell_bet)

    list_top = board_top + 2 * cell_h + row_gap + 14
    ctx.rounded_rectangle([24, list_top, width - 24, height - 20], radius=14, fill="#111827", outline="#1E293B", width=2)
    ctx.text((42, list_top + 12), f"NGƯỜI CHƠI ({len(game.players)}/{MAX_PLAYERS})", fill="#F8FAFC", font=f_section)

    ry = list_top + 44
    if not game.players:
        ctx.text((42, ry), "Chưa có người chơi nào trong bàn.", fill="#94A3B8", font=f_row)
    else:
        for uid, p in game.players.items():
            u = bot.get_user(uid)
            uname = getattr(u, "display_name", u.name) if u else f"User_{uid}"
            total_stake = p.total_bet()

            if len(p.bets) == 0:
                detail = "Chưa đặt cược (cần 1-3 con)"
                detail_col = "#FBBF24"
            elif p.done:
                detail = f"Cược xong · Tổng: {total_stake:,} xu"
                detail_col = "#4ADE80"
            else:
                detail = f"Đang cược · Tổng: {total_stake:,} xu (chưa bấm Cược xong)"
                detail_col = "#38BDF8"

            if game.phase in ("finished", "ended") and p.last_net is not None:
                sign = "+" if p.last_net > 0 else ""
                net_str = f" | {sign}{p.last_net:,} xu"
                net_col = "#4ADE80" if p.last_net > 0 else ("#F87171" if p.last_net < 0 else "#E2E8F0")
            else:
                net_str = ""
                net_col = "#CBD5E1"

            ctx.text((42, ry), f"• {uname}", fill="#F8FAFC", font=f_row_b)
            ctx.text((230, ry), detail, fill=detail_col, font=f_row)
            if net_str:
                ctx.text((width - 210, ry), net_str, fill=net_col, font=f_row_b)
            ry += 42

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def build_baucua_file(bot, game: "BauCuaGame") -> discord.File:
    return discord.File(render_baucua_image(bot, game), filename="ban_baucua.png")


# ---------- Trạng thái bàn Bầu Cua ----------
@dataclass
class BCPlayer:
    user_id: int
    bets: dict[str, int] = field(default_factory=dict)
    done: bool = False
    last_net: Optional[int] = None

    def total_bet(self) -> int:
        return sum(self.bets.values())


@dataclass
class BauCuaGame:
    channel_id: int
    host_id: int
    round_num: int = 1
    phase: str = "waiting"  # waiting | shaking | finished | ended
    players: dict[int, BCPlayer] = field(default_factory=dict)
    dice: list[str] = field(default_factory=list)
    last_summary: list[str] = field(default_factory=list)
    last_dealer_net: int = 0

    def all_players_ready(self) -> bool:
        if not self.players:
            return False
        return all(len(p.bets) >= 1 and p.done for p in self.players.values())

    def reset_next_round(self):
        self.round_num += 1
        self.phase = "waiting"
        self.dice = []
        self.last_summary = []
        self.last_dealer_net = 0
        for p in self.players.values():
            p.bets = {}
            p.done = False
            p.last_net = None


bc_games: dict[int, BauCuaGame] = {}


def create_bc_embed(game: BauCuaGame) -> discord.Embed:
    if game.phase == "waiting":
        ready_cnt = sum(1 for p in game.players.values() if len(p.bets) >= 1 and p.done)
        desc = (
            f"### VÁN #{game.round_num} — ĐANG NHẬN CƯỢC\n"
            f"• Tối đa **{MAX_PLAYERS} người chơi** đặt cược cùng lúc (1–3 con, mỗi con `1` – `{MAX_BET:,} xu`).\n"
            f"• Cược được giữ kín — bấm **Cược của tôi** để kiểm tra các con đã đặt.\n"
            f"• Sau khi đặt xong, bấm **Cược xong** (`{ready_cnt}/{len(game.players)}` người đã xác nhận).\n"
            f"• Khi tất cả đã bấm **Cược xong**, Nhà cái <@{game.host_id}> mới bấm **Xóc đĩa**."
        )
        color = discord.Color.teal()
    elif game.phase == "shaking":
        desc = (
            f"### VÁN #{game.round_num} — ĐĨA ĐANG XÓC\n"
            f"Đã khóa đặt cược. Chờ Nhà cái <@{game.host_id}> bấm **Dừng** để mở đĩa và tính tiền!"
        )
        color = discord.Color.gold()
    elif game.phase == "ended":
        dice_names = " - ".join(get_item_label(k) for k in game.dice) if game.dice else "Chưa mở"
        extra = ("\n" + "\n".join(game.last_summary)) if game.last_summary else ""
        desc = (
            f"### VÁN #{game.round_num} — KẾT THÚC BÀN\n"
            f"Kết quả: **{dice_names}**\n"
            f"⛔ **Nhà cái <@{game.host_id}> đã hết tiền (`<= 0 xu`), bàn chơi kết thúc!**{extra}"
        )
        color = discord.Color.red()
    else:
        dice_names = " - ".join(get_item_label(k) for k in game.dice)
        extra = ("\n" + "\n".join(game.last_summary)) if game.last_summary else ""
        desc = f"### VÁN #{game.round_num} — KẾT QUẢ: **{dice_names}**{extra}"
        color = discord.Color.green()

    embed = discord.Embed(title="🎲 BẦU CUA TÔM CÁ", description=desc, color=color)
    embed.set_image(url="attachment://ban_baucua.png")
    return embed


def create_round_result_embed(game: BauCuaGame, finished_round: int, dealer_broke: bool) -> discord.Embed:
    dice_names = " - ".join(get_item_label(k) for k in game.dice) if game.dice else "Không có"
    dealer_bal = get_balance(game.host_id)
    d_sign = "+" if game.last_dealer_net > 0 else ""

    lines = game.last_summary if game.last_summary else ["*Không có người chơi đặt cược trong ván này.*"]
    desc = (
        f"**Kết quả 3 mặt:** **{dice_names}**\n\n"
        f"**Chi tiết thắng / thua:**\n" + "\n".join(lines) + "\n\n"
        f"👑 **Nhà cái <@{game.host_id}>:** `{d_sign}{game.last_dealer_net:,} xu` · Số dư: **{dealer_bal:,} xu**"
    )
    if dealer_broke:
        desc += "\n⛔ **Nhà cái đã hết tiền (`<= 0 xu`) — bàn kết thúc.**"

    return discord.Embed(
        title=f"📣 KẾT QUẢ VÁN #{finished_round} — BẦU CUA TÔM CÁ",
        description=desc,
        color=discord.Color.red() if dealer_broke else discord.Color.gold(),
    )


def settle_baucua_round(game: BauCuaGame) -> bool:
    game.dice = [random.choice(ITEM_KEYS) for _ in range(3)]
    game.last_summary = []
    game.last_dealer_net = 0

    ensure_player(game.host_id)

    for uid, p in game.players.items():
        ensure_player(uid)
        total_stake = p.total_bet()
        if total_stake <= 0:
            p.last_net = 0
            continue

        total_payout_to_player = 0
        total_from_dealer = 0
        dealer_change = 0
        hit_parts = []
        bet_parts = [f"{get_item_label(k)}: {amt:,}" for k, amt in p.bets.items()]

        for key, stake in p.bets.items():
            count = game.dice.count(key)
            item_lbl = get_item_label(key)
            if count > 0:
                from_dealer = stake * count
                payout = stake + from_dealer
                total_from_dealer += from_dealer
                total_payout_to_player += payout
                dealer_change -= from_dealer
                hit_parts.append(f"{item_lbl} x{count} (nhận {payout:,} xu)")
            else:
                dealer_change += stake

        if total_payout_to_player > 0:
            change_balance(uid, total_payout_to_player)
        if dealer_change != 0:
            change_balance(game.host_id, dealer_change)
            game.last_dealer_net += dealer_change

        net = total_payout_to_player - total_stake
        p.last_net = net

        hit_note = f" [{', '.join(hit_parts)}]" if hit_parts else ""
        bet_note = f" *(đặt: {', '.join(bet_parts)})*" if bet_parts else ""
        if net > 0:
            record_result(uid, "win")
            game.last_summary.append(
                f"🏆 <@{uid}> thắng **+{net:,} xu** (nhận **{total_payout_to_player:,} xu**, cái thưởng **+{total_from_dealer:,} xu**){hit_note}{bet_note}"
            )
        elif net < 0:
            record_result(uid, "loss")
            game.last_summary.append(f"💸 <@{uid}> thua **{net:,} xu** (mất cược {total_stake:,} xu){hit_note}{bet_note}")
        else:
            record_result(uid, "draw")
            game.last_summary.append(f"🤝 <@{uid}> hòa (**0 xu**){hit_note}{bet_note}")

    dealer_broke = is_dealer_out_of_money(game.host_id)
    game.phase = "ended" if dealer_broke else "finished"
    return dealer_broke


def refund_all_waiting_bets(game: BauCuaGame):
    if game.phase == "waiting":
        for uid, p in game.players.items():
            refund = p.total_bet()
            if refund > 0:
                change_balance(uid, refund)
            p.bets.clear()
            p.done = False


async def _push_fresh_board_to_bottom(
    bot,
    channel: Optional[discord.abc.Messageable],
    old_message: Optional[discord.Message],
    game: BauCuaGame,
    view: Optional[discord.ui.View],
    content: Optional[str] = None,
):
    if old_message is not None:
        try:
            await old_message.delete()
        except discord.HTTPException:
            try:
                await old_message.edit(view=None)
            except discord.HTTPException:
                pass

    if channel is not None:
        try:
            await channel.send(
                content=content,
                embed=create_bc_embed(game),
                view=view,
                file=build_baucua_file(bot, game),
            )
        except discord.HTTPException:
            pass


# ---------- Modal nhập số tiền cho 1 con ----------
class BetAmountModal(discord.ui.Modal):
    amount_input = discord.ui.TextInput(
        label="Số xu đặt cho con này (1 - 10,000,000)",
        placeholder="Ví dụ: 30000",
        required=True,
        min_length=1,
        max_length=10,
    )

    def __init__(self, game: BauCuaGame, item_key: str):
        label = get_item_label(item_key)
        super().__init__(title=f"Đặt cược: {label}")
        self.game = game
        self.item_key = item_key

    async def on_submit(self, interaction: discord.Interaction):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game or game.phase != "waiting":
            await interaction.response.send_message("Bàn không còn ở giai đoạn đặt cược.", ephemeral=True)
            return

        if is_negative_balance(interaction.user.id):
            await interaction.response.send_message(
                "❌ Tài khoản của bạn đang bị **âm tiền**, không thể tham gia hoặc đặt cược.",
                ephemeral=True,
            )
            return

        if interaction.user.id not in game.players:
            await interaction.response.send_message("Hãy bấm **Tham gia bàn** trước khi đặt cược.", ephemeral=True)
            return

        raw = self.amount_input.value.strip().replace(",", "").replace(".", "")
        if not raw.isdigit():
            await interaction.response.send_message("Vui lòng nhập số nguyên hợp lệ.", ephemeral=True)
            return

        amount = int(raw)
        if amount < MIN_BET or amount > MAX_BET:
            await interaction.response.send_message(
                f"Số tiền phải nằm trong khoảng **{MIN_BET:,}** đến **{MAX_BET:,} xu**.",
                ephemeral=True,
            )
            return

        player = game.players[interaction.user.id]
        already_bet_this = player.bets.get(self.item_key, 0)

        if self.item_key not in player.bets and len(player.bets) >= MAX_CHOICES:
            await interaction.response.send_message(
                f"Bạn chỉ được chọn tối đa **{MAX_CHOICES} con** trong một ván!",
                ephemeral=True,
            )
            return

        current_bal = get_balance(interaction.user.id)
        available_bal = current_bal + already_bet_this

        if available_bal < amount:
            await interaction.response.send_message(
                f"Bạn không đủ xu (cần **{amount:,} xu**, khả dụng **{available_bal:,} xu**).",
                ephemeral=True,
            )
            return

        if already_bet_this > 0:
            change_balance(interaction.user.id, already_bet_this)

        change_balance(interaction.user.id, -amount)
        player.bets[self.item_key] = amount
        player.done = False

        item_label = get_item_label(self.item_key)
        bot = interaction.client
        await interaction.response.send_message(
            f"✅ Bạn đã đặt **{amount:,} xu** vào **{item_label}** "
            f"(đang chọn **{len(player.bets)}/{MAX_CHOICES} con**).\n"
            f"📌 **Cược hiện tại của bạn:** {format_player_bets_summary(player)}\n"
            f"Nhớ bấm **Cược xong** khi hoàn tất!",
            ephemeral=True,
        )
        if interaction.message is not None:
            try:
                await interaction.message.edit(
                    embed=create_bc_embed(game),
                    view=BauCuaView(game),
                    attachments=[build_baucua_file(bot, game)],
                )
            except discord.HTTPException:
                pass


class ChooseItemSelect(discord.ui.Select):
    def __init__(self, game: BauCuaGame):
        options = [
            discord.SelectOption(label=f"Chọn {label}", value=key, description=f"Đặt 1 - 10,000,000 xu vào {label}")
            for key, label, _, _ in ITEMS
        ]
        super().__init__(
            placeholder="Chọn 1 con (tối thiểu 1, tối đa 3 con) để nhập tiền...",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )
        self.game = game

    async def callback(self, interaction: discord.Interaction):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game or game.phase != "waiting":
            await interaction.response.send_message("Hiện không thể chọn con đặt cược.", ephemeral=True)
            return
        if is_negative_balance(interaction.user.id):
            await interaction.response.send_message(
                "❌ Tài khoản của bạn đang bị **âm tiền**, không thể tham gia hoặc đặt cược.",
                ephemeral=True,
            )
            return
        if interaction.user.id not in game.players:
            await interaction.response.send_message("Hãy bấm **Tham gia bàn** trước khi chọn con.", ephemeral=True)
            return

        chosen_key = self.values[0]
        player = game.players[interaction.user.id]
        if chosen_key not in player.bets and len(player.bets) >= MAX_CHOICES:
            await interaction.response.send_message(
                f"Bạn đã chọn đủ **{MAX_CHOICES} con** rồi. Hãy bấm **Xóa cược** nếu muốn đổi.",
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(BetAmountModal(game, chosen_key))


class BauCuaView(discord.ui.View):
    def __init__(self, game: BauCuaGame):
        super().__init__(timeout=600)
        self.game = game
        if game.phase == "waiting":
            self.add_item(ChooseItemSelect(game))
            self.shake_btn.disabled = not game.all_players_ready()

    @discord.ui.button(label="Tham gia bàn", style=discord.ButtonStyle.success, emoji="➕", row=1)
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game:
            await interaction.response.send_message("Bàn này không còn tồn tại.", ephemeral=True)
            return
        if game.phase != "waiting":
            await interaction.response.send_message("Ván đang chạy, vui lòng đợi ván sau.", ephemeral=True)
            return
        if is_negative_balance(interaction.user.id):
            await interaction.response.send_message(
                "❌ Tài khoản của bạn đang bị **âm tiền**, không thể tham gia trò chơi.",
                ephemeral=True,
            )
            return
        if interaction.user.id == game.host_id:
            await interaction.response.send_message("Bạn là Nhà cái của bàn này.", ephemeral=True)
            return
        if interaction.user.id not in game.players and len(game.players) >= MAX_PLAYERS:
            await interaction.response.send_message(f"Bàn đã đủ tối đa **{MAX_PLAYERS} người chơi**.", ephemeral=True)
            return

        if interaction.user.id not in game.players:
            game.players[interaction.user.id] = BCPlayer(user_id=interaction.user.id)

        bot = interaction.client
        await interaction.response.send_message(
            f"✅ Bạn đã vào bàn ({len(game.players)}/{MAX_PLAYERS} người)! Chọn **1–3 con** rồi bấm **Cược xong**.",
            ephemeral=True,
        )
        if interaction.message is not None:
            try:
                await interaction.message.edit(
                    embed=create_bc_embed(game),
                    view=BauCuaView(game),
                    attachments=[build_baucua_file(bot, game)],
                )
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Cược của tôi", style=discord.ButtonStyle.secondary, emoji="🧾", row=1)
    async def my_bets_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game:
            await interaction.response.send_message("Bàn này không còn tồn tại.", ephemeral=True)
            return
        player = game.players.get(interaction.user.id)
        if not player:
            await interaction.response.send_message("Bạn chưa tham gia bàn này.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"🧾 **Cược của bạn ở Ván #{game.round_num}:** {format_player_bets_summary(player)}",
            ephemeral=True,
        )

    @discord.ui.button(label="Cược xong", style=discord.ButtonStyle.success, emoji="✅", row=1)
    async def done_bet_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game or game.phase != "waiting":
            await interaction.response.send_message("Không thể xác nhận cược lúc này.", ephemeral=True)
            return
        player = game.players.get(interaction.user.id)
        if not player:
            await interaction.response.send_message("Bạn chưa tham gia bàn này.", ephemeral=True)
            return
        if len(player.bets) < 1:
            await interaction.response.send_message(
                "⚠️ Bạn phải đặt cược **ít nhất 1 con** (tối đa 3 con) trước khi bấm **Cược xong**.",
                ephemeral=True,
            )
            return

        player.done = True
        bot = interaction.client
        ready_msg = (
            " Tất cả người chơi đã **Cược xong** — Nhà cái có thể bấm **Xóc đĩa**!"
            if game.all_players_ready()
            else ""
        )
        await interaction.response.send_message(
            f"✅ Bạn đã xác nhận **Cược xong**: {format_player_bets_summary(player)}.{ready_msg}",
            ephemeral=True,
        )
        if interaction.message is not None:
            try:
                await interaction.message.edit(
                    embed=create_bc_embed(game),
                    view=BauCuaView(game),
                    attachments=[build_baucua_file(bot, game)],
                )
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Xóa cược", style=discord.ButtonStyle.secondary, emoji="🧹", row=2)
    async def clear_bet_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game or game.phase != "waiting":
            await interaction.response.send_message("Không thể xóa cược ở thời điểm này.", ephemeral=True)
            return
        player = game.players.get(interaction.user.id)
        if not player or not player.bets:
            await interaction.response.send_message("Bạn chưa đặt con nào.", ephemeral=True)
            return

        refund = player.total_bet()
        player.bets.clear()
        player.done = False
        change_balance(interaction.user.id, refund)

        bot = interaction.client
        await interaction.response.send_message(
            f"♻️ Đã hoàn lại **{refund:,} xu** và xóa các con đã chọn.",
            ephemeral=True,
        )
        if interaction.message is not None:
            try:
                await interaction.message.edit(
                    embed=create_bc_embed(game),
                    view=BauCuaView(game),
                    attachments=[build_baucua_file(bot, game)],
                )
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Xóc đĩa", style=discord.ButtonStyle.primary, emoji="🎲", row=2)
    async def shake_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game:
            await interaction.response.send_message("Bàn không còn tồn tại.", ephemeral=True)
            return
        if interaction.user.id != game.host_id:
            await interaction.response.send_message("Chỉ Nhà cái mới được bấm **Xóc đĩa**.", ephemeral=True)
            return
        if game.phase != "waiting":
            await interaction.response.send_message("Đĩa không ở trạng thái chờ xóc.", ephemeral=True)
            return

        if is_dealer_out_of_money(game.host_id):
            refund_all_waiting_bets(game)
            game.phase = "ended"
            bot = interaction.client
            bc_games.pop(interaction.channel_id, None)
            await interaction.response.send_message(
                "⛔ Nhà cái đã hết tiền (`<= 0 xu`), bàn Bầu Cua kết thúc và hoàn cược chờ.",
                ephemeral=False,
            )
            if interaction.message is not None:
                try:
                    await interaction.message.edit(
                        embed=create_bc_embed(game),
                        view=None,
                        attachments=[build_baucua_file(bot, game)],
                    )
                except discord.HTTPException:
                    pass
            return

        if not game.players:
            await interaction.response.send_message("Chưa có người chơi nào trong bàn.", ephemeral=True)
            return

        not_ready = [uid for uid, p in game.players.items() if len(p.bets) < 1 or not p.done]
        if not_ready:
            mentions = ", ".join(f"<@{u}>" for u in not_ready)
            await interaction.response.send_message(
                f"⚠️ Chưa thể xóc đĩa — cần tất cả đặt ít nhất 1 con và bấm **Cược xong**. Đang chờ: {mentions}.",
                ephemeral=True,
            )
            return

        game.phase = "shaking"
        bot = interaction.client
        await interaction.response.send_message("🎲 Nhà cái đã xóc đĩa! Khi nào sẵn sàng hãy bấm **Dừng**.", ephemeral=True)
        if interaction.message is not None:
            try:
                await interaction.message.edit(
                    embed=create_bc_embed(game),
                    view=StopShakeView(game),
                    attachments=[build_baucua_file(bot, game)],
                )
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Hủy bàn", style=discord.ButtonStyle.danger, emoji="🛑", row=2)
    async def cancel_table_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game:
            await interaction.response.send_message("Bàn này không còn tồn tại.", ephemeral=True)
            return
        if interaction.user.id != game.host_id:
            await interaction.response.send_message("Chỉ Nhà cái mới được bấm **Hủy bàn**.", ephemeral=True)
            return

        refund_all_waiting_bets(game)
        bc_games.pop(interaction.channel_id, None)
        await interaction.response.send_message("🗑️ Nhà cái đã hủy bàn và hoàn lại toàn bộ tiền cược đang chờ.", ephemeral=False)
        if interaction.message is not None:
            try:
                await interaction.message.edit(content="🗑️ **BÀN BẦU CUA ĐÃ BỊ HỦY.**", view=None)
            except discord.HTTPException:
                pass


class StopShakeView(discord.ui.View):
    def __init__(self, game: BauCuaGame):
        super().__init__(timeout=300)
        self.game = game

    @discord.ui.button(label="Dừng", style=discord.ButtonStyle.danger, emoji="🛑")
    async def stop_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game:
            await interaction.response.send_message("Bàn không còn tồn tại.", ephemeral=True)
            return
        if interaction.user.id != game.host_id:
            await interaction.response.send_message("Chỉ Nhà cái mới được bấm **Dừng** để mở đĩa.", ephemeral=True)
            return
        if game.phase != "shaking":
            await interaction.response.send_message("Đĩa chưa được xóc hoặc đã mở rồi.", ephemeral=True)
            return

        finished_round = game.round_num
        dealer_broke = settle_baucua_round(game)
        bot = interaction.client
        channel = interaction.channel
        old_msg = interaction.message

        await interaction.response.send_message("🛑 Đã mở đĩa, công bố kết quả và đẩy bàn xuống dưới!", ephemeral=True)

        if channel is not None:
            try:
                await channel.send(embed=create_round_result_embed(game, finished_round, dealer_broke))
            except discord.HTTPException:
                pass

        if dealer_broke:
            bc_games.pop(interaction.channel_id, None)
            await _push_fresh_board_to_bottom(
                bot,
                channel,
                old_msg,
                game,
                view=None,
                content=f"⛔ **Nhà cái <@{game.host_id}> đã hết tiền (`<= 0 xu`), bàn Bầu Cua kết thúc.**",
            )
            return

        await _push_fresh_board_to_bottom(
            bot,
            channel,
            old_msg,
            game,
            view=NextRoundView(game),
            content=f"🎲 **Tổng kết Ván #{finished_round}** — Nhà cái bấm **Ván mới** để đẩy bàn nhận cược xuống dưới hoặc **Đóng bàn**.",
        )


class NextRoundView(discord.ui.View):
    def __init__(self, game: BauCuaGame):
        super().__init__(timeout=300)
        self.game = game

    @discord.ui.button(label="Ván mới", style=discord.ButtonStyle.success, emoji="🔁")
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game:
            await interaction.response.send_message("Bàn không còn tồn tại.", ephemeral=True)
            return
        if interaction.user.id != game.host_id:
            await interaction.response.send_message("Chỉ Nhà cái mới được mở ván tiếp theo.", ephemeral=True)
            return

        bot = interaction.client
        channel = interaction.channel
        old_msg = interaction.message

        if is_dealer_out_of_money(game.host_id):
            game.phase = "ended"
            bc_games.pop(interaction.channel_id, None)
            await interaction.response.send_message(
                "⛔ Nhà cái đã hết tiền (`<= 0 xu`), không thể mở ván mới — bàn đã kết thúc.",
                ephemeral=True,
            )
            await _push_fresh_board_to_bottom(
                bot,
                channel,
                old_msg,
                game,
                view=None,
                content=f"⛔ **Nhà cái <@{game.host_id}> đã hết tiền, bàn Bầu Cua kết thúc.**",
            )
            return

        game.reset_next_round()
        await interaction.response.send_message(
            f"🔁 Đã đẩy **Ván #{game.round_num}** xuống dưới cùng!",
            ephemeral=True,
        )
        await _push_fresh_board_to_bottom(
            bot,
            channel,
            old_msg,
            game,
            view=BauCuaView(game),
            content=f"🎲 **Bắt đầu Ván #{game.round_num}!** Mời người chơi chọn con & đặt cược.",
        )

    @discord.ui.button(label="Đóng bàn", style=discord.ButtonStyle.danger, emoji="🗑️")
    async def close_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        game = bc_games.get(interaction.channel_id)
        if not game or game is not self.game:
            await interaction.response.send_message("Bàn không còn tồn tại.", ephemeral=True)
            return
        if interaction.user.id != game.host_id:
            await interaction.response.send_message("Chỉ Nhà cái mới được đóng bàn.", ephemeral=True)
            return

        bc_games.pop(interaction.channel_id, None)
        await interaction.response.send_message("🗑️ Đã đóng bàn Bầu Cua.", ephemeral=True)
        if interaction.message is not None:
            try:
                await interaction.message.edit(view=None)
            except discord.HTTPException:
                pass


class BauCua(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="taobaucua", description="Mở bàn Bầu Cua mới (bạn làm Nhà cái, tối đa 5 người chơi)")
    async def taobaucua(self, interaction: discord.Interaction):
        channel_id = interaction.channel_id
        if channel_id in bc_games:
            await interaction.response.send_message(
                "Kênh này đang có một bàn Bầu Cua rồi.", ephemeral=True
            )
            return

        if is_negative_balance(interaction.user.id):
            await interaction.response.send_message(
                "❌ Tài khoản của bạn đang bị **âm tiền**, không thể mở bàn mới.",
                ephemeral=True,
            )
            return

        ensure_player(interaction.user.id)
        if is_dealer_out_of_money(interaction.user.id):
            await interaction.response.send_message(
                "❌ Bạn cần có số dư dương (`> 0 xu`) để làm Nhà cái mở bàn Bầu Cua.",
                ephemeral=True,
            )
            return

        game = BauCuaGame(channel_id=channel_id, host_id=interaction.user.id)
        bc_games[channel_id] = game

        await interaction.response.send_message(
            embed=create_bc_embed(game),
            view=BauCuaView(game),
            file=build_baucua_file(self.bot, game),
        )

    @app_commands.command(name="huybaucua", description="Nhà cái hủy bàn Bầu Cua và hoàn tiền cược đang chờ")
    async def huybaucua(self, interaction: discord.Interaction):
        game = bc_games.get(interaction.channel_id)
        if not game:
            await interaction.response.send_message("Không có bàn Bầu Cua nào trong kênh này.", ephemeral=True)
            return
        if interaction.user.id != game.host_id:
            await interaction.response.send_message("Chỉ Nhà cái mới được hủy bàn.", ephemeral=True)
            return

        refund_all_waiting_bets(game)
        bc_games.pop(interaction.channel_id, None)
        await interaction.response.send_message("🗑️ Đã hủy bàn Bầu Cua.")


async def setup(bot: commands.Bot):
    await bot.add_cog(BauCua(bot))
