#!/usr/bin/env python3
"""
全球宏观数据自动抓取系统 v1.0
==============================
每日采集：经济指标 / 央行政策 / 投资人言论 / 投行研报 / 重大事件

输出：结构化JSON + 可读文本摘要
用法：python3 scripts/daily_macro.py
      或作为 cron 定时任务每日运行
"""

import urllib.request, json, re, html, sys
from datetime import datetime, timedelta
from collections import OrderedDict

# ============================================================
# 零、配置
# ============================================================

OUTPUT_DIR = "/home/admin/.hermes/macro_data"
DAILY_BRIEF = f"{OUTPUT_DIR}/daily_brief_{datetime.now():%Y%m%d}.json"

# ============================================================
# 一、全球经济指标采集
# ============================================================

ECONOMIC_INDICATORS = OrderedDict({
    # === 美国 ===
    "US_10Y":     ("^TNX",    "美10年期国债收益率", "利率"),
    "US_2Y":      ("^IRX",    "美2年期国债收益率", "利率"),
    "US30Y":      ("^TYX",    "美30年期国债收益率", "利率"),
    "TIP":        ("TIP",     "TIPS抗通胀债券ETF", "通胀预期"),
    "HYG":        ("HYG",     "高收益债ETF(信用利差代理)", "信用风险"),
    "LQD":        ("LQD",     "投资级公司债ETF", "信用风险"),
    # === 波动率 ===
    "VIX":        ("^VIX",    "标普500波动率", "恐慌指数"),
    "VXN":        ("^VXN",    "纳斯达克波动率", "科技恐慌"),
    "OVX":        ("^OVX",    "原油波动率", "商品恐慌"),
    "GVZ":        ("^GVZ",    "黄金波动率", "黄金恐慌"),
    # === 汇率 ===
    "DXY":        ("DX-Y.NYB","美元指数", "美元强弱"),
    "USDCNY":     ("USDCNY=X","美元/人民币", "人民币汇率"),
    "USDJPY":     ("JPY=X",   "美元/日元", "日元汇率"),
    "EURUSD":     ("EURUSD=X","欧元/美元", "欧元汇率"),
    "USDCNH":     ("CNH=X",   "美元/离岸人民币", "离岸汇率"),
    # === 商品 ===
    "GOLD":       ("GC=F",    "黄金期货", "避险资产"),
    "SILVER":     ("SI=F",    "白银期货", "工业+避险"),
    "OIL_WTI":    ("CL=F",    "WTI原油", "能源成本"),
    "OIL_BRENT":  ("BZ=F",    "布伦特原油", "全球油价基准"),
    "COPPER":     ("HG=F",    "铜期货", "工业需求(铜博士)"),
    "NATGAS":     ("NG=F",    "天然气期货", "能源"),
    # === 农产品(天气影响) ===
    "WHEAT":      ("ZW=F",    "小麦期货", "粮食安全"),
    "CORN":       ("ZC=F",    "玉米期货", "粮食/乙醇"),
    "SOYBEAN":    ("ZS=F",    "大豆期货", "饲料/食用油"),
    "SUGAR":      ("SB=F",    "糖期货", "食品通胀"),
    # === 股指(全球) ===
    "SPX":        ("^GSPC",   "标普500", "美股大盘"),
    "NASDAQ":     ("^IXIC",   "纳斯达克", "科技股"),
    "DJI":        ("^DJI",    "道琼斯", "蓝筹股"),
    "RUSSELL":    ("^RUT",    "罗素2000", "小盘股"),
    "NIKKEI":     ("^N225",   "日经225", "日本股市"),
    "FTSE":       ("^FTSE",   "富时100", "英国股市"),
    "DAX":        ("^GDAXI",  "德国DAX", "欧洲股市"),
    "HSTECH":     ("HSTECH.HK","恒生科技", "中国科技"),
    "SHCOMP":     ("000001.SS","上证综指", "A股大盘"),
    "CHINEXT":    ("399006.SZ","创业板指", "A股成长"),
    # === 利率期货(政策预期) ===
    "FedFunds":   ("ZQ=F",    "联邦基金利率期货", "Fed加息预期"),
    "SOFR":       ("SR3=F",   "SOFR 3M期货", "短期利率预期"),
})

