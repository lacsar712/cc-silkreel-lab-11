# -*- coding: utf-8 -*-
"""幂等门闩公共件 · 收据码与联查 SQL。

门闩原则：正式集合的认定以「幂等收据联查」为准，唯一索引只是兜底防线，
禁止只靠唯一索引而无收据联查（无收据的看似成功禁止）。
"""
from __future__ import annotations

from typing import Any

from db import connect

SCOPE_DROP = "drop_end"

# 正式路径
CODE_ACCEPTED = "ACCEPTED"            # 首登成功（正式行 + 收据同事务）
CODE_REPLAY_REJECTED = "REPLAY_REJECTED"  # 重放拒写第二正式行，只补收据
# 旁路（影子）路径
CODE_ACCEPTED_SHADOW = "ACCEPTED_SHADOW"  # 旁路首登：正式零增，落影子账
CODE_REPLAY_SHADOW = "REPLAY_SHADOW"      # 旁路重放：影子双轨，正式零增
# 升正
CODE_PROMOTED = "PROMOTED"            # 影子升正，改读正式集合

REPLAY_CODES = {CODE_REPLAY_REJECTED, CODE_REPLAY_SHADOW}
OFFICIAL_GOOD_CODES = (CODE_ACCEPTED, CODE_PROMOTED)

LANE_OFFICIAL = "official"
LANE_SHADOW = "shadow"


def list_receipts(scope: str, idem_key: str) -> list[dict[str, Any]]:
    """队列附页核收据：按时间顺序返回某键的全部幂等收据。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM idem_receipt WHERE scope=? AND idem_key=? ORDER BY id",
            (scope, idem_key),
        ).fetchall()
    return [dict(r) for r in rows]


def replay_detail(scope: str, idem_key: str) -> dict[str, Any]:
    """详情面：重放次数与拒因（三面同键中的详情面）。"""
    receipts = list_receipts(scope, idem_key)
    replays = [r for r in receipts if r.get("result_code") in REPLAY_CODES]
    latest_reason = ""
    for r in reversed(replays):
        if r.get("reject_reason"):
            latest_reason = str(r["reject_reason"])
            break
    return {
        "scope": scope,
        "idem_key": idem_key,
        "attempt_count": len(receipts),
        "replay_count": len(replays),
        "reject_reason": latest_reason,
        "receipts": receipts,
    }


# 正式行必须能与 ACCEPTED/PROMOTED 收据联上，否则视为无据行，下游门闩不认
OFFICIAL_RECEIPT_JOIN = """
    SELECT d.*, r.result_code AS receipt_result_code, r.id AS receipt_id
    FROM drop_end AS d
    JOIN idem_receipt AS r
      ON r.scope = 'drop_end'
     AND r.official_row_id = d.id
     AND r.result_code IN ('ACCEPTED', 'PROMOTED')
"""
