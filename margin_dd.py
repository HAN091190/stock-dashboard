"""融資餘額 vs 大盤跌幅（自高點起算）每日追蹤。

每個交易日晚上融資公布後（約 21:00）執行：
1. 從證交所 FMTQIK 取得高點以來每天的加權指數收盤
2. 從證交所 MI_MARGN 補齊每天的上市融資餘額（只抓缺少的日子）
3. 計算「融資餘額較高點日減少 %」與「大盤距高點跌幅 %」，寫入 docs/margin_dd.json
4. 若今天的融資是這次新加入的，寫出 margin_alert.md 供 LINE 推播

高點日：config.json 的 margin_dd.peak_date 之後收盤最高的那一天（創新高時自動換成新高點）。
用法：python margin_dd.py [docs/margin_dd.json]
"""
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import chips

ROOT = Path(__file__).parent
SITE = "https://han091190.github.io/stock-dashboard/"
MAX_FETCH = 45  # 單次最多補抓幾天，避免對證交所請求過多


def month_starts(start, end):
    d = start.replace(day=1)
    while d <= end:
        yield d
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def index_closes(start, end):
    """{日期: 收盤} — FMTQIK 一次回傳整個月。"""
    out = {}
    for m in month_starts(start, end):
        for r in chips.all_rows(chips.twse("afterTrading/FMTQIK", date=m.strftime("%Y%m01"))):
            if r and re.match(r"\d+/\d+/\d+", str(r[0])):
                d = chips.roc_to_iso(r[0])
                if start.isoformat() <= d <= end.isoformat():
                    out[d] = chips.num(r[4])
    return out


def margin_on(d):
    """指定日期的上市融資餘額（億元）；還沒公布回傳 None。"""
    rows = chips.all_rows(chips.twse("marginTrading/MI_MARGN", date=d.replace("-", ""), selectType="MS"))
    amt = chips.find_row(rows, "融資金額")
    v = chips.num(amt[-1]) if amt else None
    return round(v / 1e5, 2) if v else None  # 仟元 → 億元


def build(prev, cfg, today):
    start = date.fromisoformat(cfg.get("peak_date", "2026-10-06"))
    closes = index_closes(start, today)
    if not closes:
        raise RuntimeError("查無加權指數資料")
    peak = max(closes, key=lambda d: closes[d])

    margins = {d["date"]: d.get("margin_bn") for d in (prev or {}).get("days", []) if d.get("margin_bn")}
    added = []
    for d in sorted(closes):
        if d < peak or d in margins:
            continue
        if len(added) >= MAX_FETCH:
            break
        try:
            v = margin_on(d)
        except Exception as e:
            print(f"[margin_dd] {d} 融資抓取失敗：{e}", file=sys.stderr)
            continue
        if v is None:
            print(f"[margin_dd] {d} 融資尚未公布")
            continue
        margins[d] = v
        added.append(d)

    if peak not in margins:
        raise RuntimeError(f"高點日 {peak} 沒有融資資料")
    p_idx, p_mg = closes[peak], margins[peak]
    days = [{"date": d, "index": closes[d], "margin_bn": margins[d],
             "dd_pct": round((closes[d] / p_idx - 1) * 100, 2),
             "mg_pct": round((margins[d] / p_mg - 1) * 100, 2)}
            for d in sorted(closes) if d >= peak and d in margins]
    data = {"updated": datetime.now(chips.TZ_TW).strftime("%Y-%m-%d %H:%M"),
            "peak": {"date": peak, "index": p_idx, "margin_bn": p_mg}, "days": days}
    return data, added


def alert_text(data):
    last, pk = data["days"][-1], data["peak"]
    prev = data["days"][-2] if len(data["days"]) > 1 else None
    chg = f"（{last['margin_bn'] - prev['margin_bn']:+,.1f} 億）" if prev else ""
    return (f"融資已公布 {last['date'][5:].replace('-', '/')}\n"
            f"融資餘額 {last['margin_bn']:,.1f} 億{chg}\n"
            f"自 {pk['date'][5:].replace('-', '/')} 高點：融資 {last['mg_pct']:+.1f}%｜大盤 {last['dd_pct']:+.1f}%\n"
            f"對比圖：{SITE}#margin-dd\n")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "margin_dd.json"
    prev = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8")).get("margin_dd", {})
    today = datetime.now(chips.TZ_TW).date()
    data, added = build(prev, cfg, today)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    last = data["days"][-1]
    print(f"完成：{len(data['days'])} 天，新增 {added or '無'}；最新 {last['date']} "
          f"融資 {last['mg_pct']:+.1f}%、大盤 {last['dd_pct']:+.1f}%")
    if cfg.get("line_push", True) and last["date"] == today.isoformat() and last["date"] in added:
        (ROOT / "margin_alert.md").write_text(alert_text(data), encoding="utf-8")


if __name__ == "__main__":
    main()
