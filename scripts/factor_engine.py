#!/usr/bin/env python3
# 因子打分引擎 v1.0 — 三因子: 60日低波动+20日反转+量能收缩
# 用法: python3 factor_engine.py [输出json路径]
import json, urllib.request, datetime, math, time, sys

W = '/home/admin/.hermes/skills/research/a-share-etf-strategy/tech_watchlist.json'
OUT = sys.argv[1] if len(sys.argv) > 1 else '/home/admin/.hermes/scripts/factor_scores.json'

d = json.load(open(W))
pool = []
for grp in ['companies','robot_crob_watch','cycle_gap_watch','storage_module_watch','ai_compute_watch']:
    if grp in d:
        members = d[grp].get('members', d[grp]) if isinstance(d[grp], dict) else {}
        for name, m in (members.items() if isinstance(members, dict) else []):
            code = m.get('code') if isinstance(m, dict) else None
            if code and code[0] in '036' and '.' not in code:
                pool.append((name, code))

def kline(sym, n=70):
    u = f"https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol={sym}&scale=240&ma=no&datalen={n}"
    req = urllib.request.Request(u, headers={"User-Agent":"Mozilla/5.0"})
    return json.loads(urllib.request.urlopen(req, timeout=12).read())

results = []
for name, code in pool:
    sym = ('sh' if code.startswith('6') else 'sz') + code
    try:
        rows = kline(sym)
        if len(rows) < 60: continue
        closes = [float(r['close']) for r in rows]
        vols = [float(r['volume']) for r in rows]
        last = closes[-1]
        rets = [(closes[i]/closes[i-1]-1) for i in range(1, len(closes))][-60:]
        vol = math.sqrt(sum(r*r for r in rets)/len(rets)) * math.sqrt(250) * 100
        mom20 = (last/closes[-21]-1)*100
        vr = sum(vols[-5:])/5 / (sum(vols[-60:])/60)
        lo120 = min(closes)
        pos = (last/lo120-1)*100
        results.append({'name': name, 'code': code, 'vol': round(vol,1), 'mom20': round(-mom20,1), 'vratio': round(vr,2), 'above_low': round(pos,1)})
        time.sleep(0.35)
    except Exception:
        pass

for f in ['vol','mom20','vratio']:
    results.sort(key=lambda x: x[f])
    n = len(results)
    for i, r in enumerate(results): r[f+'_score'] = round((i+1)/n*100)
for r in results:
    r['total'] = round((r['vol_score'] + r['mom20_score'] + r['vratio_score'])/3)

results.sort(key=lambda x: -x['total'])
out = {'generated': datetime.datetime.now().isoformat(), 'note': '三因子:低波动+20日反转+量能收缩.分高=杀跌末端安静', 'top': results[:12], 'all_count': len(results)}
json.dump(out, open(OUT,'w'), ensure_ascii=False, indent=1)
print(f"TOP5: " + " | ".join(f"{r['name']}{r['total']}分" for r in results[:5]))
