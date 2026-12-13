#!/usr/bin/env python3
"""抓取臺灣證券交易所官方公開資料，產生 data.json。

只用 Python 標準函式庫。
資料來源（皆為臺灣證券交易所 TWSE 官方網站公開查詢介面）：
  - 市場成交資訊 FMTQIK：加權指數每日收盤、漲跌、成交金額
    https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK
  - 三大法人買賣金額統計表 BFI82U：外資、投信、自營商買賣超
    https://www.twse.com.tw/rwd/zh/fund/BFI82U

八大官股（八大公股行庫）買賣超：證交所沒有官方彙總表，
改抓 HiStock「八大官股銀行／公股行庫買賣超排名」公開頁面
（https://histock.tw/stock/broker8.aspx），口徑為買超／賣超
前 30 名內加總，不是全市場合計，頁面會括號標明來源供參考。
此區抓取失敗時保留舊資料並標示，不影響官方資料更新。

失敗原則：官方必要資料抓取失敗就以非零狀態結束，
不覆寫既有 data.json，絕不寫入假資料。
"""
import html as html_mod
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.request
import urllib.error
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data.json")
TAIPEI = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (compatible; tw-stock-dashboard/1.0)",
      "Accept": "application/json"}


def fetch_json(url, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001 - 回報後重試
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"抓取失敗 {url}: {last}")


def num(s):
    if s is None:
        return None
    s = str(s).replace(",", "").strip()
    if s in ("", "--", "-"):
        return None
    return float(s)


def roc_to_iso(s):
    """115/12/11 -> 2026-12-11"""
    y, m, d = s.strip().split("/")
    return f"{int(y) + 1911:04d}-{int(m):02d}-{int(d):02d}"


def month_starts(today, months):
    """回傳最近 months 個月的每月 1 日（含本月），舊到新。"""
    out = []
    y, m = today.year, today.month
    for _ in range(months):
        out.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def fetch_index(today, months=43):
    """近三年半（43 個月）加權指數日資料。"""
    rows = {}
    for ms in month_starts(today, months):
        url = ("https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK"
               f"?date={ms:%Y%m%d}&response=json")
        j = fetch_json(url)
        time.sleep(0.25)
        if j.get("stat") != "OK":
            # 未來月份或尚無資料的月份略過；歷史月份異常則視為失敗
            if ms < date(today.year, today.month, 1):
                raise RuntimeError(f"FMTQIK {ms:%Y-%m} 回傳異常: {j.get('stat')}")
            continue
        for r in j.get("data", []):
            # 日期, 成交股數, 成交金額, 成交筆數, 加權指數, 漲跌點數
            iso = roc_to_iso(r[0])
            if iso > today.isoformat():
                continue
            rows[iso] = {
                "date": iso,
                "close": num(r[4]),
                "change": num(r[5]),
                "value": num(r[2]),  # 成交金額（元）
            }
    series = [rows[k] for k in sorted(rows) if rows[k]["close"] is not None]
    if len(series) < 250:
        raise RuntimeError(f"加權指數歷史資料不足：僅 {len(series)} 日")
    return series


def fetch_institutional(trading_dates, keep=60):
    """最近 keep 個交易日的三大法人買賣超（元）。"""
    out = []
    for iso in trading_dates[-keep:]:
        ymd = iso.replace("-", "")
        url = ("https://www.twse.com.tw/rwd/zh/fund/BFI82U"
               f"?dayDate={ymd}&type=day&response=json")
        j = fetch_json(url)
        time.sleep(0.25)
        if j.get("stat") != "OK" or not j.get("data"):
            raise RuntimeError(f"BFI82U {iso} 無資料（stat={j.get('stat')}），不寫入不完整資料")
        m = {r[0]: num(r[3]) for r in j["data"]}  # 單位名稱 -> 買賣差額
        foreign = m.get("外資及陸資(不含外資自營商)")
        trust = m.get("投信")
        dealer_self = m.get("自營商(自行買賣)")
        dealer_hedge = m.get("自營商(避險)")
        if None in (foreign, trust, dealer_self, dealer_hedge):
            raise RuntimeError(f"BFI82U {iso} 欄位不完整: {list(m)}")
        out.append({
            "date": iso,
            "foreign": foreign,
            "trust": trust,
            "dealer": dealer_self + dealer_hedge,
            "total": foreign + trust + dealer_self + dealer_hedge,
        })
    return out


