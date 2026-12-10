"""ALiS永楽 自動予約チェッカー(これを動かす)
ヘアセット 洋装 / りりさん / 平日 19:30〜19:45 スタートの枠が空いたら自動で予約する。
設定は core.py の上の方。1日1枠まで(お店のルールで同じ日に2枠は不可)。
"""
import datetime as dt
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from core import *  # noqa: E402,F401,F403
from book_parts import *  # noqa: E402,F401,F403
from snipe_parts import *  # noqa: E402,F401,F403


# ---------- メイン ----------
def main():
    now = dt.datetime.now(JST)
    today = now.date().isoformat()
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    state.setdefault("notified", [])
    booked = state.setdefault("booked_days", {})   # {"2026-11-12": "11/12(水) 19:30"}
    log = [f"## チェック結果 {now:%m/%d %H:%M}"]

    # 「予約済みを解除する日」(例: 11/12 、全部なら all)
    unbook = (os.getenv("UNBOOK_DAY") or "").strip()
    if unbook:
        for day in list(booked):
            d = dt.date.fromisoformat(day)
            if unbook.lower() == "all" or unbook in (f"{d.month}/{d.day}", f"{d.month:02d}/{d.day:02d}"):
                log.append(f"{booked.pop(day)} の予約済み記録を消した(その日もまた狙う)")

    # 「自分で予約した日」(例: 11/30 、何日かあるなら 11/30,12/2)→ その日はボットが取らへん
    for part in (os.getenv("BOOKED_DAY") or "").replace("、", ",").replace(" ", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            m, d = (int(x) for x in part.split("/"))
            day = dt.date(now.year, m, d)
            if day < now.date():
                day = dt.date(now.year + 1, m, d)
            booked[day.isoformat()] = f"{m}/{d}(自分で予約)"
            log.append(f"{m}/{d} を「自分で予約した日」にした(この日はボットは取らへん)")
        except Exception:
            log.append(f"「{part}」は日付として読まれへんかった(11/30 みたいに入れてな)")

    # 過ぎた日の記録は消す
    for day in [d for d in booked if d < today]:
        booked.pop(day)

    if os.getenv("TEST_LINE") == "true":
        send_line("✅ テスト通知：空き枠チェッカーとLINEがつながったで")

    slots = fetch_slots(now)
    hits = [t for t in slots if wanted(t)]
    log.append(f"りりさんの空き枠(全時間帯): {len(slots)} 件 / 条件に合う枠: {len(hits)} 件")
    log += [f"- {label(t)}" for t in hits]
    if booked:
        log.append("予約済みの日: " + "、".join(booked[d] for d in sorted(booked)))

    # 予約テスト:一番先の枠で入力まで試す(送信はしない)
    # 狙ってる時間帯の枠では絶対にテストせえへん(テストで仮押さえしてまうから)
    test_slots = [t for t in slots if not wanted(t)]
    if os.getenv("TEST_BOOKING") == "true" and test_slots:
        t = test_slots[-1]
        result, msg = book(t, submit=False)
        log.append(f"予約テスト {label(t)}: {msg}")
        send_line(f"🧪 予約テスト({label(t)}):{msg}")

    # 張り付きモード:15:40〜20:45 の間に動いた時だけ(GitHubが遅れても間に合うよう、早めから待つ)
    if AUTO_BOOK and (dt.time(15, 40) <= now.time() <= dt.time(LATEST[0] + 1, LATEST[1] % 60)):
        snipe(now, booked, log)
        now = dt.datetime.now(JST)
        slots = fetch_slots(now)
        hits = [t for t in slots if wanted(t)]

    if hits:
        added = refresh_booked(booked)
        if added:
            log.append("最新の記録で予約済みになってた日: " + "、".join(added.values()))
    done = set(state["notified"])
    for t in hits:
        day = t.date().isoformat()
        if day in booked or (not AUTO_BOOK and t.isoformat() in done):
            continue
        if AUTO_BOOK:
            result, msg = book(t)
            log.append(f"{label(t)} の予約: {msg}")
            if result == "ok":
                booked[day] = label(t)
                send_line(f"🎉 予約取れたで！\nALiS永楽 ヘアセット(洋装) りりさん\n📅 {label(t)}\n\n行かれへん時は早めにキャンセルしてな。")
            else:
                if t.isoformat() not in done:
                    send_line(f"⚠️ りりさんに空き({label(t)})が出たけど自動予約できへんかった。\n理由:{msg}\n\n急いで手動で👇\n{BOOK_URL}")
                done.add(t.isoformat())
        else:
            done.add(t.isoformat())
            send_line(f"🔔 りりさんに空きが出たで！\nALiS永楽 ヘアセット(洋装)\n・{label(t)}\n\n早めに予約してな👇\n{BOOK_URL}")
    state["notified"] = sorted(done & {t.isoformat() for t in hits})
    state.pop("booked", None)

    refresh_booked(booked)          # 保存する直前にも、ほかの実行が取った予約を取り込む
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    text = "\n".join(log)
    notable = len([l for l in log if not l.startswith("予約済みの日")]) > 2
    if notable or os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch":
        lf = pathlib.Path("log.md")
        old_lines = lf.read_text(encoding="utf-8").splitlines() if lf.exists() else []
        lf.write_text("\n".join((old_lines + [""] + log)[-400:]) + "\n", encoding="utf-8")
    print(text)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
