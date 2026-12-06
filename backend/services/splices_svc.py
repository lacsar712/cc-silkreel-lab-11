# -*- coding: utf-8 -*-
"""缫丝茧检台 · 捻接台（认单门闩：只接收据联查的正式切断落绪）。

禁止只靠唯一索引而无收据联查：drop_end 里无正式收据的行（含同键脏写双行）
在捻接台一律不认，防止把无收据双行当两单接的假绿。
"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services.idempotency import OFFICIAL_RECEIPT_JOIN


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM splice_desk ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM splice_desk WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def eligible_drops_for_brush(brush_no: str) -> list[dict[str, Any]]:
    """捻接台认单：只认与正式收据联得上的切断落绪，同键天然一单。"""
    with connect() as conn:
        rows = conn.execute(
            OFFICIAL_RECEIPT_JOIN
            + " WHERE d.brush_no=? GROUP BY d.id ORDER BY d.id",
            (brush_no,),
        ).fetchall()
    return [dict(r) for r in rows]


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待捻')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("splice_no") in (None, ""):
        raise ValueError("splice_no不能为空")
    if data.get("brush_no") in (None, ""):
        raise ValueError("brush_no不能为空")
    if data.get("joints") in (None, ""):
        raise ValueError("joints不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    # 认单门闩：无收据联查的切断落绪禁止接成捻接单（防假绿）
    eligible = eligible_drops_for_brush(str(data["brush_no"]))
    if not eligible:
        raise ValueError(
            f"brush_no={data['brush_no']} 无收据联查的正式切断落绪，捻接台禁止认单"
        )

    data["joints"] = float(data["joints"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['splice_no', 'brush_no', 'joints', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO splice_desk (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        item_id = int(cur.lastrowid)
        # 认单审计与写入同事务，避免第二次 fsync
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at)"
            " VALUES (?,?,?,?,?,?)",
            ("splice_desk", item_id, "create",
             f"捻接台写入，认单 {len(eligible)} 笔（收据联查）", actor, now_iso()),
        )
        conn.commit()
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("splice_desk", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE splice_desk SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("splice_desk", item_id, "status", transition_note("splice_desk", str(old.get("status")), status), actor)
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
    return {"title": "捻接台", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "splices_svc.py",
        "title": "捻接台",
        "table": "splice_desk",
        "summary": summarize(),
        "note": "捻接台只认收据联查的正式切断落绪；无据行/同键脏写双行一律不认。",
        "key_field": "splice_no",
    }


def silkreel_bundle() -> list[str]:
    s = summarize()
    return [f"捻接台|正式单={s['total']}|by={s['by_status']}"]
