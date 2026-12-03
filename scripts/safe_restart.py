#!/usr/bin/env python3
"""网关重启保护：最近有消息就先不动，等安静了再重启。

为什么需要：NapCat 只在 WebSocket 连着时推送事件，断开期间的消息它不缓存。
重启网关的那几秒里，群里的 @ 会直接掉进黑洞（已真实发生过一次：
04:57:41 重启，04:57:43 的 @ 消息没被处理）。代码层补不回来，只能避开。

用法：
    python scripts/safe_restart.py            # 安静就重启，忙就等
    python scripts/safe_restart.py --check    # 只看判断，不动手
    python scripts/safe_restart.py --quiet 300 --max-wait 900
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time

DB_PATH = "/data/cs_agent.db"
COMPOSE = ["docker", "compose", "--env-file", ".env",
           "-f", "deploy/docker-compose.yml", "restart", "gateway"]


def _sql(expr: str) -> str:
    """在 core 容器里查 SQLite：宿主没有 sqlite3 CLI，容器里有 Python。"""
    code = (
        "import sqlite3;"
        f"db=sqlite3.connect('{DB_PATH}');"
        "cur=db.cursor();"
        f"cur.execute(\"{expr}\");"
        "print(cur.fetchone()[0] or '')"
    )
    out = subprocess.run(["docker", "exec", "bigrobot-core", "python", "-c", code],
                         capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        return ""
    return out.stdout.strip()


def last_message_age() -> float | None:
    """最近一条消息距今多少秒；查不到返回 None（当作不忙）。"""
    ts = _sql("select max(created_at) from messages")
    if not ts:
        return None
    try:
        import datetime as dt
        t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        now = dt.datetime.now(dt.timezone.utc)
        return max(0.0, (now - t).total_seconds())
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", type=int, default=300, help="安静多少秒才允许重启")
    ap.add_argument("--max-wait", type=int, default=900, help="最多等多久")
    ap.add_argument("--check", action="store_true", help="只判断，不重启")
    args = ap.parse_args()

    deadline = time.time() + args.max_wait
    while True:
        age = last_message_age()
        if age is None or age >= args.quiet:
            print(f"idle {age if age is not None else 'unknown'}s >= {args.quiet}s，可以重启")
            if args.check:
                return 0
            subprocess.run(COMPOSE, check=True)
            print("gateway restarted")
            return 0
        if args.check:
            print(f"busy: 最近 {int(age)}s 有消息，现在重启会丢消息")
            return 1
        left = int(args.quiet - age)
        if time.time() + left > deadline:
            print(f"最近 {int(age)}s 还有消息，等不到 {args.quiet}s 的安静窗口，放弃重启")
            return 2
        print(f"最近 {int(age)}s 有消息，等 {left}s 再试")
        time.sleep(max(5, left))


if __name__ == "__main__":
    sys.exit(main())