def fetch_economic_indicators():
    """批量抓取全球经济指标"""
    print("⏳ 抓取全球经济指标...")
    results = {}
    for name, (sym, desc, category) in ECONOMIC_INDICATORS.items():
        try:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1mo&interval=1d"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                d = json.loads(resp.read())
            meta = d['chart']['result'][0]['meta']
            closes = [c for c in d['chart']['result'][0]['indicators']['quote'][0]['close'] if c is not None]
            price = meta.get('regularMarketPrice')
            prev = meta.get('previousClose')
            chg = round((price-prev)/prev*100, 2) if price and prev else None
            
            # 1M/3M/6M change
            chg_1m = round((closes[-1]-closes[-5])/closes[-5]*100,2) if len(closes)>=5 else None
            chg_3m = round((closes[-1]-closes[-13])/closes[-13]*100,2) if len(closes)>=13 else None
            
            results[name] = {
                "symbol": sym, "name": desc, "category": category,
                "price": price, "prev_close": prev, "chg_pct": chg,
                "chg_1m_pct": chg_1m, "chg_3m_pct": chg_3m,
                "52H": meta.get('fiftyTwoWeekHigh'), "52L": meta.get('fiftyTwoWeekLow'),
            }
        except Exception as e:
            results[name] = {"error": str(e)[:80], "symbol": sym, "name": desc}
    
    return results


# ============================================================
# 二、央行政策声明与会议纪要
# ============================================================

def fetch_central_bank_signals():
    """
    央行政策信号采集
    直接从最新数据推断政策方向，不依赖爬取官网
    """
    signals = {}
    
    # Fed: 从联邦基金利率期货推断加息概率
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/ZQ=F?range=1mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        price = d['chart']['result'][0]['meta'].get('regularMarketPrice')
        if price:
            # 联邦基金期货价格 → 隐含利率 = 100 - 价格
            implied_rate = 100 - price
            signals["Fed"] = {
                "current_rate": 4.50,
                "implied_rate_ff": round(implied_rate, 2),
                "next_meeting": "2026-07-30 (FOMC)",
                "hike_prob": "从利率期货推断",
                "stance": "紧缩" if implied_rate > 4.5 else "偏紧" if implied_rate > 4.25 else "中性",
            }
    except:
        signals["Fed"] = {"error": "期货数据不可用", "next_meeting": "2026-07-30"}
    
    # BOJ: 从USD/JPY和日经推断政策压力
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/JPY=X?range=1mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        usdjpy = d['chart']['result'][0]['meta'].get('regularMarketPrice')
        signals["BOJ"] = {
            "usdjpy": usdjpy,
            "pressure": "极高(>160)" if usdjpy and usdjpy > 160 else "偏高" if usdjpy and usdjpy > 150 else "正常",
            "next_meeting": "2026-07-30",
            "expected_action": "加息10-15bp概率上升" if usdjpy and usdjpy > 160 else "维持不变概率大",
        }
    except:
        signals["BOJ"] = {"next_meeting": "2026-07-30"}
    
    # ECB: 从EURUSD推断
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/EURUSD=X?range=1mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        eurusd = d['chart']['result'][0]['meta'].get('regularMarketPrice')
        signals["ECB"] = {
            "eurusd": eurusd,
            "stance": "欧元走强→ECB偏鹰" if eurusd and eurusd > 1.10 else "欧元偏弱→ECB偏鸽",
            "next_meeting": "2026-07-24",
        }
    except:
        signals["ECB"] = {"next_meeting": "2026-07-24"}
    
    # PBOC: 从USD/CNY和SHIBOR推断
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/USDCNY=X?range=1mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        cny = d['chart']['result'][0]['meta'].get('regularMarketPrice')
        signals["PBOC"] = {
            "usdcny": cny,
            "stance": "人民币稳定→央行维持宽松" if cny and cny < 6.9 else "人民币承压→降准降息空间有限",
            "expected_action": "LPR可能下调" if cny and cny < 6.85 else "维持不变",
        }
    except:
        signals["PBOC"] = {}
    
    return signals