GOV_BANKS = ["合庫", "土銀", "台銀", "台企銀", "彰銀", "第一金", "兆豐銀", "華南永昌"]
GOV_SOURCE = {"name": "HiStock－八大官股銀行／公股行庫買賣超排名（非官方彙整）",
              "url": "https://histock.tw/stock/broker8.aspx"}


def _parse_gov_list(block, expect_date):
    """解析一個 ul.stock-list（買超或賣超 Top 30），回傳列清單（金額單位：元）。"""
    rows = []
    for li in re.findall(r"<li[^>]*title=\"([^\"]*)\"[^>]*>(.*?)</li>", block, re.S):
        title, body = html_mod.unescape(li[0]), li[1]
        m = re.match(r"(\d{4}-\d{2}-\d{2}).*Top\.(\d+)\s*:\s*(.+?)\s*\(([^)]+)\)\s*合計：([-\d,\.]+)萬元", title)
        if not m:
            continue
        row_date, _rank, name, code, total_wan = m.groups()
        if row_date != expect_date:
            raise RuntimeError(f"HiStock 日期不符：頁面 {row_date}，預期 {expect_date}")
        spans = re.findall(r"<span class=\"w70\">([^<]*)</span>", body)
        if len(spans) != 9:
            raise RuntimeError(f"HiStock 欄位數異常（{name}）：{len(spans)}")
        vals_wan = [num(s) for s in spans]
        if any(v is None for v in vals_wan):
            raise RuntimeError(f"HiStock 數值無法解析（{name}）：{spans}")
        banks = {b: round(v * 10000) for b, v in zip(GOV_BANKS, vals_wan[:8])}
        total = round(vals_wan[8] * 10000)
        # 合計應約等於八行庫加總（頁面四捨五入容許小誤差）
        if abs(sum(banks.values()) - total) > 100000:
            raise RuntimeError(f"HiStock 合計與行庫加總不符（{name}）")
        if abs(total - round(num(total_wan) * 10000)) > 10000:
            raise RuntimeError(f"HiStock 標題合計不符（{name}）")
        rows.append({"name": name.strip(), "code": code.strip(),
                     "banks": banks, "total": total})
    return rows


def fetch_gov_banks(data_date, old_gov):
    """抓 HiStock 八大官股買超／賣超 Top 30。失敗時拋錯，由呼叫端保留舊資料。"""
    url = f"https://histock.tw/stock/broker8.aspx?d={data_date}"
    last = None
    page = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; tw-stock-dashboard/1.0)",
                "Accept": "text/html"})
            with urllib.request.urlopen(req, timeout=25) as r:
                page = r.read().decode("utf-8", "ignore")
            break
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    if page is None:
        raise RuntimeError(f"HiStock 抓取失敗：{last}")
    blocks = re.findall(r"<ul class=\"stock-list\">(.*?)</ul>", page, re.S)
    if len(blocks) < 2:
        raise RuntimeError(f"HiStock 頁面結構異常：stock-list 僅 {len(blocks)} 個")
    buy = _parse_gov_list(blocks[0], data_date)
    sell = _parse_gov_list(blocks[1], data_date)
    if len(buy) != 30 or len(sell) != 30:
        raise RuntimeError(f"HiStock 列數異常：買超 {len(buy)}、賣超 {len(sell)}（預期各 30）")
    if any(r["total"] <= 0 for r in buy) or any(r["total"] >= 0 for r in sell):
        raise RuntimeError("HiStock 買超／賣超正負號異常")
    buy_sum = sum(r["total"] for r in buy)
    sell_sum = sum(r["total"] for r in sell)
    net = buy_sum + sell_sum
    per_bank = {b: sum(r["banks"][b] for r in buy + sell) for b in GOV_BANKS}
    # 歷史累積：沿用舊 data.json 的每日前30相抵值，同日覆寫，保留最近 250 日
    history = []
    if old_gov and old_gov.get("available"):
        history = [h for h in old_gov.get("history", []) if h.get("date") != data_date]
    history.append({"date": data_date, "net_top30": net,
                    "buy_top30": buy_sum, "sell_top30": sell_sum})
    history = sorted(history, key=lambda h: h["date"])[-250:]
    return {
        "available": True,
        "date": data_date,
        "source_note": "（來源：HiStock 彙整，非臺灣證券交易所官方資料，僅供參考）",
        "basis": "買超／賣超前 30 名內加總口徑，不是全市場八大官股合計；各行庫進出同為前 30 名範圍內加總。",
        "buy_top30_total": buy_sum,
        "sell_top30_total": sell_sum,
        "net_top30": net,
        "per_bank_top30": per_bank,
        "buy_top10": buy[:10],
        "sell_top10": sell[:10],
        "history": history,
        "history_note": ("歷史累積自本頁開始保存之日起逐日累積"
                         + ("，目前僅 1 日，累積中。" if len(history) < 2 else f"，目前 {len(history)} 日。")),
    }


