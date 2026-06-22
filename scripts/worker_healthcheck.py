#!/usr/bin/env python3
"""
Worker 存活探针脚本

读取 /tmp/worker_heartbeat 中的 Unix 时间戳，
判断 Worker 是否存活。超时则返回 exit code 1 (unhealthy)。

用于 docker-compose healthcheck。
"""

import sys
import time

HEARTBEAT_FILE = "/tmp/worker_heartbeat"
TIMEOUT_SECONDS = 300  # 5 分钟


def main() -> int:
    try:
        with open(HEARTBEAT_FILE, "r") as f:
            ts_str = f.read().strip()
        last_heartbeat = int(ts_str)
    except (FileNotFoundError, ValueError, OSError):
        print("UNHEALTHY: heartbeat file missing or invalid")
        return 1

    age = int(time.time()) - last_heartbeat
    if age > TIMEOUT_SECONDS:
        print(f"UNHEALTHY: last heartbeat {age}s ago (timeout: {TIMEOUT_SECONDS}s)")
        return 1

    print(f"HEALTHY: last heartbeat {age}s ago")
    return 0


if __name__ == "__main__":
    sys.exit(main())
