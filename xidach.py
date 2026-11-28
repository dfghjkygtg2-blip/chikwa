import io
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

from database import (
    change_balance,
    ensure_player,
    get_balance,
    is_negative_balance,
    record_result,
)

SUITS = ["♠", "♥", "♦", "♣"]
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
SUIT_TO_CODE = {"♠": "s", "♥": "h", "♦": "d", "♣": "c"}


def _resolve_cards_dir() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [
        here / "assets" / "chiikawa_cards",
        here / "casino" / "assets" / "chiikawa_cards",
        here / "chiikawa_cards",
    ]
    for path in candidates:
        if path.exists() and path.is_dir():
            return path
    return candidates[0]


CARDS_DIR = _resolve_cards_dir()
_CARD_SPRITE_CACHE: dict[str, Image.Image] = {}


def is_dealer_out_of_money(host_id: int) -> bool:
    return get_balance(host_id) <= 0


# ---------- Vẽ giao diện ảnh bàn Chiikawa & ghép 53 sprite PNG ----------
def _load_font(size: int, bold: bool = False):
    here = Path(__file__).resolve().parent
    candidates = [
        str(here / ("arialbd.ttf" if bold else "arial.ttf")),
        str(here / "segoeui.ttf"),
        "arialbd.ttf" if bold else "arial.ttf",
        "segoeui.ttf",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _find_back_file() -> Optional[Path]:
    for name in ("back.png", "back.PNG"):
        p = CARDS_DIR / name
        if p.exists():
            return p
    return None


def _get_card_sprite(card: Optional[str], w: int, h: int) -> Optional[Image.Image]:
    if card is None:
        cache_key = f"back_{w}x{h}"
        if cache_key not in _CARD_SPRITE_CACHE:
            back_path = _find_back_file()
            if back_path is None:
                return None
            with Image.open(back_path) as im:
                _CARD_SPRITE_CACHE[cache_key] = im.convert("RGBA").resize(
                    (w, h), Image.Resampling.LANCZOS
                )
        return _CARD_SPRITE_CACHE[cache_key]

    rank = card[:-1]
    suit_code = SUIT_TO_CODE.get(card[-1], "")
    if not suit_code:
        return None

    cache_key = f"{rank}{suit_code}_{w}x{h}"
    if cache_key not in _CARD_SPRITE_CACHE:
        img_path = CARDS_DIR / f"{rank}{suit_code}.png"
        if not img_path.exists():
            return None
        with Image.open(img_path) as im:
            _CARD_SPRITE_CACHE[cache_key] = im.convert("RGBA").resize(
                (w, h), Image.Resampling.LANCZOS
            )
    return _CARD_SPRITE_CACHE[cache_key]


def _draw_card(
    base_img: Image.Image,
    draw_ctx: ImageDraw.ImageDraw,
    x: int,
    y: int,
    card: Optional[str],
    w: int = 64,
    h: int = 92,
):
    sprite = _get_card_sprite(card, w, h)
    if sprite is not None:
        base_img.paste(sprite, (x, y), sprite)
        return

    draw_ctx.rounded_rectangle(
        [x, y, x + w, y + h], radius=10, fill="#FFFDF9", outline="#F9A8D4", width=2
    )
    if card is None:
        draw_ctx.rounded_rectangle(
            [x + 7, y + 7, x + w - 7, y + h - 7], radius=7, fill="#BAE6FD"
        )
        return

    rank = card[:-1]
    suit = card[-1]
    color = "#E11D48" if suit in ("♥", "♦") else "#334155"
    f_rank = _load_font(18, bold=True)
    draw_ctx.text((x + 10, y + 10), f"{rank}{suit}", fill=color, font=f_rank)


def render_table_image(
    bot,
    game: "Game",
    reveal_all: bool = False,
    viewer_id: Optional[int] = None,
) -> io.BytesIO:
    player_count = max(1, len(game.players))
    width = 860
    height = 250 + player_count * 125

    img = Image.new("RGBA", (width, height), "#FFF5F8")
    ctx = ImageDraw.Draw(img)

    ctx.rounded_rectangle(
        [14, 14, width - 14, height - 14],
        radius=22,
        fill="#EBF8FF",
        outline="#F9A8D4",
        width=3,
    )
    ctx.rounded_rectangle(
        [28, 26, width - 28, 174],
        radius=16,
        fill="#FFFDF9",
        outline="#BAE6FD",
        width=2,
    )

    f_section = _load_font(22, bold=True)
    f_name = _load_font(20, bold=True)
    f_points = _load_font(22, bold=True)
    f_sub = _load_font(15, bold=False)
    f_badge = _load_font(14, bold=True)

    can_see_dealer = reveal_all or (viewer_id is not None and viewer_id == game.host_id)

    dealer_title = (
        "NHÀ CÁI (BÀI CỦA BẠN)"
        if (viewer_id == game.host_id and not reveal_all)
        else "NHÀ CÁI"
    )
    tw = ctx.textbbox((0, 0), dealer_title, font=f_section)[2]
    ctx.text(((width - tw) // 2, 32), dealer_title, fill="#334155", font=f_section)

    dealer_cards = game.dealer.cards if game.dealer.cards else [None, None]
    card_w, card_h, gap = 64, 92, 14
    total_dealer_w = len(dealer_cards) * card_w + (len(dealer_cards) - 1) * gap
    start_x = (width - total_dealer_w) // 2

    for idx, c in enumerate(dealer_cards):
        show_card = c if can_see_dealer else None
        _draw_card(img, ctx, start_x + idx * (card_w + gap), 60, show_card, card_w, card_h)

    if can_see_dealer and game.dealer.cards:
        sub_dealer = f"{game.dealer.points()} nút ({game.dealer.kind().replace('_', ' ').title()})"
    else:
        sub_dealer = f"{len(dealer_cards)} lá · Mặt sau"
    sw = ctx.textbbox((0, 0), sub_dealer, font=f_sub)[2]
    ctx.text(((width - sw) // 2, 154), sub_dealer, fill="#64748B", font=f_sub)

    ctx.line([(36, 186), (width - 36, 186)], fill="#FBCFE8", width=2)
    ctx.text((36, 198), "NGƯỜI CHƠI", fill="#334155", font=f_section)

    current_uid = game.current_player()
    y_cursor = 232

    for uid, p in game.players.items():
        is_self = viewer_id is not None and uid == viewer_id
        can_see_player = reveal_all or p.revealed or is_self

        ctx.rounded_rectangle(
            [32, y_cursor - 4, width - 32, y_cursor + 112],
            radius=14,
            fill="#FEF9C3" if is_self and not reveal_all else "#FFFDF9",
            outline="#F59E0B" if is_self and not reveal_all else "#E2E8F0",
            width=2,
        )

        user = bot.get_user(uid)
        base_name = getattr(user, "display_name", user.name) if user else f"user_{uid}"
        display_name = f"@{base_name} (Bạn)" if is_self else f"@{base_name}"

        ctx.text((46, y_cursor + 2), display_name, fill="#1E293B", font=f_name)

        if uid == current_uid and not p.stood and not p.revealed:
            badge_text = "ĐẾN LƯỢT"
            badge_bg = "#DCFCE7"
            badge_fg = "#15803D"
        elif p.revealed:
            badge_text = "ĐÃ KHUI"
            badge_bg = "#F3E8FF"
            badge_fg = "#7E22CE"
        elif p.stood:
            badge_text = "ĐÃ DỪNG"
            badge_bg = "#DBEAFE"
            badge_fg = "#1D4ED8"
        else:
            badge_text = "ĐANG CHƠI"
            badge_bg = "#FCE7F3"
            badge_fg = "#BE185D"

        bw = ctx.textbbox((0, 0), badge_text, font=f_badge)[2] + 24
        ctx.rounded_rectangle(
            [width - 46 - bw, y_cursor + 2, width - 46, y_cursor + 30],
            radius=14,
            fill=badge_bg,
        )
        ctx.text((width - 46 - bw + 12, y_cursor + 8), badge_text, fill=badge_fg, font=f_badge)

        row_y = y_cursor + 32
        cards_to_draw = p.hand.cards if p.hand.cards else []

        for idx, c in enumerate(cards_to_draw):
            _draw_card(img, ctx, 46 + idx * 74, row_y, c if can_see_player else None, 64, 76)

        if cards_to_draw:
            pts_x = 46 + len(cards_to_draw) * 74 + 14
            if can_see_player:
                pts_label = f"{p.hand.points()} nút ({p.hand.kind().replace('_', ' ').title()})"
            else:
                pts_label = f"{len(cards_to_draw)} lá · Mặt sau"
            ctx.text((pts_x, row_y + 8), pts_label, fill="#D97706", font=f_points)
            ctx.text((pts_x, row_y + 40), f"Cược: {p.bet:,} xu", fill="#64748B", font=f_sub)

        y_cursor += 125

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def build_board_file(
    bot,
    game: "Game",
    reveal_all: bool = False,
    viewer_id: Optional[int] = None,
    filename: str = "ban_xidach.png",
) -> discord.File:
    return discord.File(
        render_table_image(bot, game, reveal_all=reveal_all, viewer_id=viewer_id),
        filename=filename,
    )


# ---------- An toàn Interaction ----------
async def safe_reply(
    interaction: discord.Interaction,
    content: Optional[str] = None,
    *,
    embed: Optional[discord.Embed] = None,
    view: Optional[discord.ui.View] = None,
    file: Optional[discord.File] = None,
    ephemeral: bool = False,
):
    kwargs = {}
    if content is not None:
        kwargs["content"] = content
    if embed is not None:
        kwargs["embed"] = embed
    if view is not None:
        kwargs["view"] = view
    if file is not None:
        kwargs["file"] = file

    try:
        if not interaction.response.is_done():
            await interaction.response.send_message(ephemeral=ephemeral, **kwargs)
        else:
            await interaction.followup.send(ephemeral=ephemeral, **kwargs)
    except discord.NotFound:
        if not ephemeral and interaction.channel is not None:
            try:
                await interaction.channel.send(**kwargs)
            except discord.HTTPException:
                pass
    except discord.HTTPException:
        pass


async def safe_edit_message(
    interaction: discord.Interaction,
    content: Optional[str] = None,
    *,
    embed: Optional[discord.Embed] = None,
    view: Optional[discord.ui.View] = None,
    attachments: Optional[list[discord.File]] = None,
):
    if interaction.message is None:
        return
    kwargs = {}
    if content is not None:
        kwargs["content"] = content
    if embed is not None:
        kwargs["embed"] = embed
    if view is not None:
        kwargs["view"] = view
    if attachments is not None:
        kwargs["attachments"] = attachments

    try:
        if not interaction.response.is_done():
            await interaction.response.edit_message(**kwargs)
        else:
            await interaction.message.edit(**kwargs)
    except discord.NotFound:
        pass
    except discord.HTTPException:
        pass


async def move_board_to_bottom(
    bot,
    interaction: discord.Interaction,
    game: "Game",
    view: discord.ui.View,
    content: Optional[str] = None,
):
    """Xóa hoặc gỡ nút ở tin nhắn bàn cũ rồi gửi bàn mới xuống cuối kênh."""
    old_msg = interaction.message
    channel = interaction.channel
    if old_msg is not None:
        try:
            await old_msg.delete()
        except discord.HTTPException:
            try:
                await old_msg.edit(view=None)
            except discord.HTTPException:
                pass

    if channel is not None:
        try:
            await channel.send(
                content=content,
                embed=create_game_embed(game),
                view=view,
                file=build_board_file(bot, game, reveal_all=False),
            )
        except discord.HTTPException:
            pass


# ---------- Hiển thị lá bài ----------
def get_card_display(card: str) -> str:
    rank = card[:-1]
    suit = card[-1]
    space = "\u2003"
    return f"{space}[ **{rank}** {suit} ]{space}"


def get_cards_display(cards: list[str]) -> str:
    if not cards:
        return "*Chưa có bài*"
    return "".join(get_card_display(c) for c in cards)


def build_pov_embed(
    bot,
    game: "Game",
    viewer_id: int,
    extra_notice: Optional[str] = None,
) -> discord.Embed:
    if viewer_id == game.host_id:
        hand = game.dealer
        pts = hand.points()
        kind_label = hand.kind().replace("_", " ").title()
        role_title = "👑 GÓC NHÌN NHÀ CÁI"
        desc = (
            f"**Bài của bạn (Nhà cái):** {get_cards_display(hand.cards)}\n"
            f"**Số nút:** **{pts} nút** · *{kind_label}*\n"
            f"*Bài của các người chơi khác trên ảnh dưới đang để mặt sau (trừ người đã khui).*"
        )
    else:
        player = game.players[viewer_id]
        hand = player.hand
        pts = hand.points()
        kind_label = hand.kind().replace("_", " ").title()
        role_title = "🃏 GÓC NHÌN CỦA BẠN"
        desc = (
            f"**Bài của bạn:** {get_cards_display(hand.cards)}\n"
            f"**Số nút:** **{pts} nút** · *{kind_label}*\n"
            f"*Bài của Nhà cái và các người chơi khác trên ảnh dưới đều đang để mặt sau.*"
        )

    if extra_notice:
        desc = f"{extra_notice}\n\n{desc}"

    embed = discord.Embed(title=role_title, description=desc, color=discord.Color.pink())
    embed.set_image(url="attachment://goc_nhin_xidach.png")
    return embed


async def send_pov_view(
    bot,
    interaction: discord.Interaction,
    game: "Game",
    viewer_id: int,
    extra_notice: Optional[str] = None,
):
    await safe_reply(
        interaction,
        embed=build_pov_embed(bot, game, viewer_id, extra_notice=extra_notice),
        file=build_board_file(
            bot, game, reveal_all=False, viewer_id=viewer_id, filename="goc_nhin_xidach.png"
        ),
        ephemeral=True,
    )


@dataclass
class Hand:
    cards: list[str] = field(default_factory=list)

    def points(self) -> int:
        total = 0
        aces = 0
        for card in self.cards:
            rank = card[:-1]
            if rank == "A":
                total += 11
                aces += 1
            elif rank in ("J", "Q", "K"):
                total += 10
            else:
                total += int(rank)
        while total > 21 and aces:
            total -= 10
            aces -= 1
        return total

    def label(self) -> str:
        return " ".join(self.cards) if self.cards else "Chưa chia"

    def kind(self) -> str:
        if len(self.cards) == 2 and all(c.startswith("A") for c in self.cards):
            return "xi_ban"
        if len(self.cards) == 2:
            ranks = [c[:-1] for c in self.cards]
            if "A" in ranks and any(r in ("10", "J", "Q", "K") for r in ranks):
                return "xi_dach"
        if len(self.cards) == 5 and self.points() <= 21:
            return "ngu_linh"
        if self.points() > 21:
            return "quac"
        return "thuong"

    def strength(self):
        order = {"quac": 0, "thuong": 1, "ngu_linh": 2, "xi_dach": 3, "xi_ban": 4}
        return (order[self.kind()], self.points())


@dataclass
class PlayerState:
    user_id: int
    bet: int
    hand: Hand = field(default_factory=Hand)
    stood: bool = False
    paid: bool = False
    revealed: bool = False
    outcome_text: str = ""
    dealer_delta: int = 0


@dataclass
class Game:
    channel_id: int
    host_id: int
    bet: int
    round_num: int = 1
    players: dict[int, PlayerState] = field(default_factory=dict)
    deck: list[str] = field(default_factory=list)
    dealer: Hand = field(default_factory=Hand)
    started: bool = False
    dealer_stood: bool = False
    turn_order: list[int] = field(default_factory=list)
    turn_index: int = 0

    def current_player(self) -> Optional[int]:
        if self.turn_index >= len(self.turn_order):
            return None
        return self.turn_order[self.turn_index]

    def reset_for_next_round(self):
        self.round_num += 1
        self.deck = []
        self.dealer = Hand()
        self.started = False
        self.dealer_stood = False
        self.turn_order = []
        self.turn_index = 0
        for p in self.players.values():
            p.hand = Hand()
            p.stood = False
            p.paid = False
            p.revealed = False
            p.outcome_text = ""
            p.dealer_delta = 0


games: dict[int, Game] = {}


def new_deck():
    cards = [f"{rank}{suit}" for suit in SUITS for rank in RANKS]
    random.shuffle(cards)
    return cards


def draw(hand: Hand, deck: list[str]):
    hand.cards.append(deck.pop())


def is_busted(hand: Hand):
    return hand.points() > 21


def get_player_name_by_id(bot, user_id: int) -> str:
    user = bot.get_user(user_id)
    if user:
        return getattr(user, "display_name", user.name)
    return f"User_{user_id}"


def refund_unstarted_bets(game: Game):
    if not game.started:
        for uid, player in game.players.items():
            if player.paid:
                change_balance(uid, player.bet)
                player.paid = False


async def end_table_dealer_broke(
    bot,
    interaction: discord.Interaction,
    game: Game,
    extra_embed: Optional[discord.Embed] = None,
    extra_file: Optional[discord.File] = None,
):
    refund_unstarted_bets(game)
    games.pop(game.channel_id, None)
    dealer_bal = get_balance(game.host_id)
    msg = f"⛔ **Nhà cái <@{game.host_id}> đã hết tiền (`{dealer_bal:,} xu`), bàn Xì Dách kết thúc!**"

    if extra_embed is not None:
        await safe_reply(interaction, content=msg, embed=extra_embed, file=extra_file)
    else:
        await safe_reply(interaction, content=msg)

    if interaction.message is not None:
        try:
            await interaction.message.edit(view=None)
        except discord.HTTPException:
            pass


def process_reveal(game: Game, uid: int) -> str:
    player = game.players[uid]
    if player.revealed:
        return ""

    ps = player.hand
    player_kind = ps.kind()
    p_strength = ps.strength()
    dealer_strength = game.dealer.strength()

    result = "loss"
    if is_busted(ps) and is_busted(game.dealer):
        result = "draw"
    elif is_busted(ps):
        result = "loss"
    elif is_busted(game.dealer):
        result = "win"
    elif p_strength > dealer_strength:
        result = "win"
    elif p_strength == dealer_strength:
        result = "draw"

    if result == "win":
        if player_kind == "xi_ban":
            total_return = player.bet * 4
            outcome = f"🏆 **THẮNG XÌ BÀN** `(nhận {total_return:,} xu)`"
        elif player_kind in ("xi_dach", "ngu_linh"):
            total_return = player.bet * 3
            outcome = f"🏆 **THẮNG {player_kind.replace('_', ' ').upper()}** `(nhận {total_return:,} xu)`"
        else:
            total_return = player.bet * 2
            outcome = f"🏆 **THẮNG** `(nhận {total_return:,} xu)`"

        change_balance(uid, total_return)
        dealer_delta = player.bet - total_return
        change_balance(game.host_id, dealer_delta)
        player.dealer_delta = dealer_delta
        record_result(uid, "win")

    elif result == "draw":
        change_balance(uid, player.bet)
        record_result(uid, "draw")
        outcome = f"🤝 **HÒA** `(hoàn {player.bet:,} xu)`"
        player.dealer_delta = 0

    else:
        change_balance(game.host_id, player.bet)
        record_result(uid, "loss")
        outcome = f"💸 **THUA** `(-{player.bet:,} xu)`"
        player.dealer_delta = player.bet

    player.revealed = True
    player.outcome_text = outcome
    return outcome


def create_lobby_embed(game: Game) -> discord.Embed:
    dealer_bal = get_balance(game.host_id)
    embed = discord.Embed(
        title="♠ BLACKJACK 21",
        description=(
            f"### BÀN CHƠI VÁN #{game.round_num}\n"
            "Bấm **Tham gia** để vào bàn, **Rời bàn** nếu muốn nghỉ. "
            "Nhà cái bấm **Bắt đầu chia bài** để chơi hoặc **Hủy bàn** để giải tán."
        ),
        color=discord.Color.dark_blue(),
    )
    embed.add_field(name="👑 Nhà cái", value=f"<@{game.host_id}> (`{dealer_bal:,} xu`)", inline=True)
    embed.add_field(name="💰 Tiền cược", value=f"**{game.bet:,} xu**", inline=True)

    player_list = "\n".join(f"• <@{uid}>" for uid in game.players) if game.players else "*Chưa có ai tham gia*"
    embed.add_field(name=f"👥 Người chơi ({len(game.players)}/6)", value=player_list, inline=False)
    return embed


def create_game_embed(game: Game) -> discord.Embed:
    embed = discord.Embed(
        title="♠ BLACKJACK 21",
        color=discord.Color.dark_purple(),
    )
    current = game.current_player()
    if current:
        embed.description = (
            f"🔴 **ĐANG DIỄN RA (VÁN #{game.round_num})**\n"
            f"Lượt của <@{current}> · *Bấm **Xem bài của bạn** để xem số nút & bài riêng*"
        )
    else:
        embed.description = (
            f"🔴 **ĐANG DIỄN RA (VÁN #{game.round_num})**\n"
            f"Chờ nhà cái <@{game.host_id}> khui bài hoặc chốt kết quả"
        )
    embed.set_image(url="attachment://ban_xidach.png")
    return embed


def create_final_embed(bot, game: Game) -> discord.Embed:
    dealer_delta_total = sum(p.dealer_delta for p in game.players.values())
    sign = "+" if dealer_delta_total > 0 else ""
    dealer_bal = get_balance(game.host_id)

    embed = discord.Embed(
        title="🏁 KẾT QUẢ CHUNG CUỘC",
        description=(
            f"### VÁN #{game.round_num} KẾT THÚC\n"
            f"**Nhà cái ({get_player_name_by_id(bot, game.host_id)}):** {get_cards_display(game.dealer.cards)} — "
            f"**{game.dealer.points()} nút** ({game.dealer.kind().replace('_', ' ').title()})"
        ),
        color=discord.Color.gold(),
    )
    embed.set_image(url="attachment://ban_xidach.png")

    for uid, player in game.players.items():
        cards_show = get_cards_display(player.hand.cards)
        embed.add_field(
            name=f"👤 {get_player_name_by_id(bot, uid)}",
            value=f"{cards_show} (**{player.hand.points()} nút**)\n➔ {player.outcome_text}",
            inline=False,
        )

    embed.add_field(
        name=f"👑 Biến động Nhà cái ({get_player_name_by_id(bot, game.host_id)})",
        value=f"Ván này: `{sign}{dealer_delta_total:,} xu` · Số dư hiện tại: **{dealer_bal:,} xu**",
        inline=False,
    )
    return embed


async def finish_round_and_reopen_lobby_custom(bot, interaction: discord.Interaction, game: Game):
    finished_round = game.round_num
    for uid, p in game.players.items():
        if not p.revealed:
            process_reveal(game, uid)

    final_embed = create_final_embed(bot, game)
    final_file = build_board_file(bot, game, reveal_all=True)

    if interaction.message:
        try:
            await interaction.message.edit(view=None)
        except discord.HTTPException:
            pass

    if is_dealer_out_of_money(game.host_id):
        games.pop(game.channel_id, None)
        dealer_bal = get_balance(game.host_id)
        await safe_reply(
            interaction,
            content=f"🏁 **KẾT QUẢ VÁN #{finished_round}** · ⛔ **Nhà cái đã hết tiền (`{dealer_bal:,} xu`), bàn Xì Dách kết thúc!**",
            embed=final_embed,
            file=final_file,
        )
        return

    await safe_reply(
        interaction,
        content=f"🏁 **KẾT QUẢ VÁN #{finished_round}**",
        embed=final_embed,
        file=final_file,
    )

    game.reset_for_next_round()
    if interaction.channel is not None:
        try:
            await interaction.channel.send(embed=create_lobby_embed(game), view=LobbyView(game))
        except discord.HTTPException:
            pass


async def handle_join_game(interaction: discord.Interaction, game: Game, edit_lobby_msg: bool = False):
    if game.started:
        await safe_reply(interaction, "Ván bài đang diễn ra, vui lòng đợi ván sau!", ephemeral=True)
        return
    if is_negative_balance(interaction.user.id):
        await safe_reply(
            interaction,
            "❌ Tài khoản của bạn đang bị **âm tiền**, không thể tham gia bất kỳ trò chơi nào.",
            ephemeral=True,
        )
        return
    if interaction.user.id == game.host_id:
        await safe_reply(interaction, "Bạn đang làm nhà cái của bàn này rồi.", ephemeral=True)
        return
    if interaction.user.id in game.players:
        await safe_reply(interaction, "Bạn đã ngồi trong bàn rồi!", ephemeral=True)
        return
    if len(game.players) >= 6:
        await safe_reply(interaction, "Bàn đã đủ tối đa 6 người chơi.", ephemeral=True)
        return

    ensure_player(interaction.user.id)
    balance = get_balance(interaction.user.id)
    if balance < game.bet:
        await safe_reply(
            interaction,
            f"Bạn cần **{game.bet:,} xu** nhưng hiện chỉ có **{balance:,} xu**.",
            ephemeral=True,
        )
        return

    change_balance(interaction.user.id, -game.bet)
    game.players[interaction.user.id] = PlayerState(
        user_id=interaction.user.id, bet=game.bet, paid=True
    )

    if edit_lobby_msg and interaction.message:
        await safe_edit_message(interaction, embed=create_lobby_embed(game), view=LobbyView(game))
        await safe_reply(
            interaction,
            f"✅ {interaction.user.mention} đã vào bàn (đã trừ **{game.bet:,} xu**).",
            ephemeral=True,
        )
    else:
        await safe_reply(
            interaction,
            f"✅ {interaction.user.mention} đã tham gia bàn! Cược: **{game.bet:,} xu** ({len(game.players)}/6 người)."
        )


async def handle_leave_game(interaction: discord.Interaction, game: Game):
    if game.started:
        await safe_reply(interaction, "Ván đang đánh dở, không thể rời bàn lúc này.", ephemeral=True)
        return
    if interaction.user.id not in game.players:
        await safe_reply(interaction, "Bạn không có trong danh sách người chơi.", ephemeral=True)
        return

    ensure_player(interaction.user.id)
    player = game.players.pop(interaction.user.id)
    if player.paid:
        change_balance(interaction.user.id, player.bet)

    if interaction.message:
        await safe_edit_message(interaction, embed=create_lobby_embed(game), view=LobbyView(game))
        msg = "👋 Bạn đã rời bàn" + (f" và được hoàn lại **{player.bet:,} xu**." if player.paid else ".")
        await safe_reply(interaction, msg, ephemeral=True)
    else:
        await safe_reply(interaction, f"👋 <@{interaction.user.id}> đã rời bàn.")


async def handle_start_round(bot, interaction: discord.Interaction, game: Game, disable_lobby_msg: bool = False):
    if game.started:
        await safe_reply(interaction, "Ván này đã bắt đầu rồi.", ephemeral=True)
        return
    if interaction.user.id != game.host_id:
        await safe_reply(interaction, "Chỉ nhà cái mới được bắt đầu ván mới.", ephemeral=True)
        return
    if is_dealer_out_of_money(game.host_id):
        await end_table_dealer_broke(bot, interaction, game)
        return
    if not game.players:
        await safe_reply(interaction, "Cần ít nhất 1 người chơi ngoài nhà cái để bắt đầu.", ephemeral=True)
        return

    ensure_player(game.host_id)

    kicked_users = []
    for uid in list(game.players.keys()):
        p = game.players[uid]
        if not p.paid:
            bal = get_balance(uid)
            if bal < game.bet or bal < 0:
                game.players.pop(uid)
                kicked_users.append(uid)
            else:
                change_balance(uid, -game.bet)
                p.paid = True

    if kicked_users and interaction.channel is not None:
        kicked_str = ", ".join(f"<@{u}>" for u in kicked_users)
        try:
            await interaction.channel.send(
                f"⚠️ {kicked_str} không đủ **{game.bet:,} xu** (hoặc đang âm tiền) cho ván mới nên đã tự động rời bàn."
            )
        except discord.HTTPException:
            pass

    if not game.players:
        if disable_lobby_msg and interaction.message:
            await safe_edit_message(interaction, embed=create_lobby_embed(game), view=LobbyView(game))
        else:
            await safe_reply(interaction, "Không còn người chơi nào đủ xu để bắt đầu.", ephemeral=True)
        return

    if disable_lobby_msg and interaction.message:
        try:
            await interaction.message.edit(
                content=f"🔒 **VÁN #{game.round_num} ĐÃ CHỐT SỔ VÀ CHIA BÀI!**",
                embed=None,
                view=None,
            )
        except discord.HTTPException:
            pass

    game.started = True
    game.deck = new_deck()

    for _ in range(2):
        for player in game.players.values():
            draw(player.hand, game.deck)
        draw(game.dealer, game.deck)

    if game.dealer.kind() in ("xi_ban", "xi_dach"):
        kind_name = game.dealer.kind().replace("_", " ").upper()
        for uid in game.players:
            process_reveal(game, uid)

        final_embed = create_final_embed(bot, game)
        final_file = build_board_file(bot, game, reveal_all=True)

        if is_dealer_out_of_money(game.host_id):
            games.pop(game.channel_id, None)
            dealer_bal = get_balance(game.host_id)
            await safe_reply(
                interaction,
                content=f"⚡ **NHÀ CÁI CÓ {kind_name} NGAY TỪ ĐẦU** · ⛔ **Nhà cái hết tiền (`{dealer_bal:,} xu`), bàn kết thúc!**",
                embed=final_embed,
                file=final_file,
            )
            return

        await safe_reply(interaction, content=f"⚡ **NHÀ CÁI CÓ {kind_name} NGAY TỪ ĐẦU**", embed=final_embed, file=final_file)
        game.reset_for_next_round()
        if interaction.channel is not None:
            try:
                await interaction.channel.send(embed=create_lobby_embed(game), view=LobbyView(game))
            except discord.HTTPException:
                pass
        return

    game.turn_order = list(game.players.keys())
    for player in game.players.values():
        if player.hand.kind() in ("xi_ban", "xi_dach"):
            player.stood = True

    while game.turn_index < len(game.turn_order):
        uid = game.current_player()
        if uid is not None and not game.players[uid].stood:
            break
        game.turn_index += 1

    current_uid = game.current_player()
    board_file = build_board_file(bot, game, reveal_all=False)
    if current_uid is None:
        await safe_reply(interaction, embed=create_game_embed(game), view=DealerTurnView(bot, game), file=board_file)
    else:
        await safe_reply(interaction, embed=create_game_embed(game), view=PlayerTurnView(game, current_uid), file=board_file)

    await send_pov_view(bot, interaction, game, game.host_id)


async def handle_cancel_table(interaction: discord.Interaction, game: Game):
    if interaction.user.id != game.host_id:
        await safe_reply(interaction, "Chỉ nhà cái mới có quyền hủy bàn.", ephemeral=True)
        return
    if game.started:
        await safe_reply(
            interaction,
            "Ván bài đang diễn ra, không thể hủy ngang! Nếu có người treo máy hãy dùng `/boqua`.",
            ephemeral=True,
        )
        return

    refund_unstarted_bets(game)
    games.pop(game.channel_id, None)

    if interaction.message:
        try:
            await interaction.message.edit(
                content="🗑️ **BÀN XÌ DÁCH ĐÃ ĐƯỢC NHÀ CÁI HỦY.** Toàn bộ cược chờ đã được hoàn lại.",
                embed=None,
                view=None,
            )
        except discord.HTTPException:
            pass
    else:
        await safe_reply(interaction, "🗑️ Bàn đã hủy. Toàn bộ tiền cược chờ đã được hoàn lại.")


class LobbyView(discord.ui.View):
    def __init__(self, game: Game):
        super().__init__(timeout=600)
        self.game = game

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        game = games.get(interaction.channel_id)
        if not game or game is not self.game:
            await safe_reply(interaction, "Bàn này không còn tồn tại.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Tham gia", style=discord.ButtonStyle.success, emoji="➕")
    async def join_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await handle_join_game(interaction, self.game, edit_lobby_msg=True)

    @discord.ui.button(label="Rời bàn", style=discord.ButtonStyle.secondary, emoji="🚪")
    async def leave_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await handle_leave_game(interaction, self.game)

    @discord.ui.button(label="Bắt đầu chia bài", style=discord.ButtonStyle.primary, emoji="▶️")
    async def start_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await handle_start_round(interaction.client, interaction, self.game, disable_lobby_msg=True)

    @discord.ui.button(label="Hủy bàn", style=discord.ButtonStyle.danger, emoji="🛑")
    async def cancel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await handle_cancel_table(interaction, self.game)


class PlayerTurnView(discord.ui.View):
    def __init__(self, game: Game, target_user_id: int):
        super().__init__(timeout=180)
        self.game = game
        self.target_user_id = target_user_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        game = games.get(interaction.channel_id)
        if not game or not game.started:
            await safe_reply(interaction, "Ván này đã kết thúc.", ephemeral=True)
            return False
        if interaction.user.id not in game.players:
            await safe_reply(interaction, "Bạn không có bài trong ván này.", ephemeral=True)
            return False
        return True

    async def _can_act_on_turn(self, interaction: discord.Interaction) -> bool:
        game = self.game
        if interaction.user.id != self.target_user_id or game.current_player() != interaction.user.id:
            await safe_reply(interaction, "Chưa đến lượt bạn hoặc đây không phải lượt của bạn.", ephemeral=True)
            return False
        return True

    async def _disable_all(self, interaction: discord.Interaction):
        for item in self.children:
            item.disabled = True
        if interaction.message is not None:
            try:
                await interaction.message.edit(view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Xem bài của bạn", style=discord.ButtonStyle.success, emoji="👁️")
    async def view_hand_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await send_pov_view(interaction.client, interaction, self.game, interaction.user.id)

    @discord.ui.button(label="Rút bài", style=discord.ButtonStyle.primary, emoji="🃏")
    async def draw_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._can_act_on_turn(interaction):
            return

        bot = interaction.client
        game = self.game
        player = game.players[interaction.user.id]
        draw(player.hand, game.deck)
        pts = player.hand.points()

        if is_busted(player.hand):
            player.stood = True
            await self._disable_all(interaction)
            await send_pov_view(
                bot,
                interaction,
                game,
                interaction.user.id,
                extra_notice=f"💥 **Quắc!** Bạn hiện có **{pts} nút** và tự động dừng lượt.",
            )
            await advance_turn(bot, interaction, game)
        elif len(player.hand.cards) == 5:
            player.stood = True
            await self._disable_all(interaction)
            await send_pov_view(
                bot,
                interaction,
                game,
                interaction.user.id,
                extra_notice=f"✨ **Ngũ linh!** Bạn hiện có **{pts} nút** và tự động dừng lượt.",
            )
            await advance_turn(bot, interaction, game)
        else:
            await send_pov_view(
                bot,
                interaction,
                game,
                interaction.user.id,
                extra_notice=f"🃏 Bạn vừa rút bài — hiện có **{pts} nút**.",
            )
            await move_board_to_bottom(
                bot,
                interaction,
                game,
                view=PlayerTurnView(game, interaction.user.id),
                content=f"🃏 <@{interaction.user.id}> vừa rút bài (đang có **{pts} nút**). Lượt của <@{interaction.user.id}>.",
            )

    @discord.ui.button(label="Dừng", style=discord.ButtonStyle.secondary, emoji="✋")
    async def stand_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._can_act_on_turn(interaction):
            return

        bot = interaction.client
        game = self.game
        player = game.players[interaction.user.id]
        pts = player.hand.points()
        if pts < 16:
            await safe_reply(
                interaction,
                f"⚠️ Bạn mới có **{pts} nút** (dưới 16 nút). Hãy rút thêm!",
                ephemeral=True,
            )
            return

        player.stood = True
        await self._disable_all(interaction)
        await safe_reply(interaction, f"✋ Bạn đã dừng ở **{pts} nút**.", ephemeral=True)
        await advance_turn(bot, interaction, game)


class RevealSelect(discord.ui.Select):
    def __init__(self, bot, game: Game, options: list[discord.SelectOption]):
        super().__init__(placeholder="Chọn người chơi để khui bài...", min_values=1, max_values=1, options=options)
        self.bot = bot
        self.game = game

    async def callback(self, interaction: discord.Interaction):
        bot = interaction.client or self.bot
        uid = int(self.values[0])
        if uid not in self.game.players:
            await safe_reply(interaction, "Người chơi không còn trong ván.", ephemeral=True)
            return

        outcome = process_reveal(self.game, uid)
        player = self.game.players[uid]
        reveal_embed = discord.Embed(
            title=f"👁️ NHÀ CÁI KHUI BÀI: {get_player_name_by_id(bot, uid)}",
            description=(
                f"**Bài người chơi:** {get_cards_display(player.hand.cards)} (**{player.hand.points()} nút**)\n"
                f"**Bài nhà cái:** {get_cards_display(self.game.dealer.cards)} (**{self.game.dealer.points()} nút**)\n\n"
                f"{outcome}"
            ),
            color=discord.Color.orange(),
        )

        try:
            await interaction.response.defer()
        except discord.HTTPException:
            pass

        if interaction.channel is not None:
            try:
                await interaction.channel.send(embed=reveal_embed)
            except discord.HTTPException:
                pass

        if is_dealer_out_of_money(self.game.host_id):
            await finish_round_and_reopen_lobby_custom(bot, interaction, self.game)
            return

        all_revealed = all(p.revealed for p in self.game.players.values())
        if all_revealed:
            await finish_round_and_reopen_lobby_custom(bot, interaction, self.game)
        elif interaction.message is not None:
            try:
                await interaction.message.edit(
                    embed=create_game_embed(self.game),
                    view=DealerTurnView(bot, self.game),
                    attachments=[build_board_file(bot, self.game, reveal_all=False)],
                )
            except discord.HTTPException:
                pass


class DealerTurnView(discord.ui.View):
    def __init__(self, bot, game: Game):
        super().__init__(timeout=180)
        self.bot = bot
        self.game = game

        unrevealed = [uid for uid, p in game.players.items() if not p.revealed]
        if unrevealed:
            options = [discord.SelectOption(label=get_player_name_by_id(bot, uid), value=str(uid)) for uid in unrevealed]
            self.add_item(RevealSelect(bot, self.game, options))

        if game.dealer_stood or is_busted(game.dealer) or len(game.dealer.cards) == 5:
            self.draw_btn.disabled = True

        if game.dealer_stood:
            self.stand_btn.disabled = True

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        game = games.get(interaction.channel_id)
        if not game or not game.started:
            await safe_reply(interaction, "Ván này đã kết thúc.", ephemeral=True)
            return False
        if interaction.user.id != game.host_id:
            await safe_reply(interaction, "Chỉ nhà cái mới dùng được nút này.", ephemeral=True)
            return False
        if game.current_player() is not None:
            await safe_reply(interaction, "Người chơi chưa hoàn thành lượt.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Xem bài nhà cái", style=discord.ButtonStyle.success, emoji="👁️", row=1)
    async def dealer_view_hand_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await send_pov_view(interaction.client or self.bot, interaction, self.game, self.game.host_id)

    @discord.ui.button(label="Rút bài", style=discord.ButtonStyle.primary, emoji="🃏", row=1)
    async def draw_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot = interaction.client or self.bot
        game = self.game
        draw(game.dealer, game.deck)
        d_pts = game.dealer.points()

        if is_busted(game.dealer):
            game.dealer_stood = True
            await send_pov_view(
                bot,
                interaction,
                game,
                game.host_id,
                extra_notice=f"💥 Nhà cái đã **Quắc** (**{d_pts} nút**)! Hãy khui bài hoặc mở cả bàn.",
            )
            if interaction.message is not None:
                try:
                    await interaction.message.edit(
                        embed=create_game_embed(game),
                        view=DealerTurnView(bot, game),
                        attachments=[build_board_file(bot, game, reveal_all=False)],
                    )
                except discord.HTTPException:
                    pass
        elif len(game.dealer.cards) == 5:
            game.dealer_stood = True
            await send_pov_view(
                bot,
                interaction,
                game,
                game.host_id,
                extra_notice=f"✨ Nhà cái đạt **Ngũ linh** (**{d_pts} nút**)! Hãy khui bài hoặc mở cả bàn.",
            )
            if interaction.message is not None:
                try:
                    await interaction.message.edit(
                        embed=create_game_embed(game),
                        view=DealerTurnView(bot, game),
                        attachments=[build_board_file(bot, game, reveal_all=False)],
                    )
                except discord.HTTPException:
                    pass
        else:
            await send_pov_view(
                bot,
                interaction,
                game,
                game.host_id,
                extra_notice=f"🃏 Nhà cái vừa rút bài — hiện có **{d_pts} nút**.",
            )
            await move_board_to_bottom(
                bot,
                interaction,
                game,
                view=DealerTurnView(bot, game),
                content=f"🃏 Nhà cái <@{game.host_id}> vừa rút thêm 1 lá bài.",
            )

    @discord.ui.button(label="Dừng rút", style=discord.ButtonStyle.secondary, emoji="✋", row=1)
    async def stand_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot = interaction.client or self.bot
        self.game.dealer_stood = True
        await safe_reply(
            interaction,
            f"✋ Nhà cái đã dừng rút bài (**{self.game.dealer.points()} nút**). Hãy chọn người chơi để khui hoặc mở cả bàn.",
            ephemeral=True,
        )
        if interaction.message is not None:
            try:
                await interaction.message.edit(
                    embed=create_game_embed(self.game),
                    view=DealerTurnView(bot, self.game),
                    attachments=[build_board_file(bot, self.game, reveal_all=False)],
                )
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Mở cả bàn", style=discord.ButtonStyle.danger, emoji="🔓", row=2)
    async def reveal_all_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot = interaction.client or self.bot
        try:
            await interaction.response.defer()
        except discord.HTTPException:
            pass

        unrevealed = [uid for uid, p in self.game.players.items() if not p.revealed]
        if not unrevealed:
            await safe_reply(interaction, "Tất cả người chơi đã được khui bài.", ephemeral=True)
            return

        for uid in unrevealed:
            process_reveal(self.game, uid)

        await finish_round_and_reopen_lobby_custom(bot, interaction, self.game)


async def send_game_status(bot, interaction: discord.Interaction, game: Game):
    if game.started:
        current = game.current_player()
        board_file = build_board_file(bot, game, reveal_all=False)
        if current:
            await safe_reply(interaction, embed=create_game_embed(game), view=PlayerTurnView(game, current), file=board_file)
        else:
            await safe_reply(interaction, embed=create_game_embed(game), view=DealerTurnView(bot, game), file=board_file)
    else:
        await safe_reply(interaction, embed=create_lobby_embed(game), view=LobbyView(game))


async def advance_turn(bot, interaction: discord.Interaction, game: Game):
    game.turn_index += 1
    while game.turn_index < len(game.turn_order):
        uid = game.current_player()
        if uid is not None and not game.players[uid].stood:
            break
        game.turn_index += 1

    send_fn = interaction.followup.send if interaction.response.is_done() else interaction.channel.send
    try:
        if game.current_player() is None:
            await send_fn(
                content=f"🃏 Tất cả người chơi đã hoàn thành. Đến lượt nhà cái <@{game.host_id}>.",
                embed=create_game_embed(game),
                view=DealerTurnView(bot, game),
                file=build_board_file(bot, game, reveal_all=False),
            )
        else:
            next_uid = game.current_player()
            await send_fn(
                content=f"👉 Đến lượt <@{next_uid}>.",
                embed=create_game_embed(game),
                view=PlayerTurnView(game, next_uid),
                file=build_board_file(bot, game, reveal_all=False),
            )
    except (discord.NotFound, discord.HTTPException):
        if interaction.channel is not None:
            try:
                if game.current_player() is None:
                    await interaction.channel.send(
                        content=f"🃏 Tất cả người chơi đã hoàn thành. Đến lượt nhà cái <@{game.host_id}>.",
                        embed=create_game_embed(game),
                        view=DealerTurnView(bot, game),
                        file=build_board_file(bot, game, reveal_all=False),
                    )
                else:
                    next_uid = game.current_player()
                    await interaction.channel.send(
                        content=f"👉 Đến lượt <@{next_uid}>.",
                        embed=create_game_embed(game),
                        view=PlayerTurnView(game, next_uid),
                        file=build_board_file(bot, game, reveal_all=False),
                    )
            except discord.HTTPException:
                pass


class XiDach(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="taoban", description="Mở bàn Xì Dách mới (chủ bàn làm nhà cái)")
    @app_commands.describe(cuoc="Số xu mỗi người chơi cược (tối thiểu 10, tối đa 100 triệu)")
    async def taoban(self, interaction: discord.Interaction, cuoc: app_commands.Range[int, 10, 100000000]):
        channel_id = interaction.channel_id
        if channel_id in games:
            await safe_reply(
                interaction,
                "Kênh này đang có một bàn Xì Dách rồi. Dùng `/trangthai` để gọi lại bảng nút bấm.",
                ephemeral=True,
            )
            return

        if is_negative_balance(interaction.user.id):
            await safe_reply(
                interaction,
                "❌ Tài khoản của bạn đang bị **âm tiền**, không thể tạo bàn chơi mới.",
                ephemeral=True,
            )
            return

        ensure_player(interaction.user.id)
        if is_dealer_out_of_money(interaction.user.id):
            await safe_reply(
                interaction,
                "❌ Bạn cần có số dư dương (`> 0 xu`) để làm nhà cái mở bàn Xì Dách.",
                ephemeral=True,
            )
            return

        game = Game(channel_id=channel_id, host_id=interaction.user.id, bet=cuoc)
        games[channel_id] = game
        await safe_reply(interaction, embed=create_lobby_embed(game), view=LobbyView(game))

    @app_commands.command(name="thamgia", description="Tham gia bàn Xì Dách đang mở trong kênh")
    async def thamgia(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game:
            await safe_reply(interaction, "Không có bàn nào đang mở trong kênh này.", ephemeral=True)
            return
        await handle_join_game(interaction, game, edit_lobby_msg=False)

    @app_commands.command(name="batdau", description="Nhà cái bắt đầu chia bài")
    async def batdau(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game:
            await safe_reply(interaction, "Không có bàn nào trong kênh này.", ephemeral=True)
            return
        await handle_start_round(self.bot, interaction, game, disable_lobby_msg=False)

    @app_commands.command(name="trangthai", description="Xem trạng thái bàn chơi và gọi lại nút bấm")
    async def trangthai(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game:
            await safe_reply(interaction, "Kênh này hiện không có bàn Xì Dách nào.", ephemeral=True)
            return
        await send_game_status(self.bot, interaction, game)

    @app_commands.command(name="bai", description="Xem bài và số nút riêng của bạn")
    async def bai(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game or not game.started or interaction.user.id not in game.players:
            await safe_reply(interaction, "Bạn không có bài trong ván đang diễn ra.", ephemeral=True)
            return
        await send_pov_view(self.bot, interaction, game, interaction.user.id)

    @app_commands.command(name="nhacai_bai", description="Nhà cái xem bài và số nút riêng của mình")
    async def nhacai_bai(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game or not game.started or interaction.user.id != game.host_id:
            await safe_reply(
                interaction,
                "Chỉ nhà cái của ván đang diễn ra mới dùng được lệnh này.",
                ephemeral=True,
            )
            return
        await send_pov_view(self.bot, interaction, game, game.host_id)

    @app_commands.command(name="rut", description="Rút thêm một lá bài")
    async def rut(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game or not game.started:
            await safe_reply(interaction, "Hiện không có ván đang chơi.", ephemeral=True)
            return
        if game.current_player() != interaction.user.id:
            await safe_reply(interaction, "Chưa đến lượt bạn.", ephemeral=True)
            return

        player = game.players[interaction.user.id]
        draw(player.hand, game.deck)
        pts = player.hand.points()

        if is_busted(player.hand):
            player.stood = True
            await send_pov_view(
                self.bot,
                interaction,
                game,
                interaction.user.id,
                extra_notice=f"💥 **Quắc!** Bạn hiện có **{pts} nút** và tự động dừng lượt.",
            )
            await advance_turn(self.bot, interaction, game)
        elif len(player.hand.cards) == 5:
            player.stood = True
            await send_pov_view(
                self.bot,
                interaction,
                game,
                interaction.user.id,
                extra_notice=f"✨ **Ngũ linh!** Bạn hiện có **{pts} nút** và tự động dừng lượt.",
            )
            await advance_turn(self.bot, interaction, game)
        else:
            await send_pov_view(
                self.bot,
                interaction,
                game,
                interaction.user.id,
                extra_notice=f"🃏 Bạn vừa rút bài — hiện có **{pts} nút**.",
            )

    @app_commands.command(name="dung", description="Dừng rút bài và giữ số nút hiện tại")
    async def dung(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game or not game.started:
            await safe_reply(interaction, "Hiện không có ván đang chơi.", ephemeral=True)
            return
        if game.current_player() != interaction.user.id:
            await safe_reply(interaction, "Chưa đến lượt bạn.", ephemeral=True)
            return

        player = game.players[interaction.user.id]
        pts = player.hand.points()
        if pts < 16:
            await safe_reply(
                interaction,
                f"⚠️ Bạn mới có **{pts} nút** (dưới 16 nút, chưa đủ tuổi). Hãy rút thêm!",
                ephemeral=True,
            )
            return

        player.stood = True
        await safe_reply(interaction, f"✋ Bạn đã dừng ở **{pts} nút**.", ephemeral=True)
        await advance_turn(self.bot, interaction, game)

    @app_commands.command(name="nhacai_rut", description="Nhà cái tự rút thêm một lá")
    async def nhacai_rut(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game or not game.started or interaction.user.id != game.host_id:
            await safe_reply(
                interaction,
                "Chỉ nhà cái của ván đang diễn ra mới dùng được lệnh này.",
                ephemeral=True,
            )
            return
        if game.current_player() is not None:
            await safe_reply(interaction, "Người chơi chưa hoàn thành lượt. Nhà cái chưa được rút.", ephemeral=True)
            return
        if game.dealer_stood:
            await safe_reply(interaction, "Nhà cái đã dừng rút bài.", ephemeral=True)
            return

        draw(game.dealer, game.deck)
        d_pts = game.dealer.points()

        if is_busted(game.dealer):
            game.dealer_stood = True
            await send_pov_view(
                self.bot,
                interaction,
                game,
                game.host_id,
                extra_notice=f"💥 Nhà cái đã **Quắc** (**{d_pts} nút**)! Hãy khui bài hoặc mở cả bàn.",
            )
            await finish_round_and_reopen_lobby_custom(self.bot, interaction, game)
        elif len(game.dealer.cards) == 5:
            game.dealer_stood = True
            await send_pov_view(
                self.bot,
                interaction,
                game,
                game.host_id,
                extra_notice=f"✨ Nhà cái đạt **Ngũ linh** (**{d_pts} nút**)! Hãy khui bài hoặc mở cả bàn.",
            )
            await finish_round_and_reopen_lobby_custom(self.bot, interaction, game)
        else:
            await send_pov_view(
                self.bot,
                interaction,
                game,
                game.host_id,
                extra_notice=f"🃏 Nhà cái vừa rút bài — hiện có **{d_pts} nút**.",
            )

    @app_commands.command(name="nhacai_dung", description="Nhà cái dừng rút và công bố kết quả")
    async def nhacai_dung(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game or not game.started or interaction.user.id != game.host_id:
            await safe_reply(
                interaction,
                "Chỉ nhà cái của ván đang diễn ra mới dùng được lệnh này.",
                ephemeral=True,
            )
            return
        if game.current_player() is not None:
            await safe_reply(interaction, "Người chơi chưa hoàn thành lượt. Nhà cái chưa được dừng.", ephemeral=True)
            return
        if game.dealer.points() < 15:
            await safe_reply(
                interaction,
                f"⚠️ Nhà cái mới có **{game.dealer.points()} nút** (dưới 15 nút, chưa đủ tuổi). Hãy dùng `/nhacai_rut`!",
                ephemeral=True,
            )
            return

        game.dealer_stood = True
        await safe_reply(interaction, "🏁 **Đã chốt bài và công bố kết quả ra kênh!**", ephemeral=True)
        await finish_round_and_reopen_lobby_custom(self.bot, interaction, game)

    @app_commands.command(name="boqua", description="Nhà cái bỏ qua lượt của người chơi đang bị treo (AFK)")
    async def boqua(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game or not game.started or interaction.user.id != game.host_id:
            await safe_reply(
                interaction,
                "Chỉ nhà cái của ván đang diễn ra mới dùng được lệnh này.",
                ephemeral=True,
            )
            return
        current = game.current_player()
        if current is None:
            await safe_reply(interaction, "Hiện không có người chơi nào đang trong lượt.", ephemeral=True)
            return

        game.players[current].stood = True
        await safe_reply(interaction, f"⏭️ Nhà cái đã bỏ qua lượt của <@{current}> (giữ nguyên bài hiện tại).")
        await advance_turn(self.bot, interaction, game)

    @app_commands.command(name="huyban", description="Chủ bàn hủy bàn đang chờ và hoàn cược")
    async def huyban(self, interaction: discord.Interaction):
        game = games.get(interaction.channel_id)
        if not game:
            await safe_reply(interaction, "Không có bàn nào trong kênh này.", ephemeral=True)
            return
        await handle_cancel_table(interaction, game)


async def setup(bot: commands.Bot):
    await bot.add_cog(XiDach(bot))
