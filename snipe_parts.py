"""ALiS永楽 自動予約チェッカーの「予約する・張り付く」部品(check.py から使う)"""
import datetime as dt

from core import *  # noqa: F401,F403
from book_parts import *  # noqa: F401,F403


def book(t, submit=True):
    """普段用:見つけた空き枠を予約する。結果を ("ok"|"held"|"fail", 説明) で返す。"""
    from playwright.sync_api import sync_playwright
    info = booking_info()
    if not info:
        return "fail", "予約用の Secrets(BOOK_LAST / BOOK_FIRST / BOOK_PHONE / BOOK_EMAIL)が足りへん"
    with sync_playwright() as p:
        browser, pg = new_page(p)
        step = "ページを開く"
        try:
            prepare(pg)
            step = "カレンダー表示"
            if not go_calendar(pg, t.date()):
                return "fail", "カレンダーで日付を選べへんかった"
            step = "時間を押して入力・送信"
            return checkout(pg, t, info, submit)
        except Exception as e:
            detail = str(e).splitlines()[0][:200] if isinstance(e, RuntimeError) else type(e).__name__
            return "fail", f"「{step}」でエラー {detail}"
        finally:
            browser.close()


def snipe(now, booked, log, submit=True, day=None, targets=None, open_shift=None):
    """張り付きモード:2週間後の同じ日の19:30/19:45 は、今日の19:30/19:45 ぴったりに開く。
    19:30 と 19:45 を同時に見張って、開いた瞬間に予約しにいく。
    1回失敗したら、画面を全部閉じて新しく開き直してから、もう一回いく。"""
    import time
    from playwright.sync_api import sync_playwright

    shift = open_shift if open_shift is not None else dt.timedelta(days=DAYS_AHEAD)
    if day is None:
        day = now.date() + dt.timedelta(days=DAYS_AHEAD)
    if targets is None:
        targets = []
        h, m = EARLIEST
        while (h, m) <= LATEST:
            t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=JST)
            if wanted(t) and t - shift + dt.timedelta(minutes=20) > now:
                targets.append(t)
            m += 15
            h, m = h + m // 60, m % 60
    if not targets or day.isoformat() in booked:
        return
    info = booking_info()
    if not info:
        log.append("張り付きモード:予約用の Secrets が足りへんから中止")
        return

    log.append("張り付きモード:" + "、".join(label(t) for t in targets) + " を狙う")
    first_open = min(t - shift for t in targets)
    last_give_up = max(t - shift for t in targets) + dt.timedelta(minutes=20)

    # 最初の枠が開く1分前まで待つ。待ってる間も1分ごとにキャンセル待ちを見て、空いたら取る
    while True:
        wait = (first_open - dt.timedelta(seconds=60) - dt.datetime.now(JST)).total_seconds()
        if wait <= 0:
            break
        try:
            for t in fetch_slots(dt.datetime.now(JST)):
                d = t.date().isoformat()
                if not wanted(t) or t.date() == day or d in booked:
                    continue
                refresh_booked(booked)
                if d in booked:
                    continue
                result, msg = book(t)
                log.append(f"(待機中のキャンセル待ち) {label(t)} の予約: {msg}")
                if result == "ok":
                    booked[d] = label(t)
                    send_line(f"🎉 予約取れたで！\nALiS永楽 ヘアセット(洋装) りりさん\n📅 {label(t)}\n\n行かれへん時は早めにキャンセルしてな。")
        except Exception:
            pass
        time.sleep(max(1, min(60, (first_open - dt.timedelta(seconds=60) - dt.datetime.now(JST)).total_seconds())))
    refresh_booked(booked)
    if day.isoformat() in booked:
        log.append(f"張り付きモード:{booked[day.isoformat()]} がもう予約済みやから中止")
        return

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")

        def fresh():
            """まっさらな画面を開いて、メニューとりりさんを選んだ状態で待機させる。"""
            ctx = browser.new_context(locale="ja-JP", timezone_id="Asia/Tokyo",
                                      viewport={"width": 390, "height": 844})
            pg = ctx.new_page()
            pg.set_default_timeout(15000)
            try:
                prepare(pg)
            except Exception:
                pass
            return ctx, pg

        ctx, pg = fresh()
        tries = {}
        try:
            while dt.datetime.now(JST) < last_give_up:
                n = dt.datetime.now(JST)
                try:
                    open_now = set(fetch_slots(n))
                except Exception:
                    time.sleep(1)
                    continue
                pending = [t for t in targets
                           if t - shift <= n < t - shift + dt.timedelta(minutes=20) and t in open_now]
                if not pending:
                    if n.second % 30 == 0:
                        refresh_booked(booked)
                        if day.isoformat() in booked:
                            log.append(f"張り付きモード:{booked[day.isoformat()]} がもう予約済みやから中止")
                            return
                    time.sleep(1)
                    continue
                t = min(pending, key=lambda x: tries.get(x, 0))
                tries[t] = tries.get(t, 0) + 1
                stamp = n.strftime("%H:%M:%S")
                step = "カレンダー表示"
                try:
                    if not pg.url.endswith("/services/3CIYMNCBEMMPYIQDLU267PIZ"):
                        prepare(pg)
                    if not go_calendar(pg, day):
                        raise RuntimeError("カレンダーで日付を選べへんかった")
                    step = "時間を押して入力・送信"
                    result, msg = checkout(pg, t, info, submit)
                except Exception as e:
                    detail = str(e).splitlines()[0][:200] if isinstance(e, RuntimeError) else type(e).__name__
                    result, msg = "fail", f"「{step}」でエラー {detail}"
                log.append(f"張り付きモード {stamp} {label(t)}: {msg}")
                if result in ("ok", "held"):
                    if result == "ok":
                        booked[day.isoformat()] = label(t)
                        send_line(f"🎉 予約取れたで！\nALiS永楽 ヘアセット(洋装) りりさん\n📅 {label(t)}\n\n行かれへん時は早めにキャンセルしてな。")
                    return
                # 失敗したら画面を閉じて、まっさらな状態から開き直す
                ctx.close()
                ctx, pg = fresh()
            log.append("張り付きモード:時間切れで取れへんかった")
        except Exception as e:
            log.append(f"張り付きモード:エラー {type(e).__name__}")
        finally:
            try:
                ctx.close()
            except Exception:
                pass
            browser.close()