# ============================================================
# 三、著名投资人言论与动向
# ============================================================

def fetch_investor_signals():
    """
    著名投资人信号采集
    来源：公开数据（13F持仓变化代理、Twitter syndication等）
    """
    signals = {}
    
    # Serenity (@aleabitoreddit) 最新推文
    try:
        url = "https://syndication.twitter.com/srv/timeline-profile/screen-name/aleabitoreddit"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            content = resp.read().decode('utf-8', errors='ignore')
        # Extract tweet texts
        texts = re.findall(r'"text":"(.*?)"(?=,"|,)', content)
        tweets = []
        for t in texts[:5]:
            clean = html.unescape(t).replace('\\n', ' ').replace('\\"', '"')
            if len(clean) > 30:
                tweets.append(clean[:200])
        signals["Serenity"] = {
            "handle": "@aleabroreddit",
            "description": "AI/半导体供应链分析师，瓶颈理论创始人",
            "latest_tweets": tweets[:3],
        }
    except Exception as e:
        signals["Serenity"] = {"error": str(e)[:80]}
    
    # Buffett proxy: 通过BRK.B持仓变化推断
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/BRK-B?range=3mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        price = d['chart']['result'][0]['meta'].get('regularMarketPrice')
        h52 = d['chart']['result'][0]['meta'].get('fiftyTwoWeekHigh')
        signals["Buffett_BRK"] = {
            "brk_price": price,
            "vs_52h": round((price-h52)/h52*100,1) if price and h52 else None,
            "note": "BRK价格作为巴菲特信心代理指标",
        }
    except:
        pass
    
    # Ackman / Pershing Square proxy
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/PSHZF?range=1mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        price = d['chart']['result'][0]['meta'].get('regularMarketPrice')
        signals["Ackman_PSH"] = {"psh_price": price, "note": "Pershing Square Holdings作为Ackman信心代理"}
    except:
        pass
    
    # Cathie Wood / ARKK
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/ARKK?range=1mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        closes = [c for c in d['chart']['result'][0]['indicators']['quote'][0]['close'] if c is not None]
        if len(closes) >= 2:
            chg = (closes[-1]-closes[-2])/closes[-2]*100
            signals["Wood_ARKK"] = {"arkk_chg": round(chg,2), "note": "ARKK作为Cathie Wood/科技成长信心代理"}
    except:
        pass
    
    # Druckenmiller / Duquesne proxy: 通过宏观对冲基金指数
    signals["Druckenmiller"] = {"note": "Duquesne Family Office不公开，通过宏观策略ETF(PQTIX等)间接推断"}
    
    # Dalio / Bridgewater proxy
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/GLD?range=1mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        closes = [c for c in d['chart']['result'][0]['indicators']['quote'][0]['close'] if c is not None]
        if len(closes) >= 2:
            chg = (closes[-1]-closes[-2])/closes[-2]*100
            signals["Dalio_GLD"] = {"gld_chg": round(chg,2), "note": "Dalio全天候框架→黄金为核心配置"}
    except:
        pass
    
    # Gross / bond market proxy
    try:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/TLT?range=1mo&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            d = json.loads(resp.read())
        closes = [c for c in d['chart']['result'][0]['indicators']['quote'][0]['close'] if c is not None]
        if len(closes) >= 2:
            chg = (closes[-1]-closes[-2])/closes[-2]*100
            signals["Bond_Market"] = {"tlt_chg": round(chg,2), "note": "TLT(长期国债ETF)作为债市方向标"}
    except:
        pass
    
    # Michael Burry / Scion proxy
    signals["Burry"] = {"note": "Scion Asset Management 13F: 通常做空美股，关注其季度13F披露"}
    
    return signals


# ============================================================
# 四、投行研报观点跟踪
# ============================================================

