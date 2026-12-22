"""
BNS Instagram Automated Scheduler (Local Optional Runner)
Target cadence: 5 posts/day, every 3 hours (09:00, 12:00, 15:00, 18:00, 21:00 IST)
to complete all 120 posts before January 1, 2027.

Note: Primary automation runs in the cloud via GitHub Actions
(.github/workflows/daily_post.yml). Use this script only if you want a local runner.
"""
import time
import datetime
import subprocess
import sys
from pathlib import Path

# 5 daily slots spaced exactly 3 hours apart (IST / local system clock)
TARGET_HOURS = [9, 12, 15, 18, 21]


def log(msg: str):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] {msg}", flush=True)


def run_post():
    script_path = Path(__file__).resolve().parent / "auto_poster.py"
    cmd = [sys.executable, str(script_path), "--respect-schedule"]
    log(f"Checking scheduled post: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr, file=sys.stderr)


def main():
    log("BNS 5x/Day (Every 3 Hours) Automated Scheduler started.")
    log(f"Target IST slots: {', '.join(f'{h:02d}:00' for h in TARGET_HOURS)}")

    last_triggered_hour = -1
    while True:
        now = datetime.datetime.now()
        cur_hour = now.hour
        cur_minute = now.minute

        if cur_hour in TARGET_HOURS and cur_minute < 5 and last_triggered_hour != cur_hour:
            log(f"Time slot reached: {cur_hour:02d}:{cur_minute:02d}. Evaluating gate...")
            run_post()
            last_triggered_hour = cur_hour
        elif cur_hour not in TARGET_HOURS:
            last_triggered_hour = -1

        time.sleep(60)


if __name__ == "__main__":
    main()
