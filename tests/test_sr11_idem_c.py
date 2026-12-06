# -*- coding: utf-8 -*-
"""SR11 争用：双会话同键并发，不双成。

SQLite 多线程并发首登同一 drop_key：恰好一个 ACCEPTED，其余全部落成重放收据，
正式表恒一行。也通过 HTTP handle 双请求复现。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from auth import ensure_users, login
from db import connect, ensure_db
from http_core import handle


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("SILKREEL_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))
    ensure_db()
    ensure_users()
    from services import drops_svc, splices_svc
    return drops_svc, splices_svc


PAYLOAD = {"drop_no": "DROP-RACE-C1", "brush_no": "BRUS-RACE-C", "breaks_n": 2}


def test_concurrent_sessions_same_key_single_official(lab):
    drops_svc, splices_svc = lab
    results: list[dict] = []
    errors: list[Exception] = []
    barrier = threading.Barrier(8)

    def worker(i: int) -> None:
        try:
            barrier.wait()
            item = drops_svc.create_item(dict(PAYLOAD, note=f"会话{i}"), f"dispatcher-{i}")
            results.append(item)
        except Exception as exc:  # noqa: BLE001 - 争用下只允许幂等成功，不允许炸穿
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"并发争用不应抛错，实际: {errors!r}"
    with connect() as conn:
        n_official = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end WHERE drop_no=?", ("DROP-RACE-C1",)
        ).fetchone()["c"]
        receipts = [dict(r) for r in conn.execute(
            "SELECT result_code FROM idem_receipt WHERE scope='drop_end' AND idem_key=?",
            ("DROP-RACE-C1",),
        ).fetchall()]
    assert n_official == 1, "双会话同键不得双成"
    assert len(results) == 8
    assert len({r["id"] for r in results}) == 1, "所有会话拿到同一正式行"
    codes = [r["result_code"] for r in receipts]
    assert codes.count("ACCEPTED") == 1
    assert codes.count("REPLAY_REJECTED") == 7

    eligible = splices_svc.eligible_drops_for_brush("BRUS-RACE-C")
    assert len(eligible) == 1


def test_concurrent_http_requests_same_key(lab):
    drops_svc, _ = lab
    token = login("dispatcher", "silkreel")
    outcomes: list[tuple[int, dict]] = []
    barrier = threading.Barrier(6)
    lock = threading.Lock()

    def http_worker(i: int) -> None:
        barrier.wait()
        st, body, _ct, *_ = handle(
            "POST", "/api/drops", dict(PAYLOAD, note=f"HTTP会话{i}"),
            {}, {"X-Silkreel-Token": token}, None,
        )
        with lock:
            outcomes.append((st, json.loads(body.decode("utf-8"))))

    threads = [threading.Thread(target=http_worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert all(st == 200 for st, _ in outcomes)
    ids = {p["item"]["id"] for _, p in outcomes}
    assert ids and len(ids) == 1
    flags = sorted(bool(p.get("idempotent")) for _, p in outcomes)
    assert flags == [False] + [True] * 5, "恰一首登，其余幂等重放"

    with connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end WHERE drop_no=?", ("DROP-RACE-C1",)
        ).fetchone()["c"]
    assert n == 1