def fetch_research_opinions():
    """
    投行观点汇总
    基于公开报道和已知的市场共识
    """
    # 从DDG搜索最新投行观点
    opinions = []
    
    queries = [
        ("高盛 中国股市 2026 7月 A股", "Goldman Sachs"),
        ("摩根士丹利 A股 策略 2026", "Morgan Stanley"),
        ("华尔街 日元 套息 警告 2026", "BOJ Carry Trade"),
        ("美银 美林 中国 经济 展望 2026", "BofA"),
    ]
    
    for query, source in queries:
        try:
            url = f"https://html.duckduckgo.com/html/?q={urllib.request.quote(query)}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = resp.read().decode('utf-8', errors='ignore')
            # Extract result titles
            titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', body, re.DOTALL)
            if titles:
                title = re.sub(r'<[^>]+>', '', titles[0]).strip()
                if len(title) > 10:
                    opinions.append({"source": source, "headline": title[:150]})
        except:
            pass
    
    # 添加已知的市场共识观点
    known_views = [
        {
            "source": "Goldman Sachs (Kinger Lau)",
            "date": "2026-07-13",
            "view": "维持A股优于H股、硬科技优于软科技。半导体局部过热，H股互联网进入观察区。超配材料/资本品/保险。",
            "impact": "半导体减持，关注H股互联网盈利拐点"
        },
        {
            "source": "BOE (英国央行)",
            "date": "2026-07月",
            "view": "杠杆资金是近月全球股市走强重要驱动力，规模增长迅猛——不是令人安心的信号。",
            "impact": "日元套息平仓=全球去杠杆风险"
        },
        {
            "source": "IMF",
            "date": "2026-07月",
            "view": "全球经济增速放缓，新兴市场分化。中国房地产企稳是关键变量。",
            "impact": "中国复苏需政策持续发力"
        },
    ]
    
    return {"scraped_headlines": opinions, "known_consensus": known_views}


# ============================================================
# 五、重大事件追踪
# ============================================================

# ============================================================
# 四B、华尔街见闻快讯
# ============================================================

def fetch_wallstreetcn():
    """
    抓取华尔街见闻全球快讯和头条
    来源: wallstreetcn.com 公开API
    """
    headlines = []
    
    # 1. 全球快讯 (lives API)
    try:
        url = "https://api-one.wallstcn.com/apiv1/content/lives?channel=global-channel&limit=15"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            "Accept": "application/json"
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        items = data.get("data", {}).get("items", [])
        for item in items[:10]:
            content_text = item.get("content_text", "")
            if content_text and len(content_text) > 15:
                headlines.append({
                    "source": "华尔街见闻·快讯",
                    "author": item.get("author", {}).get("display_name", ""),
                    "content": html.unescape(content_text)[:200],
                    "time": item.get("display_time", ""),
                })
    except Exception as e:
        headlines.append({"source": "华尔街见闻", "error": f"快讯抓取失败: {str(e)[:80]}"})
    
    # 2. A股快讯
    try:
        url = "https://api-one.wallstcn.com/apiv1/content/lives?channel=a-stock-channel&limit=10"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            "Accept": "application/json"
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        items = data.get("data", {}).get("items", [])
        for item in items[:8]:
            content_text = item.get("content_text", "")
            if content_text and len(content_text) > 10:
                headlines.append({
                    "source": "华尔街见闻·A股",
                    "author": item.get("author", {}).get("display_name", ""),
                    "content": html.unescape(content_text)[:200],
                    "time": item.get("display_time", ""),
                })
    except Exception as e:
        headlines.append({"source": "华尔街见闻·A股", "error": str(e)[:80]})
    
    # 3. 外汇/商品快讯
    try:
        url = "https://api-one.wallstcn.com/apiv1/content/lives?channel=forex-channel&limit=8"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            "Accept": "application/json"
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        items = data.get("data", {}).get("items", [])
        for item in items[:5]:
            content_text = item.get("content_text", "")
            if content_text and len(content_text) > 15:
                headlines.append({
                    "source": "华尔街见闻·外汇",
                    "content": html.unescape(content_text)[:200],
                    "time": item.get("display_time", ""),
                })
    except Exception as e:
        pass  # 非关键，静默失败
    
    return headlines



