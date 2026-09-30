#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 盘中触发位哨兵 v1.0 (10/7架构升级: 修复9/11双环34.13漏报类问题)
# 设计: 每10分钟cron跑一次,纯规则+持续确认(两次扫描都破=真触发,影线不算)
# 静默模式: 无真触发→零输出(cron no-agent空stdout=不推送) — 看门狗模式
# Jev接口预留: classify_trigger() 当前为规则实现, TypeSafe Jev账号到位后可替换为
#              Choice/Score原语(带概率的触发判定), 调用方不变
import json, re, os, sys, urllib.request, datetime

POOL = '/home/admin/.hermes/skills/research/a-share-etf-strategy/tech_watchlist.json'
STATE = '/home/admin/.hermes/scripts/intraday_state.json'
HELD = [  # 持仓哨兵(止损/止盈带) — 改持仓时同步改这里
    {"code": "sz002472", "name": "双环传动", "band": (34.0, 34.3), "type": "止损",
     "msg": "⚠️双环34止损带触发: 规则=无条件出100股(-7%≈¥255),不留恋不摊平"},
    {"code": "sz002472", "name": "双环传动", "band": (40.0, 41.0), "type": "减半带",
     "msg": "🎯双环40-41减半带触发: 规则=卖50股落袋,余50股放量41站稳拿趋势"},
]

def parse_num(s):
    if s is None: return []
    return [float(x) for x in re.findall(r'\d+\.?\d*', str(s)) if 0 < float(x) < 10000]

def load_triggers():
    """从观察池解析触发带: (symbol, name, band_min, band_max)"""
    out = []
    try: d = json.load(open(POOL))
    except Exception: return out
    def walk(obj, gname):
        if isinstance(obj, dict):
            code = obj.get('code')
            if code and (obj.get('trigger') or obj.get('triggers')):
                raw = str(obj.get('trigger') or obj.get('triggers'))
                nums = parse_num(raw)
                if nums:
                    lo, hi = min(nums), max(nums)
                    if hi/lo < 1.6:  # 合理带宽
                        sym = ('sh' if str(code).startswith('6') else
                               'bj' if str(code).startswith(('4','8','9')) else 'sz') + str(code)
                        out.append((sym, obj.get('name', code), lo, hi, raw[:30]))
            for v in obj.values(): walk(v, gname)
        elif isinstance(obj, list):
            for v in obj: walk(v, gname)
    walk(d, '')
    # 去重
    seen, uniq = set(), []
    for t in out:
        if t[0] not in seen: seen.add(t[0]); uniq.append(t)
    return uniq

def fetch_quotes(symbols):
    """新浪实时行情(批量) → {symbol: (price, date)}"""
    url = "https://hq.sinajs.cn/list=" + ",".join(symbols)
    req = urllib.request.Request(url, headers={"Referer": "https://finance.sina.com.cn"})
    raw = urllib.request.urlopen(req, timeout=12).read().decode('gbk', 'ignore')
    q = {}
    for line in raw.strip().split('\n'):
        m = re.match(r'var hq_str_(\w+)="(.*)"', line)
        if not m: continue
        f = m.group(2).split(',')
        if len(f) > 8 and f[3] not in ('', '0.000'):
            try: q[m.group(1)] = (float(f[3]), f[30] if len(f) > 30 else '')
            except ValueError: pass
    return q

def classify_trigger(sym, name, lo, hi, price, state):
    """v1=规则版持续确认; Jev到位后替换为概率判定,签名不变"""
    today = datetime.date.today().isoformat()
    st = state.setdefault(sym, {})
    if st.get('date') != today: st.clear(); st['date'] = today
    touched = price <= hi * 1.001
    if touched:
        st['touch'] = st.get('touch', 0) + 1
        st['last'] = price
    else:
        st['touch'] = 0
    # 两次连续扫描(≥10分钟)都在带内 = 持续确认,非影线
    confirmed = touched and st['touch'] >= 2 and price >= lo * 0.97
    alerted = st.get('alerted', '')
    fire = confirmed and alerted != today
    if fire: st['alerted'] = today
    return fire, st.get('touch', 0)

def main():
    today = datetime.date.today()
    if today.weekday() >= 5: sys.exit(0)  # 周末静默
    triggers = load_triggers() + [dict(zip(
        ('sym0','name0','lo0','hi0','raw0'), ()))][0:0]  # noop
    held_syms = [h for h in HELD]
    syms = [t[0] for t in triggers] + [ ('sh' if h['code'].startswith('6') else 'sz') + h['code'][2:] for h in held_syms]
    syms = list(dict.fromkeys(syms))
    if not syms: sys.exit(0)
    try: quotes = fetch_quotes(syms)
    except Exception: sys.exit(0)  # 行情失败静默(下轮再查)
    state = {}
    if os.path.exists(STATE):
        try: state = json.load(open(STATE))
        except Exception: state = {}
    alerts = []
    qdate = next(iter(quotes.values()), ('', ''))[1]
    if qdate and not qdate.startswith(today.isoformat()): sys.exit(0)  # 非交易日/停牌数据
    for sym, name, lo, hi, raw in triggers:
        if sym not in quotes: continue
        price, _ = quotes[sym]
        fire, touches = classify_trigger(sym, name, lo, hi, price, state)
        if fire:
            alerts.append(f"🎯[{name} {sym[-6:]}] 触发带{lo}-{hi}已持续确认(现价{price},连续{touches}次扫描)\n  触发说明: {raw}\n  → 按纪律执行对应动作,别手动追价")
    for h in HELD:
        sym = ('sh' if h['code'].startswith('6') else 'sz') + h['code'][2:]
        if sym not in quotes: continue
        price, _ = quotes[sym]
        lo, hi = h['band']
        if h['type'] == '止损': fire = price <= hi
        else: fire = lo <= price <= hi
        st = state.setdefault(sym + '_' + h['type'], {'date': today.isoformat()})
        if st.get('date') != today: st.clear(); st['date'] = today
        if fire and st.get('alerted') != today:
            st['alerted'] = today
            alerts.append(f"{h['msg']} (现价{price})")
    json.dump(state, open(STATE, 'w'), ensure_ascii=False)
    if alerts:
        print(f"⏰ 盘中触发哨兵 {datetime.datetime.now().strftime('%H:%M')}\n" + "\n\n".join(alerts))

if __name__ == '__main__':
    main()
