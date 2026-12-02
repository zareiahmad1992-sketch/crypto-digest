import json, re, subprocess, urllib.request, urllib.error
from analyst_forwarder import BOT_TOKEN, CHANNEL_ID

REPO = "zareiahmad1992-sketch/crypto-digest"

def call(url, payload=None):
    data = json.dumps(payload).encode() if payload else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "diag"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]
    except Exception as e:
        return 0, str(e)

def sh(cmd):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception as e:
        return str(e)

print("=== 1. Telegram message-id gap (radar was 252) ===")
api = "https://api.telegram.org/bot" + BOT_TOKEN
code, res = call(api + "/sendMessage", {"chat_id": CHANNEL_ID, "text": "diag", "disable_notification": True})
if code == 200:
    mid = res["result"]["message_id"]
    print("new message_id:", mid, "| messages posted since radar:", mid - 253)
    dcode, dres = call(api + "/deleteMessage", {"chat_id": CHANNEL_ID, "message_id": mid})
    print("diag message deleted:", dcode == 200)
else:
    print("send failed:", code, res)

print()
print("=== 2. GitHub Actions runs ===")
code, res = call("https://api.github.com/repos/" + REPO + "/actions/runs?per_page=40")
if code == 200:
    print("repo is PUBLIC. recent runs (UTC):")
    for r in res.get("workflow_runs", []):
        print(" ", r["created_at"], "|", r["event"], "|", r["status"], "|", r["conclusion"], "|", r["name"])
else:
    print("API returned", code, "(private repo or rate limit). trying gh cli:")
    print(sh("gh run list --limit 30") or "gh not available - open the Actions tab on GitHub")

print()
print("=== 3. commits on origin/main ===")
sh("git fetch origin main")
print(sh("git log origin/main -15 --date=format:'%m-%d %H:%M' --format='%h | %ad | %an | %s'"))

print()
print("=== 4. futures-alerts.yml ===")
print(open(".github/workflows/futures-alerts.yml", encoding="utf-8").read())

print()
print("=== 5. radar gating lines in futures_alerts.py ===")
for i, line in enumerate(open("futures_alerts.py", encoding="utf-8"), 1):
    if re.search(r"PULSE|last_pulse|STATE_FILE|def main|def send_telegram", line):
        print(i, line.rstrip())
