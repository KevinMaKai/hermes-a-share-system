#!/usr/bin/env python3
"""
A股数据源 v2.0 — 腾讯日K + 新浪补缺
=====================================
彻底替换 Yahoo Finance（延时、漏K线）。
腾讯 qt.gtimg.cn → A股ETF/指数日K（120条）+ 实时行情
新浪 money.finance.sina.com.cn → 日K补缺
Yahoo → 仅用于美股/日股等海外指数

修复记录：
  2026-07-18: Yahoo漏7/17周五K线→更换为腾讯API
"""

import urllib.request, json, re, math

# ============================================================
# 符号映射
# ============================================================
TENCENT_MAP = {
    "159992.SZ": "sz159992",  # 创新药
    "159770.SZ": "sz159770",  # 机器人
    "159516.SZ": "sz159516",  # 半导体设备
    "159546.SZ": "sz159546",  # 科创芯片
    "159995.SZ": "sz159995",  # 半导体芯片
    "159819.SS": "sz159819",  # 人工智能
    "513180.SS": "sh513180",  # 恒生科技ETF
    "515050.SS": "sh515050",  # 5G通信
    "516510.SS": "sh516510",  # 云计算
    "515400.SS": "sh515400",  # 大数据
    "562800.SS": "sh562800",  # 稀有金属
    # 宽基指数
    "000001.SS": "sh000001",  # 上证
    "399006.SZ": "sz399006",  # 创业板
    "000688.SS": "sh000688",  # 科创50
    "000300.SS": "sh000300",  # 沪深300
    "000905.SS": "sh000905",  # 中证500
    "000016.SS": "sh000016",  # 上证50(A50代理)
    # 行业指数
    "399967.SZ": "sz399967",  # 军工
    "399395.SZ": "sz399395",  # 白酒/消费
    "931009.SS": "sh931009",  # 红利低波
}



# ============================================================
# 数据质量评分系统 (2026-07-19新增)
# ============================================================
DATA_QUALITY = {
    "腾讯日K":    {"stars": 5, "desc": "腾讯 qt.gtimg.cn — 实时+120天完整OHLCV, 交易时段可用", "refresh": "实时", "lag": "0"},
    "腾讯实时":    {"stars": 5, "desc": "腾讯 qt.gtimg.cn 实时行情", "refresh": "实时", "lag": "0"},
    "东方财富":    {"stars": 4, "desc": "东财 push2 API — 交易时段可用, 非交易时段维护", "refresh": "日频", "lag": "T+0"},
    "新浪日K":    {"stars": 3, "desc": "新浪 finance.sina.com.cn — 日K补缺, 偶有延迟", "refresh": "日频", "lag": "T+0"},
    "Yahoo":      {"stars": 2, "desc": "Yahoo Finance — A股延时1-2天, 海外可用的最后备选", "refresh": "日频", "lag": "T+1~2"},
    "代理模型":    {"stars": 3, "desc": "基于CNY/DXY/VIX推断的代理信号", "refresh": "实时", "lag": "推断"},
    "华尔街见闻":  {"stars": 4, "desc": "wallstreetcn API — 快讯级别实时推送", "refresh": "实时", "lag": "秒级"},
}

def get_quality_label(source_name):
    """获取数据源的质量标签"""
    q = DATA_QUALITY.get(source_name, {"stars": 2, "desc": "未知数据源"})
    stars_display = "★" * q["stars"] + "☆" * (5 - q["stars"])
    return f"{stars_display} {q['desc']} (延迟:{q['lag']})"

def quality_warn(source_name):
    """是否需要数据质量警告"""
    q = DATA_QUALITY.get(source_name, {})
    return q.get("stars", 2) < 3


def fetch_tencent(tx_sym):
    """
    腾讯日K接口 — 完整120日OHLCV
    
    返回: {price, 52H, 52L, closes, opens, highs, lows, volumes}
    """
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tx_sym},day,,,120,qfq"
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://gu.qq.com/"
        })
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.loads(r.read())
        
        klines = d.get('data',{}).get(tx_sym,{}).get('day',[]) or \
                 d.get('data',{}).get(tx_sym,{}).get('qfqday',[])
        
        if not klines or len(klines) < 5:
            return None
        
        # [date, open, close, high, low, volume]
        closes = [float(k[2]) for k in klines]
        opens = [float(k[1]) for k in klines]
        highs = [float(k[3]) for k in klines]
        lows = [float(k[4]) for k in klines]
        volumes = [float(k[5]) for k in klines]
        
        # 52周高低 = 最近52个交易日的极值
        lookback = min(52, len(closes))
        h52 = max(highs[-lookback:])
        l52 = min(lows[-lookback:])
        price = closes[-1]
        
        # 用实时接口补现价（腾讯静态页）
        try:
            url_rt = f"https://qt.gtimg.cn/q={tx_sym}"
            req_rt = urllib.request.Request(url_rt, headers={"User-Agent":"Mozilla/5.0"})
            with urllib.request.urlopen(req_rt, timeout=4) as r_rt:
                raw = r_rt.read().decode('gbk','ignore')
            parts = raw.split('~')
            if len(parts) > 32:
                rt_price = float(parts[3]) if parts[3] else price
                if rt_price > 0:
                    price = rt_price
        except:
            pass
        
        return {
            "price": price,
            "52H": h52,
            "52L": l52,
            "closes": closes,
            "opens": opens,
            "highs": highs,
            "lows": lows,
            "volumes": volumes,
            "source": "腾讯日K","quality":get_quality_label("腾讯日K"),
        }
    except Exception as e:
        return None


