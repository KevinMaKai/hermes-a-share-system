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
    {"code": "sz002916", "name": "深南电路", "band": (210, 225), "type": "buy", "note": "ABF载板大陆#1,带下修版(原230-245被击穿,12/11重画;等缩量企稳)"},
    {"code": "sz002472", "name": "双环传动", "band": (35, 37), "type": "买入带",
     "msg": "🎯双环进带35-37: 机器人减速器二线+马斯克1400万只谐波叙事,买100股,止损32.5(60日低下方),目标44 — 缩量确认再动"},
    {"code": "sz002050", "name": "三花智控", "band": (29.5, 29.8), "type": "止损",
     "msg": "🔴三花止损: 带下沿失守,无条件出100股"},
    {"code": "sz002050", "name": "三花智控", "band": (36, 37), "type": "目标",
     "msg": "🎯三花目标: 36-37减半 — 机器人双链兑现"},
    {"code": "sh688825", "name": "长鑫科技", "band": (33.5, 34), "type": "止损",
     "msg": "🔴长鑫止损: 34失守(计划带中枢)=存储逻辑短期证伪,200股无条件出"},
    {"code": "sh688825", "name": "长鑫科技", "band": (48, 52), "type": "目标",
     "msg": "🎯长鑫目标: 48减半/52清 — 2027涨价兑现(WSTS 345%)"},
    {"code": "sz002428", "name": "云南锗业", "band": (64, 64.5), "type": "止损",
     "msg": "🔴锗业止损: 跌破60日低=InP逻辑证伪,无条件出100股(成本75.7)"},
    {"code": "sz002428", "name": "云南锗业", "band": (86, 95), "type": "目标",
     "msg": "🎯锗业目标: 86减半/95清 — InP衬底涨价兑现"},
    {"code": "sh600141", "name": "兴发集团", "band": (16.5, 16.8), "type": "止损",
     "msg": "🔴兴发止损: 跌破2024磨底区=磷周期+InP双证伪,无条件出100股"},
    {"code": "sh600141", "name": "兴发集团", "band": (24, 24.5), "type": "目标",
     "msg": "🎯兴发目标: 24减半(颈线下沿+MA5月线),29清仓"},
    # 11/30已清仓@0.556(用户两连板日自主决策) — 三线撤岗,重买时恢复
    # {"code": "sz159516", "band": (0.45, 0.465)...},

    # 159516已清仓(11/30) — 若二次探底0.45-0.48缩量企稳=回买观察带,哨兵改为观察模式
    {"code": "sz159516", "name": "半导设备ETF", "band": (0.44, 0.48), "type": "回买观察",
     "msg": "👀159516回踩0.44-0.48(前清仓价0.556回落12-21%): 只观察不自动买,缩量企稳后人工确认回买"},
    # ==== 12/2 买入观察带(¥10万编制,进带只报不买,FOMC后人工执行) ====
    {"code": "sz002371", "name": "北方华创", "band": (560, 580), "type": "买入带",
     "msg": "🎯北华创进入560-580买入带(¥10万核心仓¥28,000=100股): 国家资本20%压舱+险资新进,12/8-9 FOMC后执行"},
    {"code": "sh688012", "name": "中微公司", "band": (230, 250), "type": "买入带",
     "msg": "🎯中微进入230-250买入带(¥10万核心仓¥17,000): 刻蚀龙头,12/18解禁仅0.08%=噪音,12/8-9后执行"},
    {"code": "sh688008", "name": "澜起科技", "band": (125, 135), "type": "买入带",
     "msg": "🎯澜起进入125-135买入带(¥10万弹性仓¥14,000): DDR5接口寡头,分位15%全池最深,12/8-9后执行"},
    {"code": "sh688825", "name": "长鑫科技", "band": (32, 35), "type": "买入带",
     "msg": "🎯长鑫进入32-35买入带(¥10万弹性仓¥16,000=400股): DRAM国产IDM+昇腾验证,12/8-9后执行"},
    {"code": "sh601012", "name": "隆基绿能", "band": (9.95, 10.10), "type": "止损",
     "msg": "🔴隆基跌破10.06止损线: 清仓200股(困境反转逻辑证伪,60日低10.69失守),不摊薄"},
    {"code": "sh601012", "name": "隆基绿能", "band": (12.40, 12.60), "type": "第一目标",
     "msg": "🎯隆基到12.5第一阻力: 200股减半落袋100股,余仓奔13.5"},
    {"code": "sz002078", "name": "太阳纸业", "band": (12.8, 13.2), "type": "买入带",
     "msg": "🎯太阳纸业进入12.8-13.2买入带(100股~¥1,300,卫星仓≤¥1,500): 涨价地图洼地,缩量才买"},
    {"code": "sz300442", "name": "润泽科技", "band": (54, 55), "type": "买入带",
     "msg": "🎯润泽进入54-55买入带(IDC/散热,GTC受益,¥10万编制候选¥5,000): 缩量企稳执行"},
    {"code": "sz002050", "name": "三花智控", "band": (31, 32.5), "type": "买入带",
     "msg": "🎯三花进入31-32.5买入带(机器人双链,¥10万卫星仓可选¥5,000): 小米U1+Optimus逻辑"},
    {"code": "sh600584", "name": "长电科技", "band": (55, 57), "type": "买入带",
     "msg": "🎯长电进入55-57买入带(摩根大通先进封装+GTC双点名,¥10万编制候选): 缩量执行"},
    {"code": "sz159870", "name": "化工ETF", "band": (0.62, 0.63), "type": "买入带",
     "msg": "🎯化工ETF进入0.62-0.63防守带(LCI 10全市场最低+分位3%,¥10万编制现金垫切¥5,000): 减震器仓位,缩量执行"},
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


