"""ALiS永楽 自動予約チェッカーの「設定と基本の部品」(check.py から使う)
ヘアセット 洋装 / りりさん / 平日 19:30〜19:45 スタートの枠が空いたら自動で予約し、LINE で知らせる。
1日1枠まで(お店のルールで同じ日に2枠は不可)。別の日は何件でも取る。
"""
import datetime as dt
import json
import os
import pathlib
import urllib.request
from zoneinfo import ZoneInfo

# ===== 設定(ここを変えれば条件を変えられる) =====
# 狙う開始時刻。月ごとに変えられる。書いてへん月は DEFAULT_TIMES を使う
DEFAULT_TIMES = [(19, 30), (19, 45)]
MONTH_TIMES = {
    12: [(19, 45)],        # 12月は 19:45 だけ
    1: [(20, 0)],          # 1月は 20:00 だけ
}
WEEKDAYS_ONLY = True       # 平日(月〜金)だけ
DAYS_AHEAD = 14            # 何日先まで見るか(お店の受付は2週間先まで)
AUTO_BOOK = True           # False にすると通知だけ
# 張り付きモードが見張る時間の幅(上の時刻が全部この中に入るようにしとく)
EARLIEST = (19, 30)
LATEST = (20, 0)
# =================================================

BOOK_URL = "https://book.squareup.com/appointments/jjrlxic0iqozmk/location/LZ3BS3Y7KEAKD/services/3CIYMNCBEMMPYIQDLU267PIZ"
API = "https://app.squareup.com/appointments/api/buyer/availability"
LOCATION_ID = "LZ3BS3Y7KEAKD"
SERVICE_ID = "OVJQUJSMSBROOCAAM44OAIOE"   # ヘアセット > 洋装
STAFF_TOKEN = "TMlZNABHoCnIPfIk"          # りり
STAFF_ID = "qnrg2pynk9mmo2"

JST = ZoneInfo("Asia/Tokyo")
STATE = pathlib.Path("state.json")
YOUBI = "月火水木金土日"


# ---------- 空き枠を調べる ----------
def fetch_slots(now):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = (start + dt.timedelta(days=DAYS_AHEAD + 1)) - dt.timedelta(milliseconds=1)
    body = {"search_availability_request": {"query": {"filter": {
        "start_at_range": {
            "start_at": start.isoformat(timespec="milliseconds"),
            "end_at": end.isoformat(timespec="milliseconds"),
        },
        "location_id": LOCATION_ID,
        "segment_filters": [{
            "service_variation_id": SERVICE_ID,
            "team_member_id_filter": {"any": [STAFF_TOKEN]},
        }],
    }}}}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Origin": "https://book.squareup.com",
        "Referer": "https://book.squareup.com/",
        "User-Agent": "Mozilla/5.0",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    slots = set()
    for a in data.get("availability", []):
        if a.get("available") and a.get("staff_id") == STAFF_ID:
            slots.add(dt.datetime.fromtimestamp(a["start"], JST))
    return sorted(t for t in slots if t > now)


def wanted(t):
    if WEEKDAYS_ONLY and t.weekday() >= 5:
        return False
    return (t.hour, t.minute) in MONTH_TIMES.get(t.month, DEFAULT_TIMES)


def label(t):
    return f"{t.month}/{t.day}({YOUBI[t.weekday()]}) {t:%H:%M}"


# ---------- 最新の予約記録を取り直す ----------
def refresh_booked(booked):
    """GitHub 上の最新の state.json を読み直して、ほかの実行が取った予約を booked に足す。
    (古い記録のまま動き出した実行が、同じ日にもう1枠取ってしまうのを防ぐ)"""
    import subprocess
    try:
        subprocess.run(["git", "fetch", "-q", "origin", "main"], timeout=20, check=True)
        out = subprocess.run(["git", "show", "origin/main:state.json"], timeout=10,
                             check=True, capture_output=True, text=True).stdout
        today = dt.datetime.now(JST).date().isoformat()
        latest = {k: v for k, v in json.loads(out).get("booked_days", {}).items() if k >= today}
        added = {k: v for k, v in latest.items() if k not in booked}
        booked.update(latest)
        return added
    except Exception:
        return {}


# ---------- LINE ----------
def send_line(text):
    token, uid = os.getenv("LINE_TOKEN"), os.getenv("LINE_USER_ID")
    if not token or not uid:
        print("LINE の設定(LINE_TOKEN / LINE_USER_ID)がまだやから通知は送らへん")
        return
    req = urllib.request.Request(
        "https://api.line.me/v2/bot/message/push",
        data=json.dumps({"to": uid, "messages": [{"type": "text", "text": text[:4900]}]}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    urllib.request.urlopen(req, timeout=20)
    print("LINE 送信OK")