def load_old_gov():
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.load(f).get("gov_banks")
    except Exception:  # noqa: BLE001 - 無舊檔或損壞就視為無舊資料
        return None


def ma(series, n, i=None):
    if i is None:
        i = len(series) - 1
    if i + 1 < n:
        return None
    return sum(series[i - n + 1:i + 1]) / n


def log_returns(closes):
    return [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]


def build(index, inst, today, gov):
    closes = [r["close"] for r in index]
    dates = [r["date"] for r in index]
    latest = index[-1]
    prev_close = closes[-2]
    change = latest["change"] if latest["change"] is not None else closes[-1] - prev_close

    # --- 高低點位（收盤價口徑） ---
    def hi_lo(n):
        seg = index[-n:]
        hi = max(seg, key=lambda r: r["close"])
        lo = min(seg, key=lambda r: r["close"])
        return {"days": n,
                "high": hi["close"], "high_date": hi["date"],
                "low": lo["close"], "low_date": lo["date"]}

    ranges = [hi_lo(20), hi_lo(60), hi_lo(250)]

    # 支撐壓力梯形：以均線與各期高低點組成價位梯
    ladder_raw = [
        ("一年低點", ranges[2]["low"]), ("60 日低點", ranges[1]["low"]),
        ("20 日低點", ranges[0]["low"]), ("季線（60 日均）", ma(closes, 60)),
        ("月線（20 日均）", ma(closes, 20)), ("目前收盤", closes[-1]),
        ("20 日高點", ranges[0]["high"]), ("60 日高點", ranges[1]["high"]),
        ("一年高點", ranges[2]["high"]),
    ]
    ladder = []
    for label, v in sorted(ladder_raw, key=lambda x: x[1]):
        if ladder and abs(v - ladder[-1]["value"]) / v < 0.001:
            ladder[-1]["label"] += "／" + label
        else:
            ladder.append({"label": label, "value": round(v, 2)})

    # --- 未來 5/20 日統計預估區間（近 60 日對數報酬） ---
    rets60 = log_returns(closes[-61:])
    mu60, sd60 = statistics.mean(rets60), statistics.pstdev(rets60)
    stat_range = {}
    for h in (5, 20):
        mid = closes[-1] * math.exp(mu60 * h)
        stat_range[str(h)] = {
            "mid": round(mid, 2),
            "low1": round(closes[-1] * math.exp(mu60 * h - sd60 * math.sqrt(h)), 2),
            "high1": round(closes[-1] * math.exp(mu60 * h + sd60 * math.sqrt(h)), 2),
            "low2": round(closes[-1] * math.exp(mu60 * h - 2 * sd60 * math.sqrt(h)), 2),
            "high2": round(closes[-1] * math.exp(mu60 * h + 2 * sd60 * math.sqrt(h)), 2),
        }

    # --- 標準差五線譜：三年半價格對時間線性迴歸 ±1σ/±2σ（殘差標準差） ---
    n = len(closes)
    xs = list(range(n))
    mx, my = statistics.mean(xs), statistics.mean(closes)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, closes)) / sum((x - mx) ** 2 for x in xs)
    intercept = my - slope * mx
    resid = [y - (intercept + slope * x) for x, y in zip(xs, closes)]
    sigma = statistics.pstdev(resid)
    trend_now = intercept + slope * (n - 1)
    z = (closes[-1] - trend_now) / sigma
    if z >= 2:
        zone = "位於 +2σ 之上（歷史相對高檔區）"
    elif z >= 1:
        zone = "位於 +1σ 與 +2σ 之間（相對偏高）"
    elif z >= 0:
        zone = "位於趨勢線與 +1σ 之間（相對中性偏高）"
    elif z >= -1:
        zone = "位於趨勢線與 −1σ 之間（相對中性偏低）"
    elif z >= -2:
        zone = "位於 −1σ 與 −2σ 之間（相對偏低）"
    else:
        zone = "位於 −2σ 之下（歷史相對低檔區）"

    # --- 三大法人統計 ---
    value_by_date = {r["date"]: r["value"] for r in index}
    for r in inst:
        v = value_by_date.get(r["date"])
        r["market_value"] = v
        r["foreign_ratio"] = (r["foreign"] / v * 100) if v else None

    def cum(key, days):
        return sum(r[key] for r in inst[-days:])

    streak = 0
    sign = 1 if inst[-1]["foreign"] > 0 else -1 if inst[-1]["foreign"] < 0 else 0
    for r in reversed(inst):
        s = 1 if r["foreign"] > 0 else -1 if r["foreign"] < 0 else 0
        if s == sign and s != 0:
            streak += 1
        else:
            break
    last20 = inst[-20:]
    inst_stats = {
        "cum": {k: {str(d): cum(k, d) for d in (5, 10, 20)}
                for k in ("foreign", "trust", "dealer", "total")},
        "foreign_streak_days": streak,
        "foreign_streak_side": "連買" if sign > 0 else "連賣" if sign < 0 else "持平",
        "last20_buy_days": sum(1 for r in last20 if r["foreign"] > 0),
        "last20_sell_days": sum(1 for r in last20 if r["foreign"] < 0),
        "last20_max_buy": max(last20, key=lambda r: r["foreign"]),
        "last20_max_sell": min(last20, key=lambda r: r["foreign"]),
    }

    # --- 未來三個月情境（63 個交易日，對數常態分位數） ---
    rets250 = log_returns(closes[-251:])
    mu, sd = statistics.mean(rets250), statistics.pstdev(rets250)
    horizon = 63
    # 標準常態分位數：10% -1.2816, 25% -0.6745, 50% 0, 75% 0.6745, 90% 1.2816
    def quantile_price(qz, h=horizon):
        return round(closes[-1] * math.exp(mu * h + qz * sd * math.sqrt(h)), 2)

    scenarios = {
        "horizon_trading_days": horizon,
        "daily_mu_pct": mu * 100,
        "daily_sd_pct": sd * 100,
        "optimistic": quantile_price(0.6745),   # 75 分位
        "neutral": quantile_price(0.0),          # 50 分位
        "conservative": quantile_price(-0.6745),  # 25 分位
        "range_low": quantile_price(-1.2816),    # 10 分位
        "range_high": quantile_price(1.2816),    # 90 分位
        # 每週（5 交易日）情境路徑，供畫圖
        "path": [
            {"day": h,
             "optimistic": quantile_price(0.6745, h),
             "neutral": quantile_price(0.0, h),
             "conservative": quantile_price(-0.6745, h)}
            for h in range(0, horizon + 1, 7)
        ] + [{"day": horizon,
              "optimistic": quantile_price(0.6745),
              "neutral": quantile_price(0.0),
              "conservative": quantile_price(-0.6745)}],
    }

    return {
        "generated_at": datetime.now(TAIPEI).isoformat(timespec="seconds"),
        "data_date": latest["date"],
        "sources": [
            {"name": "臺灣證券交易所－市場成交資訊（FMTQIK）",
             "url": "https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK"},
            {"name": "臺灣證券交易所－三大法人買賣金額統計表（BFI82U）",
             "url": "https://www.twse.com.tw/rwd/zh/fund/BFI82U"},
            GOV_SOURCE,
        ],
        "index": {
            "latest": {"date": latest["date"], "close": closes[-1],
                       "change": round(change, 2),
                       "change_pct": round(change / prev_close * 100, 2),
                       "value": latest["value"],
                       "ma20": round(ma(closes, 20), 2),
                       "ma60": round(ma(closes, 60), 2)},
            "daily": [{"date": r["date"], "close": r["close"],
                       "ma20": (round(ma(closes, 20, i), 2) if ma(closes, 20, i) else None),
                       "ma60": (round(ma(closes, 60, i), 2) if ma(closes, 60, i) else None)}
                      for i, r in enumerate(index)],
            "ranges": ranges,
            "ladder": ladder,
            "stat_range": stat_range,
            "stat_range_basis": "近 60 個交易日對數報酬平均與標準差，區間為 ±1σ／±2σ（統計區間，非保證）",
        },
        "five_line": {
            "basis_days": n,
            "from_date": dates[0], "to_date": dates[-1],
            "slope_per_day": slope, "intercept": intercept, "sigma": sigma,
            "trend_now": round(trend_now, 2),
            "bands_now": {
                "plus2": round(trend_now + 2 * sigma, 2),
                "plus1": round(trend_now + sigma, 2),
                "trend": round(trend_now, 2),
                "minus1": round(trend_now - sigma, 2),
                "minus2": round(trend_now - 2 * sigma, 2),
            },
            "z": round(z, 3), "zone": zone,
            "note": "以過去三年半加權指數收盤對時間作線性迴歸，σ 為殘差標準差；位階僅描述相對歷史趨勢的位置。",
        },
        "institutional": {"daily": inst, "stats": inst_stats,
                          "note": "外資為「外資及陸資（不含外資自營商）」買賣差額；自營商為自行買賣＋避險；佔成交金額比＝外資買賣超÷當日市場成交金額。"},
        "gov_banks": gov,
        "scenarios": scenarios,
    }


