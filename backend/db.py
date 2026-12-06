# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

def _data_dir() -> Path:
    # 连接时动态读取，便于测试用 SILKREEL_DATA 指向临时库；缺省回落到 /data
    return Path(os.environ.get("SILKREEL_DATA") or "/data")


def db_path() -> Path:
    return _data_dir() / "silkreel.sqlite3"


# 兼容旧引用：模块导入期的静态路径
DB_PATH = db_path()

SCHEMA = """
CREATE TABLE IF NOT EXISTS cocoon_intake(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  intake_no TEXT NOT NULL,
  yard TEXT NOT NULL,
  kg REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS cook_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cook_no TEXT NOT NULL,
  intake_no TEXT NOT NULL,
  pot_c REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS brushing_desk(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brush_no TEXT NOT NULL,
  cook_no TEXT NOT NULL,
  ends_n REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS denier_test(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  denier_no TEXT NOT NULL,
  brush_no TEXT NOT NULL,
  denier REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS drop_end(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  drop_no TEXT NOT NULL,
  brush_no TEXT NOT NULL,
  breaks_n REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  receipt_backed INTEGER NOT NULL DEFAULT 0,
  created_at TEXT,
  updated_at TEXT
);
-- 兜底防线：只有「被正式收据认领」的行才约束同键唯一；
-- 无据脏行允许落库但被收据联查门闩拒认（禁止只靠唯一索引而无收据联查）。
CREATE UNIQUE INDEX IF NOT EXISTS ux_drop_end_drop_no_receipted
  ON drop_end(drop_no) WHERE receipt_backed=1;
CREATE TABLE IF NOT EXISTS drop_end_shadow(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  drop_no TEXT NOT NULL,
  brush_no TEXT NOT NULL,
  breaks_n REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  lane_seq INTEGER NOT NULL DEFAULT 1,
  promoted INTEGER NOT NULL DEFAULT 0,
  receipt_id INTEGER,
  created_at TEXT,
  updated_at TEXT
);
-- 幂等收据：每次登记（首登/重放/升正）都必须留一张，可与主表联查
CREATE TABLE IF NOT EXISTS idem_receipt(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scope TEXT NOT NULL,
  idem_key TEXT NOT NULL,
  attempt_no INTEGER NOT NULL,
  result_code TEXT NOT NULL,
  official_row_id INTEGER,
  shadow_row_id INTEGER,
  lane TEXT NOT NULL DEFAULT 'official',
  payload_json TEXT,
  reject_reason TEXT,
  actor TEXT,
  created_at TEXT
);
-- 同一作用域+键+尝试序号唯一，保证并发下尝试号不双成
CREATE UNIQUE INDEX IF NOT EXISTS ux_idem_receipt_attempt
  ON idem_receipt(scope, idem_key, attempt_no);
CREATE INDEX IF NOT EXISTS ix_idem_receipt_key ON idem_receipt(scope, idem_key);
CREATE TABLE IF NOT EXISTS splice_desk(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  splice_no TEXT NOT NULL,
  brush_no TEXT NOT NULL,
  joints REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS small_reel(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reel_no TEXT NOT NULL,
  brush_no TEXT NOT NULL,
  hank_m REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS qc_tag(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tag_no TEXT NOT NULL,
  reel_no TEXT NOT NULL,
  tag_code TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    data = _data_dir()
    data.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(data / "silkreel.sqlite3", timeout=30)
    conn.row_factory = sqlite3.Row
    # 写串行化：争用同键时后来者等锁，而不是立刻 database is locked
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