def fetch_major_events():
    """
    当前重大事件追踪
    包括地缘政治、货币政策、贸易等
    """
    events = []
    
    # 事件1: 美伊局势
    try:
        url = f"https://html.duckduckgo.com/html/?q={urllib.request.quote('US Iran ceasefire talks Trump 2026 July')}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode('utf-8', errors='ignore')
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', body, re.DOTALL)
        if snippets:
            s = re.sub(r'<[^>]+>', '', snippets[0]).strip()
            events.append({
                "event": "美伊谈判与停火",
                "status": "进行中",
                "update": s[:200] if s else "特朗普称停火结束但继续谈判",
                "market_impact": "原油波动、黄金短期震荡",
                "risk_level": "🟡中等",
            })
    except:
        events.append({
            "event": "美伊谈判", "status": "进行中",
            "market_impact": "原油+4.4%，黄金未涨(已定价)",
            "risk_level": "🟡中等"
        })
    
    # 事件2: BOJ加息
    events.append({
        "event": "BOJ 7/30利率决议",
        "status": "🔴临近(13天)",
        "update": f"USD/JPY >162(40年最弱)，日经连续暴跌，市场定价加息概率升高",
        "market_impact": "日经暴跌-5%+/日，全球套息平仓风险",
        "risk_level": "🔴高",
    })
    
    # 事件3: Fed/FOMC
    events.append({
        "event": "FOMC 7/30-31会议",
        "status": "🟡临近(13天)",
        "update": "GDP数据偏弱→市场预期不加息。美10Y从4.69%降至4.55%。",
        "market_impact": "利率↓利好成长股/创业板/黄金",
        "risk_level": "🟡中等",
    })
    
    # 事件4: 中国GDP
    events.append({
        "event": "中国Q2 GDP数据",
        "status": "已发布",
        "update": "GDP增速趋缓，消费复苏乏力。社融数据低位。",
        "market_impact": "A股承压，政策刺激预期升温",
        "risk_level": "🟡中等",
    })
    
    # 事件5: 天气/农产品
    events.append({
        "event": "全球极端天气(2026夏季)",
        "status": "🔴持续",
        "update": "多国高温干旱，农产品期货(小麦/玉米)已涨至52周高附近",
        "market_impact": "农产品已充分定价，A股农业ETF≠全球粮价",
        "risk_level": "🟡中等",
    })
    
    # 事件6: 中国AI/硬科技
    events.append({
        "event": "中国AI供应链",
        "status": "🟢持续",
        "update": "DeepSeek时刻后中国AI市值上升。高盛:整体AI非泡沫，但半导体局部过热。",
        "market_impact": "机器人/半导体设备为主线，但高盛点名过热",
        "risk_level": "🟡半导体注意回调",
    })
    
    return events


# ============================================================
# 六、风险矩阵
# ============================================================

def generate_risk_matrix(indicators, events):
    """综合生成风险矩阵"""
    matrix = {
        "systemic_risks": [],
        "sector_risks": [],
        "opportunities": [],
    }
    
    # 从指标推断系统风险
    vix = indicators.get("VIX", {})
    if vix.get("price") and vix["price"] > 25:
        matrix["systemic_risks"].append("VIX>25: 全球恐慌模式")
    elif vix.get("price") and vix["price"] < 13:
        matrix["systemic_risks"].append("VIX<13: 过度安逸(黑天鹅风险)")
    
    usdjpy = indicators.get("USDJPY", {})
    if usdjpy.get("price") and usdjpy["price"] > 160:
        matrix["systemic_risks"].append("USD/JPY>160: 日元套息平仓风险极高")
    
    # 行业机会与风险
    copper = indicators.get("COPPER", {})
    gold = indicators.get("GOLD", {})
    if copper.get("price") and gold.get("price"):
        cu_au = copper["price"] / gold["price"]
        if cu_au < 0.00015:
            matrix["sector_risks"].append("铜/金比极度低位→全球衰退预期，周期股回避")
            matrix["opportunities"].append("铜/金比低位→防御资产(红利/国债)优于周期股")
    
    return matrix


