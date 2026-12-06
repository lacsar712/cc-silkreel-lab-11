#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""幂等并发双请求脚本：同一 drop_key 并发 N 次，断言不双成。

用法：
  python scripts/sr11_concurrent_requests.py --base http://127.0.0.1:14000 \\
      --drop-no DROP-CONC-1 --brush-no BRUS-CONC --sessions 12

仅用标准库；退出码 0 表示通过（正式一行、收据 N 张且恰一张 ACCEPTED）。
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import sys
import urllib.error
import urllib.request


def post(base: str, path: str, body: dict, token: str | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Silkreel-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def get(base: str, path: str, token: str) -> dict:
    req = urllib.request.Request(base.rstrip("/") + path, method="GET")
    req.add_header("X-Silkreel-Token", token)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:14000")
    ap.add_argument("--user", default="dispatcher")
    ap.add_argument("--password", default="silkreel")
    ap.add_argument("--drop-no", default="DROP-CONC-1")
    ap.add_argument("--brush-no", default="BRUS-CONC-1")
    ap.add_argument("--sessions", type=int, default=10)
    args = ap.parse_args()

    st, login_body = post(args.base, "/api/login",
                          {"username": args.user, "password": args.password})
    if st != 200 or "token" not in login_body:
        print(f"[FAIL] 登录失败 status={st} body={login_body}")
        return 2
    token = login_body["token"]

    def one(i: int) -> tuple[int, dict]:
        return post(args.base, "/api/drops", {
            "drop_no": args.drop_no,
            "brush_no": args.brush_no,
            "breaks_n": 2,
            "note": f"并发会话{i}",
        }, token)

    with cf.ThreadPoolExecutor(max_workers=args.sessions) as pool:
        outcomes = list(pool.map(one, range(args.sessions)))

    ids = {body.get("item", {}).get("id") for _, body in outcomes if body.get("item")}
    idempotent_flags = [bool(body.get("idempotent")) for _, body in outcomes]
    receipts = get(args.base, f"/api/drops/receipts?drop_no={args.drop_no}", token)
    codes = [r["result_code"] for r in receipts.get("receipts", [])]
    drops = get(args.base, "/api/drops", token)["items"]
    official = [d for d in drops if d["drop_no"] == args.drop_no]

    ok = True
    print(f"请求 {args.sessions} 次，HTTP 200 数={sum(1 for s, _ in outcomes if s == 200)}")
    print(f"返回正式行 id 集合={sorted(i for i in ids if i is not None)}（须恰 1 个）")
    print(f"幂等标记: 首登 {idempotent_flags.count(False)} 次, 重放 {idempotent_flags.count(True)} 次")
    print(f"收据结果码: {sorted(codes)}")
    print(f"正式表同键行数={len(official)}（须为 1）")

    if len([i for i in ids if i is not None]) != 1:
        ok = False; print("[FAIL] 同键返回了多个正式行 id")
    if len(official) != 1:
        ok = False; print("[FAIL] 正式表同键不止一行：双成")
    if codes.count("ACCEPTED") != 1:
        ok = False; print("[FAIL] ACCEPTED 收据不恰为 1 张")
    if codes.count("REPLAY_REJECTED") != args.sessions - 1:
        ok = False; print("[FAIL] REPLAY_REJECTED 收据数与会话数不匹配")
    if len(codes) != args.sessions:
        ok = False; print("[FAIL] 收据总数不等于请求总数：存在无收据成功")

    print("[PASS] 双会话同键不双成，收据联查齐全" if ok else "[FAIL] 幂等争用校验未过")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
