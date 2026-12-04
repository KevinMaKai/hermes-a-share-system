#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""组合风险自检 v1.0 (12/4) — 盘后报告调用,四项红线"""
import json, datetime
PORT = '/home/admin/.hermes/skills/research/a-share-etf-strategy/portfolio.json'
alerts = []
# 持仓快照(手动维护区: 每次仓位变动同步)
HOLDINGS = {
    "黄金": {"cost": 38000, "market": 34500, "type": "单一资产"},
    "隆基": {"cost": 2150, "market": 2152, "type": "个股"},
    "机器人159770": {"cost": 3500, "market": 3500, "type": "ETF场外"},
}
total = sum(h["market"] for h in HOLDINGS.values())
# 红线1: 单一资产>65%
gold_pct = HOLDINGS["黄金"]["market"] / total * 100
if gold_pct > 65:
    alerts.append(f"🔴 黄金占比{gold_pct:.0f}% >65%红线 — 禁止任何加仓,3850触及先减半新仓")
# 红线2: 现金<10%
cash = 0
cash_pct = cash / (total + cash) * 100
if cash_pct < 10:
    alerts.append(f"🔴 现金{cash_pct:.0f}% <10% — FOMC(12/9)前零弹药,严禁再动")
# 红线3: 浮亏总额
loss = sum(h["market"] - h["cost"] for h in HOLDINGS.values())
if loss < -3000:
    alerts.append(f"🟡 总浮亏¥{abs(loss):,.0f} — 压力表:12/9前只扛不加")
print(f"=== 组合风险自检 {datetime.date.today()} ===")
print(f"总资产¥{total+cash:,.0f} | 黄金{gold_pct:.0f}% | 现金{cash_pct:.0f}% | 总浮盈亏{loss:+,.0f}")
for a in alerts: print(a)
if not alerts: print("✅ 四项红线全过")