# ============================================================
# 七、生成每日简报
# ============================================================

def generate_daily_brief():
    """主函数：生成每日宏观简报"""
    brief = {
        "timestamp": datetime.now().isoformat(),
        "date": datetime.now().strftime("%Y-%m-%d"),
        "data_sources": {
            "indicators": "Yahoo Finance API (免费,实时)",
            "central_banks": "利率期货+汇率推断",
            "investors": "Twitter Syndication + ETF代理指标",
            "research": "DDG搜索 + 已知共识",
            "events": "DDG搜索 + 人工维护",
        }
    }
    
    # 1. 经济指标
    print("="*60)
    print("📊 全球经济指标")
    print("="*60)
    indicators = fetch_economic_indicators()
    brief["indicators"] = indicators
    
    # 打印关键指标
    key_items = ["VIX","US_10Y","US_2Y","DXY","USDCNY","USDJPY",
                 "GOLD","OIL_WTI","COPPER","NIKKEI","NASDAQ","SPX"]
    for k in key_items:
        if k in indicators and "error" not in indicators[k]:
            d = indicators[k]
            p_val = d.get("price"); chg_val = d.get("chg_pct")
            ps = f"{p_val:>12.4f}" if isinstance(p_val,(int,float)) and p_val==p_val else "       N/A"
            cs = f"{chg_val:+.2f}%" if isinstance(chg_val,(int,float)) and chg_val==chg_val else "?"
            print("  {:<20s}: {:>12s}  ({})".format(d['name'], ps, cs))
    
    # 利差分析
    us10y = indicators.get("US_10Y", {}).get("price")
    us2y = indicators.get("US_2Y", {}).get("price")
    if us10y and us2y:
        spread = us10y - us2y
        signal = "🔴深度倒挂" if spread < -0.5 else ("🟡浅度倒挂" if spread < 0 else "🟢正常")
        print(f"\n  美债利差(10Y-2Y): {spread*100:.0f}bp {signal}")
        brief["yield_curve"] = {"spread_bp": round(spread*100,0), "signal": signal}
    
    # 2. 央行政策
    print(f"\n{'='*60}")
    print("🏛️ 央行政策信号")
    print("="*60)
    cb = fetch_central_bank_signals()
    brief["central_banks"] = cb
    for bank, info in cb.items():
        if "error" not in info:
            print(f"  {bank}: {info.get('stance',info.get('expected_action','?'))}")
    
    # 3. 投资人言论
    print(f"\n{'='*60}")
    print("🗣️ 著名投资人信号")
    print("="*60)
    investors = fetch_investor_signals()
    brief["investors"] = investors
    
    serenity = investors.get("Serenity", {})
    tweets = serenity.get("latest_tweets", [])
    if tweets:
        print(f"  Serenity (@aleabitoreddit):")
        for i, t in enumerate(tweets):
            print(f"    [{i+1}] {t[:120]}...")
    
    arkk = investors.get("Wood_ARKK", {})
    if arkk:
        print(f"  Cathie Wood/ARKK: {arkk.get('arkk_chg','?')}%")
    
    # 4. 投行研报
    print(f"\n{'='*60}")
    print("📋 投行观点")
    print("="*60)
    research = fetch_research_opinions()
    brief["research"] = research
    
    for v in research.get("known_consensus", []):
        print(f"  [{v['source']}] {v['view'][:120]}")
    
    scraped = research.get("scraped_headlines", [])
    if scraped:
        for s in scraped[:3]:
            print(f"  [{s['source']}] {s['headline'][:120]}")
    
        # 4B. 华尔街见闻快讯
    print(f"\n{'='*60}")
    print("📰 华尔街见闻快讯")
    print("="*60)
    wallstreetcn = fetch_wallstreetcn()
    brief["wallstreetcn"] = wallstreetcn
    for item in wallstreetcn[:8]:
        if "error" not in item:
            print(f"  [{item.get('source','')}] {item.get('content','')[:120]}")
    
    # 5. 重大事件
    print(f"\n{'='*60}")
    print("🌍 重大事件")
    print("="*60)
    events = fetch_major_events()
    brief["events"] = events
    for ev in events:
        print(f"  {ev['risk_level']} {ev['event']}: {ev['status']}")
        print(f"     影响: {ev['market_impact']}")
    
    # 6. 风险矩阵
    print(f"\n{'='*60}")
    print("⚠️ 风险矩阵")
    print("="*60)
    risk = generate_risk_matrix(indicators, events)
    brief["risk_matrix"] = risk
    
    for r in risk.get("systemic_risks", []):
        print(f"  🔴 {r}")
    for r in risk.get("sector_risks", []):
        print(f"  🟡 {r}")
    for o in risk.get("opportunities", []):
        print(f"  🟢 {o}")
    
    # 7. 保存
    import os
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    brief["summary"] = {
        "total_indicators": len([x for x in indicators if "error" not in x]),
        "central_bank_stance": {k: v.get("stance", "?") for k, v in cb.items() if "error" not in v},
        "investor_sentiment": "Serenity: " + (tweets[0][:80] if tweets else "无数据"),
        "top_risk": risk.get("systemic_risks", ["无"])[0] if risk.get("systemic_risks") else "无",
    }
    
    with open(DAILY_BRIEF, 'w') as f:
        json.dump(brief, f, indent=2, default=str, ensure_ascii=False)
    
    print(f"\n{'='*60}")
    print(f"✅ 每日简报已保存: {DAILY_BRIEF}")
    
    return brief