GOLD_SENTINELS = [  # 11/20用户选A案死扛: 3750线已死不再报;唯一活线=30Y>5.80无条件清仓
    {"name": "30Y清仓线", "type": "yield_above", "level": 5.80,
     "msg": "🔴黄金唯一活线触发: 30Y美债>5.80 → 无条件清仓全部黄金(A案唯一例外),这是11/20你亲定的线"},
    {"name": "XAU解警线", "type": "close_above", "level": 3850,
     "msg": "✅XAU收回3850上方: 可重谈仓位(A案条款),不是买入信号"},
    {"name": "XAU二探警戒", "type": "close_below", "level": 3650,
     "msg": "⚠️XAU跌破3650: 世金会偏空情景启动,盯3300-3450区;30Y 5.80线之前不清仓,仅提高警戒"},
]

def check_gold():
    """哨兵每整点拉XAU实时+判定(日收判定以15:59/23:59最近一次为准,盘中只预警)"""
    alerts = []
    try:
        req = urllib.request.Request("https://hq.sinajs.cn/list=hf_XAU", headers={"Referer": "https://finance.sina.com.cn"})
        raw = urllib.request.urlopen(req, timeout=10).read().decode('gbk', 'ignore')
        m = re.search(r'hf_XAU="([\d.]+)', raw)
        if m:
            px = float(m.group(1))
            st = json.load(open(STATE)) if os.path.exists(STATE) else {}
            gs = st.setdefault('XAU_gold', {})
            today = datetime.date.today().isoformat()
            if gs.get('date') != today: gs.clear(); gs['date'] = today
            # A案(11/20): 3750减仓线已死不再报;唯一活线30Y>5.80(盘后报告盯)
            if px > 3850 and gs.get('alert_3850') != today:
                gs['alert_3850'] = today; json.dump(st, open(STATE, 'w'))
                alerts.append(GOLD_SENTINELS[1]['msg'] + f" (现价{px})")
    except Exception:
        pass
    # 30Y清仓线检查(12/4升级: 管¥38k仓位, yahoo源已验证)
    try:
        req = urllib.request.Request("https://query1.finance.yahoo.com/v8/finance/chart/%5ETYX?range=1d&interval=1d", headers={"User-Agent": "Mozilla/5.0"})
        import time as _t
        rr = None
        for _ in range(3):  # 12/8: Yahoo限流三次重试
            try:
                rr = json.loads(urllib.request.urlopen(req, timeout=10).read()); break
            except Exception:
                _t.sleep(4)
        if not rr: raise RuntimeError('yahoo限流')
        y30 = rr['chart']['result'][0]['meta'].get('regularMarketPrice')
        if y30 and y30 > 5.80:
            st = json.load(open(STATE)) if os.path.exists(STATE) else {}
            g30 = st.setdefault('gold_30y', {})
            if g30.get('alert') != today:
                g30['alert'] = today; json.dump(st, open(STATE, 'w'))
                alerts.append(GOLD_SENTINELS[0]['msg'] + f" (30Y现{y30})")
    except Exception:
        pass
    return alerts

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
    alerts += check_gold()
    if alerts:
        print(f"⏰ 盘中触发哨兵 {datetime.datetime.now().strftime('%H:%M')}\n" + "\n\n".join(alerts))

if __name__ == '__main__':
    main()
