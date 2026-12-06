# -*- coding: utf-8 -*-
"""联读门闩 · 缫丝茧检台。

三面同键：列表（正式集合只收收据联查行）、详情（重放拒因）、队列（triage 核收据）。
"""
from __future__ import annotations
from typing import Any
from db import connect
from services.idempotency import (
    CODE_REPLAY_REJECTED,
    CODE_REPLAY_SHADOW,
    OFFICIAL_RECEIPT_JOIN,
    SCOPE_DROP,
)


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
            "cocoons": conn.execute("SELECT * FROM cocoon_intake ORDER BY id DESC LIMIT 8").fetchall(),
            "cooks": conn.execute("SELECT * FROM cook_batch ORDER BY id DESC LIMIT 8").fetchall(),
            "brushings": conn.execute("SELECT * FROM brushing_desk ORDER BY id DESC LIMIT 8").fetchall(),
            "deniers": conn.execute("SELECT * FROM denier_test ORDER BY id DESC LIMIT 8").fetchall(),
            # 切断落绪只联读「正式收据」行：影子/无据行不进联读集合
            "drops": conn.execute(
                OFFICIAL_RECEIPT_JOIN + " ORDER BY d.id DESC LIMIT 8"
            ).fetchall(),
            "splices": conn.execute("SELECT * FROM splice_desk ORDER BY id DESC LIMIT 8").fetchall(),
            "reels": conn.execute("SELECT * FROM small_reel ORDER BY id DESC LIMIT 8").fetchall(),
            "tags": conn.execute("SELECT * FROM qc_tag ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览；切断落绪以幂等收据联查为准（影子/无据行不入正式集合）",
            "checks": checks,
        },
    }


def idem_triage_items() -> list[dict[str, Any]]:
    """队列附页核收据：无据正式行、待升正影子、重放留痕。"""
    items: list[dict[str, Any]] = []
    with connect() as conn:
        # 正式表里无正式收据联查的行 = 无据行（假绿风险）
        dirty = conn.execute(
            "SELECT d.id, d.drop_no, d.brush_no FROM drop_end d"
            " LEFT JOIN idem_receipt r ON r.official_row_id = d.id"
            " AND r.result_code IN ('ACCEPTED', 'PROMOTED')"
            " WHERE r.id IS NULL"
        ).fetchall()
        for r in dirty:
            items.append({
                "kind": "无据正式行",
                "ref": r["drop_no"],
                "text": f"drop_end id={r['id']} 缺正式收据联查，下游门闩不认（brush={r['brush_no']}）",
            })
        pending = conn.execute(
            "SELECT drop_no, COUNT(*) AS c FROM drop_end_shadow WHERE promoted=0 GROUP BY drop_no"
        ).fetchall()
        for r in pending:
            items.append({
                "kind": "待升正影子",
                "ref": r["drop_no"],
                "text": f"旁路影子 {r['c']} 行待升正，正式集合零增",
            })
        replay = conn.execute(
            "SELECT idem_key, result_code, COUNT(*) AS c FROM idem_receipt"
            " WHERE scope=? AND result_code IN (?, ?) GROUP BY idem_key, result_code",
            (SCOPE_DROP, CODE_REPLAY_REJECTED, CODE_REPLAY_SHADOW),
        ).fetchall()
        for r in replay:
            items.append({
                "kind": "重放收据",
                "ref": r["idem_key"],
                "text": f"{r['result_code']} × {r['c']}，正式集合未双增，收据可核",
            })
    return items


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    items.extend(idem_triage_items())
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '缫丝茧检台', "triage": t, "chain": '鲜茧点收 → 煮茧锅次 → 索绪台 → 纤度检定 → 切断落绪 → 捻接台 → 小籰成绞 → 公检标签', "rules": rules_bundle()}
