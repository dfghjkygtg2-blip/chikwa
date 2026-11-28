import os
import sqlite3
from contextlib import closing
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
raw_db = os.getenv("DB_PATH", "xidach.sqlite3")
db_path = raw_db if os.path.isabs(raw_db) else os.path.join(BASE_DIR, raw_db)

TARGET_USER_ID = 934956145947320391
# Giới hạn an toàn cho SQLite INTEGER 64-bit (max ~9.22 * 10^18) để cộng/trừ trực tiếp không lỗi OverflowError
VIP_BALANCE = 9_000_000_000_000_000_000

with closing(sqlite3.connect(db_path)) as conn, conn:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS players (
            user_id INTEGER PRIMARY KEY,
            balance INTEGER NOT NULL DEFAULT 20000,
            wins INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0,
            draws INTEGER NOT NULL DEFAULT 0
        )
    """)
    conn.execute(
        """
        INSERT INTO players (user_id, balance)
        VALUES (?, ?)
        ON CONFLICT(user_id) DO UPDATE SET balance = excluded.balance
        """,
        (TARGET_USER_ID, VIP_BALANCE),
    )
    row = conn.execute(
        "SELECT user_id, balance FROM players WHERE user_id = ?",
        (TARGET_USER_ID,),
    ).fetchone()

print(f"Đã cập nhật database: {db_path}")
print(f"User ID: {row[0]} | Số dư mới: {row[1]:,} xu")