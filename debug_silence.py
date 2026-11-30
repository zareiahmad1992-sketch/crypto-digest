import urllib.request
import json
import re

print("=" * 65)
print("🔍 بررسی دقیق علت عدم ارسال پیام در کانال")
print("=" * 65)

# ۱. بررسی آخرین پست‌های کانال‌های ۶گانه
print("\n[1] 📡 بررسی کانال‌های تلگرام (آیا از ظهر به بعد پست زده‌اند؟):")
CHANNELS = ["vebinar1404", "drarashamini", "rtmyashtrader", "bitfa", "hamyar_crypto", "arzdigital"]
headers = {"User-Agent": "Mozilla/5.0"}

for ch in CHANNELS:
    try:
        url = f"https://t.me/s/{ch}"
        req = urllib.request.Request(url, headers=headers)
        html = urllib.request.urlopen(req, timeout=8).read().decode('utf-8')
        # آخرین آیدی پست
        matches = re.findall(rf'/{ch}/(\d+)', html)
        if matches:
            latest_id = max(int(m) for m in matches)
            # بررسی متن آخرین پست
            print(f"   ▫️ @{ch:<15} آخرین پست: #{latest_id}")
        else:
            print(f"   ⚠️ @{ch:<15} پستی خوانده نشد.")
    except Exception as e:
        print(f"   ❌ @{ch:<15} خطا در بررسی وب: {e}")

# ۲. بررسی وضعیت پوزیشن‌های فیوچرز
print("\n[2] ⚡️ وضعیت فیوچرز و دلیل عدم صدور سیگنال جدید:")
try:
    with open("data/active_positions.json", "r") as f:
        active = json.load(f)
    print(f"   ▫️ پوزیشن‌های باز فعلی: {len(active)}")
    for k, v in active.items():
        print(f"      - {k} ({v.get('direction', 'N/A')}) ورود: {v.get('entry')}")
except Exception as e:
    print(f"   ⚠️ عدم دسترسی به active_positions: {e}")

# ۳. بررسی آخرین وضعیت لاگ گیت
print("\n[3] 🐙 آخرین وضعیت آخرین کامیت‌ها روی گیت:")
import subprocess
out = subprocess.check_output(["git", "log", "-n", "3", "--oneline"]).decode()
print(out)

print("=" * 65)
