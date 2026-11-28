import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).with_name("xidach.sqlite3")
DEFAULT_START_BALANCE = 10000

conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
conn.execute("PRAGMA journal_mode=WAL;")
conn.execute("PRAGMA busy_timeout=30000;")


def init_db():
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS players (
            user_id INTEGER PRIMARY KEY,
            balance INTEGER NOT NULL DEFAULT 10000,
            wins INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0,
            draws INTEGER NOT NULL DEFAULT 0,
            last_daily INTEGER NOT NULL DEFAULT 0,
            is_vip INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    existing_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(players)").fetchall()
    }
    if "last_daily" not in existing_cols:
        conn.execute("ALTER TABLE players ADD COLUMN last_daily INTEGER NOT NULL DEFAULT 0")
    if "is_vip" not in existing_cols:
        conn.execute("ALTER TABLE players ADD COLUMN is_vip INTEGER NOT NULL DEFAULT 0")
    conn.commit()


init_db()


def ensure_player(user_id: int):
    conn.execute(
        "INSERT OR IGNORE INTO players (user_id, balance) VALUES (?, ?)",
        (int(user_id), DEFAULT_START_BALANCE),
    )
    conn.commit()


def get_player(user_id: int) -> tuple[int, int, int, int]:
    """Trả về (balance, wins, losses, draws)."""
    ensure_player(user_id)
    row = conn.execute(
        "SELECT balance, wins, losses, draws FROM players WHERE user_id = ?",
        (int(user_id),),
    ).fetchone()
    if row is None:
        return (DEFAULT_START_BALANCE, 0, 0, 0)
    return (int(row[0]), int(row[1]), int(row[2]), int(row[3]))


def get_balance(user_id: int) -> int:
    return get_player(user_id)[0]


def change_balance(user_id: int, delta: int) -> int:
    """Cộng/trừ xu (cho phép số âm)."""
    ensure_player(user_id)
    conn.execute(
        "UPDATE players SET balance = balance + ? WHERE user_id = ?",
        (int(delta), int(user_id)),
    )
    conn.commit()
    return get_balance(user_id)


def set_balance(user_id: int, amount: int) -> int:
    """Đặt trực tiếp số dư (cho phép số âm)."""
    ensure_player(user_id)
    conn.execute(
        "UPDATE players SET balance = ? WHERE user_id = ?",
        (int(amount), int(user_id)),
    )
    conn.commit()
    return get_balance(user_id)


def is_negative_balance(user_id: int) -> bool:
    """Trả về True nếu tài khoản đang có số dư âm (< 0)."""
    return get_balance(user_id) < 0


def record_result(user_id: int, outcome: str):
    ensure_player(user_id)
    col_map = {"win": "wins", "loss": "losses", "draw": "draws"}
    col = col_map.get(outcome)
    if not col:
        return
    conn.execute(
        f"UPDATE players SET {col} = {col} + 1 WHERE user_id = ?",
        (int(user_id),),
    )
    conn.commit()


def get_last_daily(user_id: int) -> int:
    ensure_player(user_id)
    row = conn.execute(
        "SELECT last_daily FROM players WHERE user_id = ?",
        (int(user_id),),
    ).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def update_daily(user_id: int, timestamp: int):
    ensure_player(user_id)
    conn.execute(
        "UPDATE players SET last_daily = ? WHERE user_id = ?",
        (int(timestamp), int(user_id)),
    )
    conn.commit()


def set_vip(user_id: int, vip_status: int = 1):
    ensure_player(user_id)
    conn.execute(
        "UPDATE players SET is_vip = ? WHERE user_id = ?",
        (int(vip_status), int(user_id)),
    )
    conn.commit()


def is_vip(user_id: int) -> bool:
    ensure_player(user_id)
    row = conn.execute(
        "SELECT is_vip FROM players WHERE user_id = ?",
        (int(user_id),),
    ).fetchone()
    return bool(row and int(row[0]) == 1)


def get_top_players(limit: int = 10) -> list[tuple[int, int, int, int, int]]:
    rows = conn.execute(
        "SELECT user_id, balance, wins, losses, draws FROM players ORDER BY balance DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    return [(int(r[0]), int(r[1]), int(r[2]), int(r[3]), int(r[4])) for r in rows]
