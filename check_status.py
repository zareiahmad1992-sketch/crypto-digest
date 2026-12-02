#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Quick GitHub Actions run monitor."""

import json
import urllib.request
from datetime import datetime, timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))

def check_runs():
    url = "https://api.github.com/repos/zareiahmad1992-sketch/crypto-digest/actions/runs?per_page=10"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
            runs = data.get("workflow_runs", [])
            print("=" * 85)
            print("📊 وضعیت آخرین اجراهای گیت‌هاب اکشنز (GitHub Actions Runs)")
            print("=" * 85)
            for run in runs:
                name = run.get("name", "Unknown")
                status = run.get("status", "")
                conclusion = run.get("conclusion") or status
                event = run.get("event", "")
                
                # Convert UTC created_at to Tehran Time
                created_utc_str = run.get("created_at", "")
                if created_utc_str:
                    try:
                        dt_utc = datetime.fromisoformat(created_utc_str.replace("Z", "+00:00"))
                        dt_ir = dt_utc.astimezone(TEHRAN_TZ)
                        time_str = dt_ir.strftime("%Y-%m-%d %H:%M:%S")
                    except Exception:
                        time_str = created_utc_str
                else:
                    time_str = "N/A"

                if conclusion == "success":
                    icon = "✅"
                elif status == "in_progress":
                    icon = "⏳"
                elif status == "queued":
                    icon = "⏱"
                else:
                    icon = "❌"

                print(f"{icon} {name:<32} | {conclusion:<10} | {event:<16} | {time_str} تهران")
            print("=" * 85)
    except Exception as e:
        print("[!] خطا در دریافت اطلاعات از گیت‌هاب:", e)

if __name__ == "__main__":
    check_runs()
