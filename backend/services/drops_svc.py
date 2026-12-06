# -*- coding: utf-8 -*-
"""缫丝茧检台 · 切断落绪（幂等写口）。

同一 drop_key 重放不得双增正式落绪：
- 正式轨（lane=official）：重放整笔拒写第二正式行，只补幂等收据（REPLAY_REJECTED）；
- 旁路轨（lane=shadow）：重放进旁路账册双写两轨影子落绪，正式零增（REPLAY_SHADOW）；
- 每次登记都在同一事务内留 idem_receipt 收据，无收据的看似成功禁止；
- 唯一索引只是兜底，认定正式行以收据联查为准（见 splices_svc / idempotency）。
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from db import connect, now_iso
from services.idempotency import (
    CODE_ACCEPTED,
    CODE_ACCEPTED_SHADOW,
    CODE_PROMOTED,
    CODE_REPLAY_REJECTED,
    CODE_REPLAY_SHADOW,
    LANE_OFFICIAL,
    LANE_SHADOW,
    SCOPE_DROP,
    OFFICIAL_RECEIPT_JOIN,
    list_receipts as _list_receipts,
    replay_detail as _replay_detail,
)

_COLS = ['drop_no', 'brush_no', 'breaks_n', 'status', 'note', 'actor',
         'receipt_backed', 'created_at', 'updated_at']
_SHADOW_COLS = ['drop_no', 'brush_no', 'breaks_n', 'status', 'note', 'actor',
                'lane_seq', 'promoted', 'receipt_id', 'created_at', 'updated_at']
_MAX_LOCK_RETRIES = 50


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM drop_end ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM drop_end WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def _validate(data: dict[str, Any], actor: str) -> None:
    data.setdefault("status", '未清')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("drop_no") in (None, ""):
        raise ValueError("drop_no不能为空")
    if data.get("brush_no") in (None, ""):
        raise ValueError("brush_no不能为空")
    if data.get("breaks_n") in (None, ""):
        raise ValueError("breaks_n不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["breaks_n"] = float(data["breaks_n"])
    data["actor"] = actor or data.get("actor") or "system"


def _insert_receipt(conn, *, key: str, attempt_no: int, code: str, lane: str,
                    payload_json: str, actor: str, reject_reason: str | None = None,
                    official_row_id: int | None = None,
                    shadow_row_id: int | None = None) -> dict[str, Any]:
    cur = conn.execute(
        "INSERT INTO idem_receipt(scope, idem_key, attempt_no, result_code, official_row_id,"
        " shadow_row_id, lane, payload_json, reject_reason, actor, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (SCOPE_DROP, key, attempt_no, code, official_row_id, shadow_row_id, lane,
         payload_json, reject_reason, actor, now_iso()),
    )
    row = conn.execute("SELECT * FROM idem_receipt WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def _audit_inline(conn, table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    conn.execute(
        "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (table, row_id, action, detail, actor, now_iso()),
    )


def _with_write_tx(fn):
    """BEGIN IMMEDIATE 串行化写；遇锁重试，保证双会话同键不双成。"""
    last: Exception | None = None
    for _ in range(_MAX_LOCK_RETRIES):
        conn = connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            return fn(conn)
        except sqlite3.OperationalError as exc:  # database is locked
            last = exc
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
        finally:
            conn.close()
    raise RuntimeError(f"幂等写口持续争用失败: {last}")


def create_item(payload: dict[str, Any], actor: str, lane: str = LANE_OFFICIAL) -> dict[str, Any]:
    data = dict(payload or {})
    _validate(data, actor)
    key = str(data["drop_no"])
    if lane not in (LANE_OFFICIAL, LANE_SHADOW):
        raise ValueError(f"未知lane: {lane}")
    payload_json = json.dumps(data, ensure_ascii=False, sort_keys=True)

    if lane == LANE_OFFICIAL:
        return _create_official(data, key, payload_json, actor)
    return _create_shadow(data, key, payload_json, actor)


def _create_official(data: dict[str, Any], key: str, payload_json: str, actor: str) -> dict[str, Any]:
    def txn(conn):
        existing = conn.execute(
            OFFICIAL_RECEIPT_JOIN + " WHERE d.drop_no=?", (key,)
        ).fetchone()
        attempt_no = conn.execute(
            "SELECT COUNT(*) AS c FROM idem_receipt WHERE scope=? AND idem_key=?",
            (SCOPE_DROP, key),
        ).fetchone()["c"] + 1

        if existing is not None:
            # 甲路径：整笔拒写第二正式行，只写收据
            reason = f"同切断键 {key} 重放：拒写第二正式落绪，沿用正式行 id={existing['id']}"
            receipt = _insert_receipt(
                conn, key=key, attempt_no=attempt_no, code=CODE_REPLAY_REJECTED,
                lane=LANE_OFFICIAL, payload_json=payload_json, actor=actor,
                reject_reason=reason, official_row_id=existing["id"],
            )
            _audit_inline(conn, "idem_receipt", receipt["id"], "replay-reject",
                          f"切断键 {key} 重放拒写正式行", actor)
            conn.commit()
            item = dict(existing)
            item.update({
                "lane": LANE_OFFICIAL,
                "idempotent": True,
                "result_code": CODE_REPLAY_REJECTED,
                "receipt": receipt,
            })
            return item, receipt, False

        now = now_iso()
        data["created_at"] = now
        data["updated_at"] = now
        cur = conn.execute(
            "INSERT INTO drop_end (" + ", ".join(_COLS) + ") VALUES ("
            + ", ".join("?" for _ in _COLS) + ")",
            [data.get(c, 0 if c == "receipt_backed" else None) for c in _COLS],
        )
        new_id = int(cur.lastrowid)
        # 正式行与收据同事务落账：无收据的成功禁止
        receipt = _insert_receipt(
            conn, key=key, attempt_no=attempt_no, code=CODE_ACCEPTED,
            lane=LANE_OFFICIAL, payload_json=payload_json, actor=actor,
            official_row_id=new_id,
        )
        conn.execute(
            "UPDATE drop_end SET receipt_backed=1 WHERE id=?", (new_id,)
        )
        _audit_inline(conn, "drop_end", new_id, "create", "切断落绪正式写入", actor)
        conn.commit()
        row = conn.execute("SELECT * FROM drop_end WHERE id=?", (new_id,)).fetchone()
        item = dict(row)
        item.update({
            "lane": LANE_OFFICIAL,
            "idempotent": False,
            "result_code": CODE_ACCEPTED,
            "receipt": receipt,
        })
        return item, receipt, True

    item, _receipt, _is_create = _with_write_tx(txn)
    return item


def _create_shadow(data: dict[str, Any], key: str, payload_json: str, actor: str) -> dict[str, Any]:
    def txn(conn):
        prior = conn.execute(
            "SELECT COUNT(*) AS c FROM idem_receipt WHERE scope=? AND idem_key=?",
            (SCOPE_DROP, key),
        ).fetchone()["c"]
        attempt_no = prior + 1
        lane_seq = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end_shadow WHERE drop_no=?", (key,)
        ).fetchone()["c"] + 1
        now = now_iso()
        cur = conn.execute(
            "INSERT INTO drop_end_shadow(drop_no, brush_no, breaks_n, status, note, actor,"
            " lane_seq, promoted, receipt_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (data["drop_no"], data["brush_no"], data["breaks_n"], data["status"],
             data.get("note", ""), actor, lane_seq, 0, None, now, now),
        )
        shadow_id = int(cur.lastrowid)
        if prior == 0:
            code = CODE_ACCEPTED_SHADOW
            reason = None
        else:
            code = CODE_REPLAY_SHADOW
            reason = f"同切断键 {key} 旁路重放：落影子账，正式集合零增"
        receipt = _insert_receipt(
            conn, key=key, attempt_no=attempt_no, code=code, lane=LANE_SHADOW,
            payload_json=payload_json, actor=actor, reject_reason=reason,
            shadow_row_id=shadow_id,
        )
        conn.execute(
            "UPDATE drop_end_shadow SET receipt_id=? WHERE id=?", (receipt["id"], shadow_id)
        )
        _audit_inline(conn, "drop_end_shadow", shadow_id, "shadow-write",
                      f"切断键 {key} 旁路落账 {code}", actor)
        conn.commit()
        row = conn.execute("SELECT * FROM drop_end_shadow WHERE id=?", (shadow_id,)).fetchone()
        item = dict(row)
        item.update({
            "lane": LANE_SHADOW,
            "idempotent": prior != 0,
            "result_code": code,
            "receipt": receipt,
        })
        return item

    return _with_write_tx(txn)


def promote_shadow(drop_no: str, actor: str) -> dict[str, Any]:
    """乙路径升正：影子首行转正，正式集合仅一行，之后改读正式集合。"""
    key = str(drop_no)

    def txn(conn):
        existing = conn.execute(
            OFFICIAL_RECEIPT_JOIN + " WHERE d.drop_no=?", (key,)
        ).fetchone()
        if existing is not None:
            raise ValueError(f"切断键 {key} 已在正式集合，禁止重复升正")
        shadows = conn.execute(
            "SELECT * FROM drop_end_shadow WHERE drop_no=? AND promoted=0 ORDER BY lane_seq",
            (key,),
        ).fetchall()
        if not shadows:
            raise ValueError(f"切断键 {key} 无待升正影子落绪")
        first = dict(shadows[0])
        now = now_iso()
        cur = conn.execute(
            "INSERT INTO drop_end(drop_no, brush_no, breaks_n, status, note, actor,"
            " receipt_backed, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (first["drop_no"], first["brush_no"], first["breaks_n"], first["status"],
             first["note"], actor, 0, now, now),
        )
        new_id = int(cur.lastrowid)
        attempt_no = conn.execute(
            "SELECT COUNT(*) AS c FROM idem_receipt WHERE scope=? AND idem_key=?",
            (SCOPE_DROP, key),
        ).fetchone()["c"] + 1
        receipt = _insert_receipt(
            conn, key=key, attempt_no=attempt_no, code=CODE_PROMOTED,
            lane=LANE_OFFICIAL, payload_json=json.dumps(first, ensure_ascii=False, sort_keys=True),
            actor=actor, official_row_id=new_id, shadow_row_id=first["id"],
        )
        conn.execute(
            "UPDATE drop_end SET receipt_backed=1 WHERE id=?", (new_id,)
        )
        conn.execute(
            "UPDATE drop_end_shadow SET promoted=1, updated_at=? WHERE drop_no=?",
            (now, key),
        )
        _audit_inline(conn, "drop_end", new_id, "promote",
                      f"切断键 {key} 影子升正", actor)
        conn.commit()
        row = conn.execute("SELECT * FROM drop_end WHERE id=?", (new_id,)).fetchone()
        item = dict(row)
        item.update({
            "lane": LANE_OFFICIAL,
            "idempotent": False,
            "result_code": CODE_PROMOTED,
            "receipt": receipt,
        })
        return item

    return _with_write_tx(txn)


def list_receipts(drop_no: str) -> list[dict[str, Any]]:
    """队列附页核收据。"""
    return _list_receipts(SCOPE_DROP, str(drop_no))


def eligible_drops_for_brush(brush_no: str) -> list[dict[str, Any]]:
    """捻接认单视图（委托 splices 门闩，保证两面同口径）。"""
    from services.splices_svc import eligible_drops_for_brush as _eligible
    return _eligible(brush_no)


def replay_detail(drop_no: str) -> dict[str, Any]:
    """详情面：重放拒因与次数。"""
    return _replay_detail(SCOPE_DROP, str(drop_no))


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("drop_end", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE drop_end SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("drop_end", item_id, "status", transition_note("drop_end", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    with connect() as conn:
        replay_n = conn.execute(
            "SELECT COUNT(*) AS c FROM idem_receipt WHERE scope=? AND result_code IN (?, ?)",
            (SCOPE_DROP, CODE_REPLAY_REJECTED, CODE_REPLAY_SHADOW),
        ).fetchone()["c"]
        shadow_pending = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end_shadow WHERE promoted=0"
        ).fetchone()["c"]
    return {
        "title": "切断落绪",
        "total": len(rows),
        "by_status": by,
        "replay_receipts": replay_n,
        "shadow_pending": shadow_pending,
    }


def page_bundle() -> dict[str, Any]:
    return {
        "service": "drops_svc.py",
        "title": "切断落绪",
        "table": "drop_end",
        "summary": summarize(),
        "note": "切断落绪写口只服务本工序；同键重放走幂等收据，下游可读须走 reel_gate 联读。",
        "key_field": "drop_no",
    }


def silkreel_bundle() -> list[str]:
    s = summarize()
    return [
        f"切断落绪|正式行={s['total']}",
        f"切断落绪|重放收据={s['replay_receipts']}",
        f"切断落绪|待升正影子={s['shadow_pending']}",
    ]