# ============================================================
# 主入口
# ============================================================

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--json":
        brief = generate_daily_brief()
    else:
        generate_daily_brief()


# ============================================================
# 国内实力派投资人视角 — 段永平模块
# ============================================================
# 段永平无法直接获取实时言论(他在雪球/网易博客但不公开API)
# 基于其公开投资哲学构建代理信号

def fetch_duan_yongping_signal():
    """
    段永平投资哲学代理信号
    
    核心理念(均来自公开访谈/博客/雪球发言):
      1. "做对的事情，把事情做对" → 只买理解的公司
      2. "买股票就是买公司" → 看商业模式不看短期波动
      3. "不做空、不借钱、不做不懂的东西"
      4. "right business, right people, right price"
      5. "敢为天下后" → 不追热点
      6. "stop doing list"比"to do list"更重要 → 知道不买什么
    
    当前信号推断(基于A股现状):
      - 如果AI/机器人暴涨→"涨太多了,现在不是买点"
      - 如果消费/白酒回调→"如果商业模式好,跌了才能买到好价格"
      - 对创新药: "不懂的东西不投" (段永平公开说过不懂医药)
    """
    signals = []
    
    # 核心信条
    signals.append({
        "name": "段永平",
        "philosophy": "做对的事情,把事情做对。买股票=买公司,不懂不投。",
        "stop_doing": [
            "不做空", "不借钱", "不投不懂的行业",
            "不追热点(敢为天下后)", "不频繁交易",
        ],
        "a_share_view": {
            "AI/机器人": "商业模式成熟了吗?如果不是,等等再说。right business first。",
            "创新药": "看不懂医药研发管线,不投。this is on my stop doing list。",
            "消费/白酒": "茅台是好生意。跌了是机会,但买点要好。right price matters。",
            "半导体": "设备国产替代是长期趋势,但要买有能力持续赚钱的公司。",
        },
        "signal": "🟡理性中性",
        "advice": "不要因为跌了就恐慌,也不要因为涨了就冲动。想清楚三件事:生意对吗?人对吗?价格对吗?三个都对才买。",
    })
    
    # 基于当前A股环境的操作提示
    signals.append({
        "name": "段永平·当前",
        "view": "A股暴跌→不是恐慌的理由。如果之前没买,现在也不该急着买。如果之前买了,跌了更不该急着卖。关键不是涨跌,是你买的公司值不值这个价。",
        "to_retail": "散户最大的错误:追涨杀跌。最大的正确:买自己真懂的公司,跌了加仓,涨了不动。",
    })
    
    return signals