def main():
    today = datetime.now(TAIPEI).date()
    print(f"[fetch] 基準日（台北）{today}")
    index = fetch_index(today)
    print(f"[fetch] 加權指數 {len(index)} 日，最新 {index[-1]['date']} 收盤 {index[-1]['close']}")
    inst = fetch_institutional([r["date"] for r in index], keep=60)
    print(f"[fetch] 三大法人 {len(inst)} 日，最新 {inst[-1]['date']} "
          f"外資買賣超 {inst[-1]['foreign'] / 1e8:.1f} 億")
    if inst[-1]["date"] != index[-1]["date"]:
        raise RuntimeError("指數與三大法人最新日期不一致，不寫入")
    old_gov = load_old_gov()
    try:
        gov = fetch_gov_banks(index[-1]["date"], old_gov)
        print(f"[fetch] 八大官股（HiStock 前30口徑）{gov['date']} "
              f"相抵 {gov['net_top30'] / 1e8:.1f} 億")
    except Exception as e:  # noqa: BLE001 - 非官方補充資料，失敗保留舊資料
        print(f"[warn] 八大官股抓取失敗：{e}", file=sys.stderr)
        if old_gov and old_gov.get("available"):
            gov = dict(old_gov)
            gov["stale_note"] = f"本次抓取失敗（{e}），以下為 {gov.get('date')} 的舊資料。"
        else:
            gov = {"available": False,
                   "note": (f"八大官股本次抓取失敗（{e}），暫無數字。"
                            "（來源：HiStock 彙整，非臺灣證券交易所官方資料，僅供參考）")}
    data = build(index, inst, today, gov)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, OUT)
    print(f"[ok] 已寫入 {OUT}（資料日期 {data['data_date']}）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        print(f"[error] {e}；保留既有 data.json 不覆寫", file=sys.stderr)
        sys.exit(1)
