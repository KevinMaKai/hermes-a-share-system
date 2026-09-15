#!/usr/bin/env python3
# Kronos命中率月报 v2 — 适配嵌套结构 {generated_at, results:{code:{...}}}
import json, sys, urllib.request, datetime

HIST = "/home/admin/.hermes/scripts/kronos_pred_history.jsonl"
DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 30

def kline(sym, n=20):
    u = f"https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol={sym}&scale=240&ma=no&datalen={n}"
    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
    return {r["day"]: float(r["close"]) for r in json.loads(urllib.request.urlopen(req, timeout=15).read())}

rows = []
for line in open(HIST):
    if not line.strip(): continue
    rec = json.loads(line)
    gdate = rec.get("generated_at", "")[:10]
    cutoff = (datetime.date.today() - datetime.timedelta(days=DAYS)).isoformat()
    if gdate < cutoff: continue
    for code, r in rec.get("results", {}).items():
        rows.append({"gdate": gdate, "code": code, **{k: r.get(k) for k in ("last_date","last_close","pred_close_d1","pred_close_d5","up_votes","down_votes")}})

cache = {}
report = {"generated": datetime.datetime.now().isoformat(), "window_days": DAYS, "results": []}
for row in rows:
    code = row["code"]
    sym = ("sh" if code.startswith(("5", "6")) else "sz") + code
    try:
        if sym not in cache: cache[sym] = kline(sym)
        kl = cache[sym]; dates = sorted(kl.keys())
        ld = row.get("last_date"); base = row.get("last_close")
        if not ld or not base: continue
        idx = dates.index(ld) if ld in dates else None
        if idx is None: continue
        out = {"gdate": row["gdate"], "code": code, "base": base}
        for tag, key, off in (("d1", "pred_close_d1", 1), ("d5", "pred_close_d5", 5)):
            pred = row.get(key); act = kl[dates[idx+off]] if idx+off < len(dates) else None
            if pred and act:
                out[f"{tag}_pred_dir"] = "up" if pred > base else "dn"
                out[f"{tag}_act_dir"] = "up" if act > base else "dn"
                out[f"{tag}_hit"] = out[f"{tag}_pred_dir"] == out[f"{tag}_act_dir"]
                out[f"{tag}_err"] = round(abs(act - pred) / base * 100, 2)
        report["results"].append(out)
    except Exception as e:
        report["results"].append({"gdate": row["gdate"], "code": code, "err": str(e)[:60]})

d1 = [r for r in report["results"] if "d1_hit" in r]; d5 = [r for r in report["results"] if "d5_hit" in r]
report["summary"] = {
    "pred_records": len(rows), "d1_n": len(d1),
    "d1_hit_rate": round(sum(r["d1_hit"] for r in d1) / len(d1) * 100, 1) if d1 else None,
    "d1_avg_err_pct": round(sum(r["d1_err"] for r in d1) / len(d1), 2) if d1 else None,
    "d5_n": len(d5),
    "d5_hit_rate": round(sum(r["d5_hit"] for r in d5) / len(d5) * 100, 1) if d5 else None,
    "d5_avg_err_pct": round(sum(r["d5_err"] for r in d5) / len(d5), 2) if d5 else None,
    "note": "方向命中率+收盘误差%. 铁律:模型信号不单独触发交易,≥6/8票且同向才是加强信号"
}
json.dump(report, open("/home/admin/.hermes/scripts/kronos_hitrate.json", "w"), ensure_ascii=False, indent=1)
s = report["summary"]
print(f"📊 Kronos命中率({DAYS}日): 预测记录{rows and len(rows)}")
print(f"  D1: {s['d1_hit_rate']}%命中(n={s['d1_n']}, 误差{s['d1_avg_err_pct']}%)")
print(f"  D5: {s['d5_hit_rate']}%命中(n={s['d5_n']}, 误差{s['d5_avg_err_pct']}%)")
