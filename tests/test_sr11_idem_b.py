# -*- coding: utf-8 -*-
"""SR11 乙路径：旁路账册双写两轨影子落绪。

重放进旁路：正式零增、影子双轨留痕、收据可查；升正后改读正式集合。
禁止只靠唯一索引而无收据联查——splices 不得把无收据的行当两单（假绿）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from db import connect, ensure_db


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("SILKREEL_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))
    ensure_db()
    __import__("auth").ensure_users()
    from services import drops_svc, splices_svc, reel_gate
    return drops_svc, splices_svc, reel_gate


PAYLOAD = {"drop_no": "DROP-IDEM-B1", "brush_no": "BRUS-IDEM-B", "breaks_n": 5, "note": "乙路径首登"}


def _count_official(drop_no: str) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end WHERE drop_no=?", (drop_no,)
        ).fetchone()["c"]


def test_shadow_path_zero_official_growth_double_track(lab):
    drops_svc, _, _ = lab
    first = drops_svc.create_item(dict(PAYLOAD), "dispatcher", lane="shadow")
    # 首登即旁路：正式零增，影子落账
    assert _count_official("DROP-IDEM-B1") == 0
    with connect() as conn:
        n_shadow = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end_shadow WHERE drop_no=?", ("DROP-IDEM-B1",)
        ).fetchone()["c"]
    assert n_shadow == 1
    assert first["lane"] == "shadow"

    # 同键重放再进旁路：影子双写两轨、正式仍零增
    drops_svc.create_item(dict(PAYLOAD, note="乙路径重放1"), "dispatcher", lane="shadow")
    drops_svc.create_item(dict(PAYLOAD, note="乙路径重放2"), "dispatcher", lane="shadow")
    assert _count_official("DROP-IDEM-B1") == 0
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, lane_seq FROM drop_end_shadow WHERE drop_no=? ORDER BY id",
            ("DROP-IDEM-B1",),
        ).fetchall()
    assert len(rows) == 3, "旁路账册双写两轨：首登+两次重放各一影子行"
    assert [r["lane_seq"] for r in rows] == [1, 2, 3]

    with connect() as conn:
        receipts = [dict(r) for r in conn.execute(
            "SELECT * FROM idem_receipt WHERE scope='drop_end' AND idem_key=? ORDER BY id",
            ("DROP-IDEM-B1",),
        ).fetchall()]
    assert len(receipts) == 3
    assert receipts[0]["result_code"] == "ACCEPTED_SHADOW"
    assert receipts[1]["result_code"] == "REPLAY_SHADOW"
    assert receipts[2]["result_code"] == "REPLAY_SHADOW"
    assert all(r["shadow_row_id"] is not None and r["official_row_id"] is None for r in receipts)


def test_promotion_switches_reads_to_official_set(lab):
    drops_svc, splices_svc, reel_gate = lab
    drops_svc.create_item(dict(PAYLOAD), "dispatcher", lane="shadow")
    drops_svc.create_item(dict(PAYLOAD, note="乙路径重放"), "dispatcher", lane="shadow")
    assert _count_official("DROP-IDEM-B1") == 0

    promoted = drops_svc.promote_shadow("DROP-IDEM-B1", "dispatcher")
    assert _count_official("DROP-IDEM-B1") == 1, "升正后正式集合仅一行"
    with connect() as conn:
        shadow_left = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end_shadow WHERE drop_no=? AND promoted=0",
            ("DROP-IDEM-B1",),
        ).fetchone()["c"]
    assert shadow_left == 0

    # 升正后改读正式集合：捻接台只见一单且联到正式收据
    eligible = splices_svc.eligible_drops_for_brush("BRUS-IDEM-B")
    assert len(eligible) == 1
    assert eligible[0]["drop_no"] == "DROP-IDEM-B1"
    assert eligible[0]["receipt_result_code"] in {"ACCEPTED", "PROMOTED"}

    snap = reel_gate.snapshot("DROP-IDEM-B1")
    assert len([d for d in snap["pages"]["drops"] if d["drop_no"] == "DROP-IDEM-B1"]) == 1
    assert promoted["drop_no"] == "DROP-IDEM-B1"


def test_splices_reject_unreceipted_double_rows_no_false_green(lab):
    """假绿：无收据的双行不得被 splices 当两单接。

    手工往 drop_end 插两行同键、且不写任何收据（模拟只靠唯一约束之外的脏写），
    splices 联读门闩必须只认有正式收据联查的行，拒收无据行。
    """
    drops_svc, splices_svc, _ = lab
    from db import now_iso
    with connect() as conn:
        for note in ("脏写无据1", "脏写无据2"):
            conn.execute(
                "INSERT INTO drop_end(drop_no, brush_no, breaks_n, status, note, actor, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                ("DROP-DIRTY-B", "BRUS-DIRTY-B", 2.0, "未清", note, "rogue", now_iso(), now_iso()),
            )
        conn.commit()

    eligible = splices_svc.eligible_drops_for_brush("BRUS-DIRTY-B")
    assert eligible == [], "无收据联查的正式行禁止被捻接台认单（防假绿）"

    # 尝试直接建捻接单也应被门闩拒
    with pytest.raises(ValueError):
        splices_svc.create_item(
            {"splice_no": "SP-DIRTY-B", "brush_no": "BRUS-DIRTY-B", "joints": 1},
            "dispatcher",
        )

    # 补上正式收据后，同键两行仍只认一单（收据联到其中一行）
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM drop_end WHERE drop_no=? ORDER BY id LIMIT 1", ("DROP-DIRTY-B",)
        ).fetchone()
        conn.execute(
            "INSERT INTO idem_receipt(scope, idem_key, attempt_no, result_code, official_row_id,"
            " shadow_row_id, lane, payload_json, reject_reason, actor, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("drop_end", "DROP-DIRTY-B", 1, "ACCEPTED", row["id"], None, "official",
             "{}", None, "dispatcher", now_iso()),
        )
        conn.commit()
    eligible2 = splices_svc.eligible_drops_for_brush("BRUS-DIRTY-B")
    assert len(eligible2) == 1
    assert eligible2[0]["id"] == row["id"]


def test_unique_index_alone_is_not_enough(lab):
    """半修只加唯一约束不写收据时，乙红仍在：门闩看的是收据联查而非索引。"""
    drops_svc, splices_svc, _ = lab
    # 正式路径首登（带收据），随后旁路重放
    drops_svc.create_item(
        {"drop_no": "DROP-MIX-B", "brush_no": "BRUS-MIX-B", "breaks_n": 4}, "dispatcher"
    )
    drops_svc.create_item(
        {"drop_no": "DROP-MIX-B", "brush_no": "BRUS-MIX-B", "breaks_n": 4, "note": "旁路重放"},
        "dispatcher", lane="shadow",
    )
    with connect() as conn:
        n_official = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end WHERE drop_no=?", ("DROP-MIX-B",)
        ).fetchone()["c"]
        receipts = conn.execute(
            "SELECT result_code FROM idem_receipt WHERE idem_key=?", ("DROP-MIX-B",)
        ).fetchall()
    assert n_official == 1
    codes = {r["result_code"] for r in receipts}
    assert "REPLAY_SHADOW" in codes

    eligible = splices_svc.eligible_drops_for_brush("BRUS-MIX-B")
    assert len(eligible) == 1
    assert eligible[0]["receipt_result_code"] == "ACCEPTED"
