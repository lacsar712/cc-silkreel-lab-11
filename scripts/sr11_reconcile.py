#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收据与主表联查跨表对账脚本。

对 drop_end / drop_end_shadow / idem_receipt / splice_desk 做四组对账：
1. 正式行收据对账：每个正式键恰一行且有 ACCEPTED/PROMOTED 收据联查；无据行报警。
2. 重放收据对账：REPLAY_* 收据不得对应第二正式行（正式零增）。
3. 旁路影子对账：未升正影子不得出现在正式集合；升正后恰一正式行。
4. 捻接认单对账：splice_desk 引用的 brush_no 必须有收据联查的正式切断落绪。

用法：python scripts/sr11_reconcile.py --db /data/silkreel.sqlite3
退出码 0 表示账实相符。
"""
from __future__ import annotations

import argparse
import sqlite3
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="silkreel.sqlite3 路径")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    problems: list[str] = []

    # 1. 正式行 ↔ 收据
    official_rows = conn.execute(
        "SELECT id, drop_no, brush_no, receipt_backed FROM drop_end ORDER BY id"
    ).fetchall()
    receipt_backed_ids = {
        r["official_row_id"] for r in conn.execute(
            "SELECT official_row_id FROM idem_receipt"
            " WHERE scope='drop_end' AND result_code IN ('ACCEPTED','PROMOTED')"
            " AND official_row_id IS NOT NULL"
        ).fetchall()
    }
    per_key: dict[str, int] = {}
    for r in official_rows:
        per_key[r["drop_no"]] = per_key.get(r["drop_no"], 0) + 1
        if r["id"] not in receipt_backed_ids:
            problems.append(f"[无据正式行] drop_end id={r['id']} drop_no={r['drop_no']} 缺正式收据联查")
        if not r["receipt_backed"]:
            problems.append(f"[标志缺失] drop_end id={r['id']} receipt_backed=0 但已在正式表")
    for key, n in per_key.items():
        if n > 1:
            problems.append(f"[正式双行] drop_no={key} 正式集合出现 {n} 行")

    # 2. 重放收据不得双增正式
    for r in conn.execute(
        "SELECT id, idem_key, result_code, official_row_id FROM idem_receipt"
        " WHERE scope='drop_end' AND result_code IN ('REPLAY_REJECTED','REPLAY_SHADOW')"
    ).fetchall():
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end WHERE drop_no=?", (r["idem_key"],)
        ).fetchone()["c"]
        if r["result_code"] == "REPLAY_REJECTED" and n > 1:
            problems.append(f"[重放双增] 收据 id={r['id']} 键={r['idem_key']} 正式行={n}（应≤1）")
        if r["result_code"] == "REPLAY_SHADOW" and n != 0:
            # 旁路重放期间正式应为 0；若已升正则该键另有 PROMOTED 收据，这里仅在未升正时报警
            promoted = conn.execute(
                "SELECT COUNT(*) AS c FROM idem_receipt WHERE idem_key=? AND result_code='PROMOTED'",
                (r["idem_key"],),
            ).fetchone()["c"]
            if not promoted:
                problems.append(f"[旁路泄漏] 影子键 {r['idem_key']} 未升正却有正式行 {n}")

    # 3. 影子账册对账
    for r in conn.execute(
        "SELECT drop_no, COUNT(*) AS c, SUM(promoted) AS p FROM drop_end_shadow GROUP BY drop_no"
    ).fetchall():
        key, total, promoted_n = r["drop_no"], r["c"], r["p"] or 0
        official_n = per_key.get(key, 0)
        if promoted_n == 0 and official_n != 0:
            problems.append(f"[影子越轨] {key} 未升正却进正式集合 {official_n} 行")
        if promoted_n > 0 and official_n != 1:
            problems.append(f"[升正异常] {key} 已升正但正式行数={official_n}（应恰 1）")

    # 4. 捻接认单对账
    for r in conn.execute("SELECT DISTINCT brush_no FROM splice_desk").fetchall():
        good = conn.execute(
            "SELECT COUNT(*) AS c FROM drop_end d JOIN idem_receipt rc"
            " ON rc.official_row_id=d.id AND rc.scope='drop_end'"
            " AND rc.result_code IN ('ACCEPTED','PROMOTED') WHERE d.brush_no=?",
            (r["brush_no"],),
        ).fetchone()["c"]
        if good == 0:
            problems.append(f"[假绿认单] splice_desk 引用 brush_no={r['brush_no']} 无收据联查的正式切断落绪")

    counts = {
        "official_rows": len(official_rows),
        "receipts": conn.execute("SELECT COUNT(*) AS c FROM idem_receipt").fetchone()["c"],
        "shadow_rows": conn.execute("SELECT COUNT(*) AS c FROM drop_end_shadow").fetchone()["c"],
        "splices": conn.execute("SELECT COUNT(*) AS c FROM splice_desk").fetchone()["c"],
    }
    conn.close()

    print("=== SR11 跨表对账 ===")
    for k, v in counts.items():
        print(f"{k}: {v}")
    if problems:
        print(f"\n发现 {len(problems)} 项不符：")
        for p in problems:
            print(" -", p)
        return 1
    print("\n[PASS] 收据与主表账实相符，无无据行、无重放双增、无假绿认单")
    return 0


if __name__ == "__main__":
    sys.exit(main())
