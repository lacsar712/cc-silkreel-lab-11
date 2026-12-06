# -*- coding: utf-8 -*-
"""SR11 甲路径：相同切断键重放——整笔拒写第二正式行，只写收据。

夹具先复现挂红：当前实现无幂等门闩，同键重放会双增正式落绪且无收据可核。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from auth import login
from db import connect, ensure_db
from http_core import handle


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("SILKREEL_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))
    ensure_db()
    ensure_users = __import__("auth").ensure_users
    ensure_users()
    from services import drops_svc, splices_svc, reel_gate
    return drops_svc, splices_svc, reel_gate


PAYLOAD = {"drop_no": "DROP-IDEM-A1", "brush_no": "BRUS-IDEM-A", "breaks_n": 3, "note": "甲路径首登"}


def _count_official(drop_no: str) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end WHERE drop_no=?", (drop_no,)
        ).fetchone()["c"]


def test_same_drop_key_replay_does_not_double_official_row(lab):
    drops_svc, _, _ = lab
    first = drops_svc.create_item(dict(PAYLOAD), "dispatcher")
    second = drops_svc.create_item(dict(PAYLOAD, note="甲路径重放"), "dispatcher")

    assert _count_official("DROP-IDEM-A1") == 1, "重放不得双增正式落绪"
    # 重放返回的应是同一正式行，而不是新 id
    assert second["id"] == first["id"]


def test_replay_writes_idempotent_receipt_with_replay_code(lab):
    drops_svc, _, _ = lab
    drops_svc.create_item(dict(PAYLOAD), "dispatcher")
    drops_svc.create_item(dict(PAYLOAD, note="甲路径重放"), "dispatcher")

    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM idem_receipt WHERE scope='drop_end' AND idem_key=?",
            ("DROP-IDEM-A1",),
        ).fetchall()
    receipts = [dict(r) for r in rows]
    assert receipts, "重放必须留下幂等收据可核"
    replay = [r for r in receipts if r.get("result_code") in {"REPLAY_REJECTED", "REPLAY_SHADOW"}]
    assert replay, "收据须带重放码（REPLAY_REJECTED/REPLAY_SHADOW）"
    assert all(r.get("official_row_id") is not None for r in receipts), "收据须联到正式行"


def test_no_receipt_success_is_forbidden(lab):
    """无收据的看似成功禁止：写口必须在同一事务内产出收据，缺一不可。"""
    drops_svc, _, _ = lab
    item = drops_svc.create_item(dict(PAYLOAD), "dispatcher")
    with connect() as conn:
        rec = conn.execute(
            "SELECT COUNT(*) AS c FROM idem_receipt WHERE scope='drop_end' AND idem_key=? "
            "AND result_code='ACCEPTED' AND official_row_id=?",
            ("DROP-IDEM-A1", item["id"]),
        ).fetchone()["c"]
    assert rec == 1, "首登成功也必须有 ACCEPTED 收据，无收据的成功禁止"


def test_splice_desk_sees_single_order_for_replayed_drop(lab):
    drops_svc, splices_svc, _ = lab
    drops_svc.create_item(dict(PAYLOAD), "dispatcher")
    drops_svc.create_item(dict(PAYLOAD, note="甲路径重放"), "dispatcher")

    eligible = splices_svc.eligible_drops_for_brush("BRUS-IDEM-A")
    assert len(eligible) == 1, "捻接台对同键只认一单"
    assert eligible[0]["drop_no"] == "DROP-IDEM-A1"
    assert eligible[0]["receipt_result_code"] == "ACCEPTED"


def test_gate_and_http_surface_share_one_key(lab):
    """列表、详情（收据）、队列三面同键；HTTP 重放不返回 201 式新行。"""
    drops_svc, _, reel_gate = lab
    drops_svc.create_item(dict(PAYLOAD), "dispatcher")
    drops_svc.create_item(dict(PAYLOAD, note="甲路径重放"), "dispatcher")

    listing = drops_svc.list_items()
    same = [r for r in listing if r["drop_no"] == "DROP-IDEM-A1"]
    assert len(same) == 1, "页面列表只留一行"

    receipts = drops_svc.list_receipts("DROP-IDEM-A1")
    assert len(receipts) == 2, "队列附页能核收据（首登+重放各一张）"
    assert {r["result_code"] for r in receipts} >= {"ACCEPTED", "REPLAY_REJECTED"}
    detail = drops_svc.replay_detail("DROP-IDEM-A1")
    assert detail["replay_count"] == 1
    assert detail["reject_reason"], "详情须标重放拒因"

    snap = reel_gate.snapshot("DROP-IDEM-A1")
    drops = snap["pages"]["drops"]
    assert len([d for d in drops if d["drop_no"] == "DROP-IDEM-A1"]) == 1

    token = login("dispatcher", "silkreel")
    st, body, ct, *_ = handle(
        "POST", "/api/drops", dict(PAYLOAD, note="HTTP 再重放"),
        {}, {"X-Silkreel-Token": token}, None,
    )
    import json
    payload = json.loads(body.decode("utf-8"))
    assert st == 200
    assert payload["item"]["id"] == same[0]["id"]
    assert payload.get("idempotent") is True
    assert payload.get("receipt", {}).get("result_code") == "REPLAY_REJECTED"
