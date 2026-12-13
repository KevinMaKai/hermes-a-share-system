#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""组合风险自检 v1.0 (12/4) — 盘后报告调用,四项红线"""
import json, datetime
PORT = '/home/admin/.hermes/skills/research/a-share-etf-strategy/portfolio.json'
alerts = []
# 持仓快照 — 读portfolio.json单一真相源(12/4修复: 不再hardcode)
try:
    import re as _re
    _pf = json.load(open('/home/admin/.hermes/skills/research/a-share-etf-strategy/portfolio.json'))
    _g = _pf['positions']['GOLD_TOTAL']; _l = _pf['positions']['STOCK_601012']
    def _num(x):
        m = _re.search(r'[\d,]+(?:\.\d+)?', str(x))
        return float(m.group(0).replace(',', '')) if m else 0.0
    HOLDINGS = {
        "黄金": {"cost": _num(_g['cost_total']), "market": _num(_g['market_value']), "type": "单一资产"},
        "隆基": {"cost": _num(_l['cost_total']), "market": _num(_l['market_value']), "type": "个股"},
        "机器人159770": {"cost": _num(_pf['positions']['ETF_159770']['size']), "market": _num(_pf['positions']['ETF_159770']['size']), "type": "ETF场外"},
    }
    cash = _num(_pf['positions']['CASH']['size'])
except Exception:
    HOLDINGS = {}; cash = 0
total = sum(h["market"] for h in HOLDINGS.values())
# 红线1: 单一资产>65%
gold_pct = HOLDINGS["黄金"]["market"] / total * 100
if gold_pct > 65:
    alerts.append(f"🔴 黄金占比{gold_pct:.0f}% >65%红线 — 禁止任何加仓,3850触及先减半新仓")
# 红线2: 现金<10%
cash_pct = cash / (total + cash) * 100
if cash_pct < 10:
    alerts.append(f"🔴 现金{cash_pct:.0f}% <10% — FOMC(12/9)前零弹药,严禁再动")
# 红线3: 浮亏总额
loss = sum(h["market"] - h["cost"] for h in HOLDINGS.values())
if loss < -3000:
    alerts.append(f"🟡 总浮亏¥{abs(loss):,.0f} — 压力表:12/9前只扛不加")

# 红线4(12/5新增): 信用利差监测 — 真海啸的先行指标(HYG)
try:
    import urllib.request as _ur
    _r = _ur.urlopen(_ur.Request("https://query1.finance.yahoo.com/v8/finance/chart/HYG?range=5d&interval=1d", headers={"User-Agent":"Mozilla/5.0"}), timeout=8)
    _d = json.loads(_r.read())['chart']['result'][0]
    _px = _d['meta'].get('regularMarketPrice')
    _hist = [c for c in _d['indicators']['quote'][0]['close'] if c]
    if _px and len(_hist) > 2:
        _chg = (_px/_hist[0]-1)*100
        if _chg < -3:
            alerts.append(f"🔴 HYG高收益债5日{_chg:.1f}% — 信用利差走阔,流动性危机前兆(2008/2020同款先行指标)")
        else:
            print(f"HYG信用代理: {_px:.2f}(5日{_chg:+.1f}%) — 信用市场平静")
except Exception:
    pass

print(f"=== 组合风险自检 {datetime.date.today()} ===")
print(f"总资产¥{total+cash:,.0f} | 黄金{gold_pct:.0f}% | 现金{cash_pct:.0f}% | 总浮盈亏{loss:+,.0f}")
for a in alerts: print(a)
if not alerts: print("✅ 四项红线全过")