def fetch_sina(sym):
    """新浪日K — 备用数据源"""
    sina_map = {
        "159992.SZ": "sz159992", "159770.SZ": "sz159770",
        "159516.SZ": "sz159516", "159546.SZ": "sz159546",
        "159995.SZ": "sz159995", "159819.SS": "sz159819",
        "513180.SS": "sh513180", "515050.SS": "sh515050",
        "516510.SS": "sh516510", "562800.SS": "sh562800",
        "000001.SS": "sh000001", "399006.SZ": "sz399006",
        "000688.SS": "sh000688", "000300.SS": "sh000300",
        "399967.SZ": "sz399967",
    }
    sia_sym = sina_map.get(sym, sym.replace('.SZ','').replace('.SS',''))
    prefix = "sz" if ".SZ" in sym else "sh"
    sia_sym = f"{prefix}{sia_sym}"
    
    try:
        url = f"https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol={sia_sym}&scale=240&ma=no&datalen=120"
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read())
        
        if not data or len(data) < 5:
            return None
        
        closes = [float(k['close']) for k in data]
        opens = [float(k['open']) for k in data]
        highs = [float(k['high']) for k in data]
        lows = [float(k['low']) for k in data]
        volumes = [float(k.get('volume',0)) for k in data]
        
        lookback = min(52, len(closes))
        return {
            "price": closes[-1],
            "52H": max(highs[-lookback:]),
            "52L": min(lows[-lookback:]),
            "closes": closes, "opens": opens,
            "highs": highs, "lows": lows, "volumes": volumes,
            "source": "新浪日K","quality":get_quality_label("新浪日K"),
        }
    except:
        return None


def yfetch(sym, rng="6mo"):
    """
    统一数据获取 — 替换原 Yahoo Finance 版本
    
    优先级：腾讯 > 新浪 > Yahoo(仅海外)
    接口兼容：入参不变（sym + rng），出参不变（Yahoo格式dict）
    """
    # 符号合法性检查：URL中不能有中文等非ASCII字符
    try:
        sym.encode('ascii')
    except UnicodeEncodeError:
        return {"error": f"无效代码: {sym} (非ASCII, 请用数字代码如515100.SS)", "data_fallback": True}

    # A股ETF/指数 → 腾讯优先
    if sym in TENCENT_MAP or sym.endswith('.SZ') or sym.endswith('.SS'):
        tx_sym = TENCENT_MAP.get(sym, sym.replace('.SZ','sz').replace('.SS','sh'))
        result = fetch_tencent(tx_sym)
        if result and result.get("closes") and len(result["closes"]) >= 5:
            result["fallback"] = False
            return result
        
        # 腾讯失败 → 新浪
        result = fetch_sina(sym)
        if result and result.get("closes") and len(result["closes"]) >= 5:
            result["fallback"] = False
            return result
    
    # 海外指数 → 仍然用Yahoo
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval=1d"
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.loads(r.read())
        res = d['chart']['result'][0]; meta = res['meta']
        q = res['indicators']['quote'][0]
        c = [x for x in q['close'] if x is not None]
        v = [x for x in q.get('volume',[]) if x is not None]
        o = [x for x in q.get('open',[]) if x is not None]
        h = [x for x in q.get('high',[]) if x is not None]
        l = [x for x in q.get('low',[]) if x is not None]
        return {"price":meta.get('regularMarketPrice'),"52H":meta.get('fiftyTwoWeekHigh'),
                "52L":meta.get('fiftyTwoWeekLow'),"closes":c,"volumes":v,
                "opens":o,"highs":h,"lows":l,
                "source":"Yahoo","quality":get_quality_label("Yahoo")}
    except Exception as e:
        return {"error": str(e)[:100]}
