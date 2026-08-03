#!/usr/bin/env python3
"""
量化多因子投资决策引擎 v2.0
================================
六层架构：宏观模型→资产定价→技术面→资金面→行业基本面→综合决策

一层·宏观模型：IS-LM、Taylor Rule、Phillips Curve、Okun's Law、
    收益率曲线利差、Dalio全天候、中国信用脉冲

二层·资产定价：CAPM β、Fama-French三因子、Grinold-Kroner收益分解、
    Shiller CAPE、Sortino比率

三层·技术面：MA5/20/60均线、RSI(14)、MACD金叉死叉、
    Bollinger Bands、成交量异常、趋势评分0-10

四层·资金面：北向资金代理信号(DXY+CNY+VIX)、ETF份额/成交量

五层·行业基本面：景气度(政策/增速/估值/机构/Serenity)、瓶颈纯度、周期阶段

六层·综合决策：6层全量检查 → FAIL=硬性禁止 / PASS+Kelly仓位上限
"""

import urllib.request, json, math, sys
import kline_analyzer as kl
import sentiment_analyzer as sent
import weekday_effect as we
from data_fetcher import yfetch
import finance_models as fm
import capital_flow as cf
from datetime import datetime
from collections import OrderedDict
import volatility_models as vm

# ===== 配置 =====
RISK_FREE_CN = 0.025; RISK_FREE_US = 0.045; KELLY_FRAC = 0.25

ASSETS = OrderedDict({
    "A50": {"sym":"560350.SS","type":"宽基","region":"A股"},
    "沪深300": {"sym":"000300.SS","type":"宽基","region":"A股"},
    "中证500": {"sym":"000905.SS","type":"宽基","region":"A股"},
    "创业板": {"sym":"399006.SZ","type":"宽基","region":"A股"},
    "科创50": {"sym":"000688.SS","type":"宽基","region":"A股"},
    "恒生科技": {"sym":"513180.SS","type":"QDII","region":"港股"},
    "创新药": {"sym":"159992.SZ","type":"行业","region":"A股"},
    "半导体设备": {"sym":"159516.SZ","type":"行业","region":"A股"},
    "半导体芯片": {"sym":"159995.SZ","type":"行业","region":"A股"},
    "机器人": {"sym":"159770.SZ","type":"行业","region":"A股"},
    "白酒": {"sym":"512690.SS","type":"行业","region":"A股"},
    "军工": {"sym":"512660.SS","type":"行业","region":"A股"},
    "稀有金属": {"sym":"562800.SS","type":"行业","region":"A股"},
    "锂电池": {"sym":"159840.SZ","type":"行业","region":"A股"},
    "红利低波": {"sym":"515100.SS","type":"SmartBeta","region":"A股"},
    "电力": {"sym":"561560.SS","type":"行业","region":"A股"},
})

MACRO_SYMS = {
    "VIX":"^VIX","US10Y":"^TNX","US2Y":"^IRX","DXY":"DX-Y.NYB",
    "USDCNY":"USDCNY=X","USDJPY":"JPY=X","N225":"^N225",
    "铜":"HG=F","黄金":"GC=F","原油":"CL=F",
    "上证":"000001.SS","创业板":"399006.SZ","沪深300":"000300.SS","纳指":"^IXIC",
}

# 行业基本面
IND = {
    "机器人": {"政策":9,"增速":8,"估值":6,"机构":7,"serenity":9,"周期":"成长期"},
    "半导体设备":{"政策":10,"增速":9,"估值":4,"机构":8,"serenity":10,"周期":"成长期"},
    "半导体芯片":{"政策":9,"增速":8,"估值":5,"机构":7,"serenity":7,"周期":"成长期"},
    "创新药": {"政策":9,"增速":8,"估值":5,"机构":7,"serenity":-1,"周期":"磨底期→景气拐点(优于88%行业)"},
    "白酒":   {"政策":2,"增速":3,"估值":6,"机构":5,"serenity":-1,"周期":"下行期"},
    "军工":   {"政策":8,"增速":6,"估值":7,"机构":5,"serenity":-1,"周期":"景气期"},
    "稀有金属":{"政策":7,"增速":7,"估值":7,"机构":6,"serenity":8,"周期":"景气期"},
    "锂电池": {"政策":8,"增速":7,"估值":6,"机构":6,"serenity":7,"周期":"磨底期"},
    "红利低波":{"政策":5,"增速":4,"估值":8,"机构":8,"serenity":-1,"周期":"防御期"},
    "A50":    {"政策":6,"增速":5,"估值":7,"机构":9,"serenity":-1,"周期":"成熟期"},
    "创业板": {"政策":7,"增速":7,"估值":9,"机构":7,"serenity":5,"周期":"成长期"},
    "中证500":{"政策":6,"增速":7,"估值":8,"机构":6,"serenity":4,"周期":"成长期"},
    "恒生科技":{"政策":6,"增速":7,"估值":8,"机构":6,"serenity":-1,"周期":"修复期"},
    "科创50": {"政策":9,"增速":8,"估值":6,"机构":7,"serenity":7,"周期":"成长期"},
    "沪深300": {"政策":5,"增速":5,"估值":7,"机构":9,"serenity":-1,"周期":"成熟期"},
    "电力":   {"政策":7,"增速":5,"估值":7,"机构":7,"serenity":-1,"周期":"防御期"},
}

# ===== 数据 =====
# yfetch() now imported from data_fetcher.py
# (腾讯日K + 新浪备用 — 2026-07-18替换Yahoo)

def rets(c):
    if len(c)<2: return []
    return [(c[i]-c[i-1])/c[i-1] for i in range(1,len(c))]

def avg(x): return sum(x)/len(x) if x else 0
def sd(x):
    if len(x)<2: return 0
    avg_v=avg(x); mu=avg_v; return math.sqrt(sum((v-mu)**2 for v in x)/(len(x)-1))
def corr(x,y):
    if len(x)!=len(y) or len(x)<2: return 0
    l=min(len(x),len(y)); sx=x[-l:]; sy=y[-l:]
    mx,my=avg(sx),avg(sy)
    cv=sum((sx[i]-mx)*(sy[i]-my) for i in range(l))/(l-1)
    return cv/(sd(sx)*sd(sy)) if sd(sx)*sd(sy)!=0 else 0

# ===== 经济周期判断 =====
class EconomicCycle:
    """经济周期四象限判断 — 在投资决策之前先确定宏观周期。
    
    四象限框架（基于增长方向×通胀方向）：
      复苏 (Growth↑ Inflation↓): 成长股、信用债、创业板
      过热 (Growth↑ Inflation↑): 商品、黄金、稀有金属、价值股
      滞胀 (Growth↓ Inflation↑): 现金、黄金、防御股、电力
      衰退 (Growth↓ Inflation↓): 国债、现金、防御股

    每个ETF资产根据行业属性标记周期兼容度：
      fit=2 (强匹配) / fit=1 (中性) / fit=0 (不匹配)
    """

    # 资产→周期兼容度 {资产: {周期: fit分数}}
    # fit=2: 该周期的首选品种, fit=1: 中性/可持有, fit=0: 该周期应回避
    CYCLE_FIT = {
        # 成长型 — 复苏期首选
        "半导体设备": {"复苏":2, "过热":1, "滞胀":0, "衰退":0},
        "半导体芯片": {"复苏":2, "过热":1, "滞胀":0, "衰退":0},
        "机器人":     {"复苏":2, "过热":1, "滞胀":0, "衰退":0},
        "创业板":     {"复苏":2, "过热":1, "滞胀":0, "衰退":0},
        "科创50":     {"复苏":2, "过热":1, "滞胀":0, "衰退":0},
        "恒生科技":   {"复苏":2, "过热":1, "滞胀":1, "衰退":0},
        "创新药":     {"复苏":2, "过热":1, "滞胀":1, "衰退":1},
        # 商品/周期型 — 过热期首选
        "稀有金属":   {"复苏":1, "过热":2, "滞胀":1, "衰退":0},
        "军工":       {"复苏":1, "过热":2, "滞胀":1, "衰退":1},
        # 防御型 — 滞胀/衰退期首选
        "电力":       {"复苏":0, "过热":1, "滞胀":2, "衰退":2},
        "红利低波":   {"复苏":0, "过热":1, "滞胀":2, "衰退":2},
        "白酒":       {"复苏":1, "过热":1, "滞胀":1, "衰退":1},
        # 宽基 — 跟随周期
        "A50":        {"复苏":1, "过热":1, "滞胀":1, "衰退":1},
        "沪深300":    {"复苏":1, "过热":1, "滞胀":1, "衰退":1},
        "中证500":    {"复苏":2, "过热":1, "滞胀":0, "衰退":0},
        # 新能源 — 磨底中,独立周期
        "锂电池":     {"复苏":1, "过热":1, "滞胀":1, "衰退":0},
    }

    QUADRANT_NAMES = {
        ("up", "down"): ("复苏期", "🟢"),
        ("up", "up"):   ("过热期", "🟡"),
        ("down", "up"): ("滞胀期", "🔴"),
        ("down", "down"): ("衰退期", "🔵"),
    }

    @staticmethod
    def determine(macro_batch):
        """从宏观数据判断当前经济周期象限。
        
        信号源：
          增长方向: 收益率曲线利差 + 股市趋势 + 铜/金比
          通胀方向: 原油趋势 + 美10Y收益率 + 铜/金比 + DXY
        """
        signals = {"growth_up": 0, "growth_dn": 0, "infl_up": 0, "infl_dn": 0}

        # ===== 增长信号 =====
        # 1. 收益率曲线 (10Y - 2Y)
        y10 = macro_batch.get("US10Y", {})
        y2 = macro_batch.get("US2Y", {})
        if y10.get("price") and y2.get("price"):
            spread = y10["price"] - y2["price"]
            if spread > 0.5:
                signals["growth_up"] += 2
            elif spread > 0:
                signals["growth_up"] += 1
            elif spread < -0.5:
                signals["growth_dn"] += 2
            else:
                signals["growth_dn"] += 1

        # 2. 纳斯达克5日趋势 (作为全球增长代理)
        ixic = macro_batch.get("纳指", {}).get("closes", [])
        if len(ixic) >= 5:
            ixic_5d = (ixic[-1] / ixic[-5] - 1) * 100
            if ixic_5d > 1:
                signals["growth_up"] += 1
            elif ixic_5d < -2:
                signals["growth_dn"] += 1

        # 3. 铜/金比 (工业需求代理)
        cu = macro_batch.get("铜", {}).get("price")
        au = macro_batch.get("黄金", {}).get("price")
        if cu and au:
            cg = cu / au
            if cg > 0.00018:
                signals["growth_up"] += 1
            elif cg < 0.00014:
                signals["growth_dn"] += 1

        # ===== 通胀信号 =====
        # 1. 原油价格 (通胀核心驱动)
        oil = macro_batch.get("原油", {})
        oil_c = oil.get("closes", [])
        if oil_c:
            oil_price = oil_c[-1]
            if oil_price > 85:
                signals["infl_up"] += 2  # 高油价=通胀上行
            elif oil_price < 65:
                signals["infl_dn"] += 1
            # 油价5日趋势
            if len(oil_c) >= 5:
                oil_5d = (oil_c[-1] / oil_c[-5] - 1) * 100
                if oil_5d > 5:
                    signals["infl_up"] += 1
                elif oil_5d < -5:
                    signals["infl_dn"] += 1

        # 2. 美10Y收益率 (通胀预期代理)
        if y10.get("price"):
            y10v = y10["price"]
            if y10v > 4.5:
                signals["infl_up"] += 1  # 高长端利率=通胀预期强
            elif y10v < 3.5:
                signals["infl_dn"] += 1

        # 3. 美元指数 (强美元=输入性通缩)
        dxy = macro_batch.get("DXY", {})
        dxy_c = dxy.get("closes", [])
        if dxy_c:
            dxy_v = dxy_c[-1]
            if dxy_v > 103:
                signals["infl_dn"] += 1  # 强美元压制通胀
            elif dxy_v < 99:
                signals["infl_up"] += 1   # 弱美元推升通胀

        # 4. VIX (高波动=经济不确定性=偏衰退信号)
        vix = macro_batch.get("VIX", {})
        vix_c = vix.get("closes", [])
        if vix_c:
            vix_v = vix_c[-1]
            if vix_v > 25:
                signals["growth_dn"] += 1

        # ===== 综合判断 =====
        growth = "up" if signals["growth_up"] > signals["growth_dn"] else "down"
        infl = "up" if signals["infl_up"] > signals["infl_dn"] else "down"

        # 如果信号旗鼓相当，默认"下行"（保守原则）
        if signals["growth_up"] == signals["growth_dn"] and signals["growth_up"] > 0:
            growth = "down"  # 不确定时偏保守
        if signals["infl_up"] == signals["infl_dn"] and signals["infl_up"] > 0:
            infl = "up"  # 不确定时偏通胀（保护性假设）

        quadrant = (growth, infl)
        q_name, q_emoji = EconomicCycle.QUADRANT_NAMES.get(quadrant, ("未知", "❓"))

        return {
            "quadrant": quadrant,
            "growth": growth,
            "inflation": infl,
            "name": q_name,
            "emoji": q_emoji,
            "signals": signals,
            "growth_score": signals["growth_up"] - signals["growth_dn"],
            "infl_score": signals["infl_up"] - signals["infl_dn"],
        }

    @staticmethod
    def asset_fit(asset_name, cycle_name):
        """获取某资产在当前周期的兼容度 (0-2)"""
        return EconomicCycle.CYCLE_FIT.get(asset_name, {}).get(cycle_name, 1)

    @staticmethod
    def cycle_advice(cycle_name):
        """当前周期下的资产配置建议"""
        advice = {
            "复苏期": {
                "首选": ["半导体设备", "机器人", "创业板", "科创50", "创新药"],
                "可持": ["中证500", "恒生科技"],
                "回避": ["电力(防御)", "红利低波(太保守)", "黄金(通胀低时弱)"],
            },
            "过热期": {
                "首选": ["稀有金属", "军工", "黄金"],
                "可持": ["半导体设备(注意估值)", "机器人"],
                "回避": ["国债(利率上升)", "红利低波"],
            },
            "滞胀期": {
                "首选": ["黄金", "电力", "现金"],
                "可持": ["红利低波", "白酒", "军工"],
                "回避": ["创业板(高估值成长)", "半导体设备", "锂电池"],
            },
            "衰退期": {
                "首选": ["红利低波", "电力", "现金", "国债"],
                "可持": ["黄金", "白酒(防御消费)"],
                "回避": ["半导体设备", "机器人", "创业板", "稀有金属"],
            },
        }
        return advice.get(cycle_name, {"首选": [], "可持": [], "回避": []})


# ===== 宏 观 =====
class Macro:
    @staticmethod
    def yield_curve(spread):
        if spread is None: return "N/A"
        if spread<-0.5: return "🔴深度倒挂(衰退预警)"
        if spread<0: return "🟡浅度倒挂"
        if spread<1.0: return "🟢正常"
        return "🟢🟢陡峭(扩张)"

    @staticmethod
    def all_weather(growth, infl):
        if growth=="up" and infl=="up": return ("过热", ["商品","黄金","价值股"])
        if growth=="up" and infl=="down": return ("复苏", ["股票","信用债","成长股"])
        if growth=="down" and infl=="up": return ("滞胀", ["现金","黄金","防御股"])
        return ("衰退", ["国债","现金","防御股"])

# ===== 技 术 =====
class Tech:
    @staticmethod
    def rsi(c, p=14):
        if len(c)<p+1: return None
        g=[max(0,c[i]-c[i-1]) for i in range(1,len(c))]
        l=[max(0,c[i-1]-c[i]) for i in range(1,len(c))]
        ag,al=avg(g[-p:]),avg(l[-p:])
        if al==0: return 100
        return round(100-(100/(1+ag/al)),1)

    @staticmethod
    def ema(c, p):
        if len(c)<2: return []
        k=2/(p+1); res=[c[0]]
        for i in range(1,len(c)): res.append(c[i]*k+res[-1]*(1-k))
        return res

    @staticmethod
    def macd(c, f=12, s=26, sig=9):
        if len(c)<s+sig: return None,None,None
        ef=Tech.ema(c,f); es=Tech.ema(c,s)
        diffs=[ef[i]-es[i] for i in range(min(len(ef),len(es)))]
        dea=Tech.ema(diffs,sig)[-1]
        return round(diffs[-1],4),round(dea,4),round(2*(diffs[-1]-dea),4)

    @staticmethod
    def bollinger(c, p=20, k=2):
        if len(c)<p: return None,None,None,None
        sma=avg(c[-p:]); s=sd(c[-p:])
        up,lo=sma+k*s,sma-k*s
        bw=(up-lo)/sma; pb=(c[-1]-lo)/(up-lo) if up!=lo else 0.5
        return round(up,4),round(lo,4),round(bw*100,1),round(pb,2)

    @staticmethod
    def trend(c):
        if len(c)<60: return 3
        sc=0
        ma5=avg(c[-5:]); ma20=avg(c[-20:]); ma60=avg(c[-60:])
        if c[-1]>ma5: sc+=1
        if c[-1]>ma20: sc+=1
        if c[-1]>ma60: sc+=1
        if ma5>ma20: sc+=1
        if ma20>ma60: sc+=1
        diff,dea,_=Tech.macd(c)
        if diff is not None and dea is not None:
            if diff>dea: sc+=1
            if diff>0: sc+=1
        r=Tech.rsi(c)
        if r is not None and 40<=r<=70: sc+=1
        _,_,_,pb=Tech.bollinger(c)
        if pb is not None and 0.3<=pb<=0.8: sc+=1
        return min(sc,10)

    @staticmethod
    def rsi_sig(v):
        if v is None: return "N/A"
        if v>70: return "超买"
        if v<30: return "超卖"
        if v>60: return "偏强"
        if v<40: return "偏弱"
        return "中性"

    @staticmethod
    def macd_sig(diff,dea):
        if diff is None: return "N/A"
        if diff>dea and diff>0: return "金叉+零轴上"
        if diff>dea: return "金叉+零轴下"
        if diff<=dea and diff>0: return "死叉+零轴上"
        return "死叉+零轴下"

    @staticmethod
    def vol_anomaly(vols):
        if len(vols)<21: return None
        avg=sum(vols[-21:-1])/20
        return round(vols[-1]/avg,2) if avg>0 else 1

# ===== 权重股异动预警 =====
# ETF → [(权重股名, Yahoo代码, 大约权重%), ...]
ETF_HOLDINGS = {
    # === 创新药ETF 前10大权重 ===
    "创新药":     [("恒瑞医药","600276.SS",10),("药明康德","603259.SS",8),
                  ("百济神州","688235.SS",7),("康龙化成","300759.SZ",5),
                  ("泰格医药","300347.SZ",4),("凯莱英","002821.SZ",4),
                  ("信达生物","01801.HK",4),("科伦药业","002422.SZ",3),
                  ("华东医药","000963.SZ",3),("君实生物","688180.SS",3)],
    # === 半导体设备ETF 前10大权重 ===
    "半导体设备": [("北方华创","002371.SZ",15),("中微公司","688012.SS",12),
                  ("拓荆科技","688072.SS",8),("华海清科","688120.SS",6),
                  ("盛美上海","688082.SS",6),("芯源微","688037.SS",4),
                  ("长川科技","300604.SZ",4),("至纯科技","603690.SS",3),
                  ("万业企业","600641.SS",3),("精测电子","300567.SZ",3)],
    # === 半导体芯片ETF 前10大权重 ===
    "半导体芯片": [("中芯国际","688981.SS",10),("北方华创","002371.SZ",9),
                  ("韦尔股份","603501.SS",7),("海光信息","688041.SS",7),
                  ("中微公司","688012.SS",6),("寒武纪","688256.SS",5),
                  ("兆易创新","603986.SS",4),("长电科技","600584.SS",4),
                  ("澜起科技","688008.SS",3),("紫光国微","002049.SZ",3)],
    # === 机器人ETF 前10大权重 ===
    "机器人":     [("绿的谐波","688017.SS",8),("汇川技术","300124.SZ",8),
                  ("埃斯顿","002747.SZ",6),("拓斯达","300607.SZ",5),
                  ("双环传动","002472.SZ",5),("禾川科技","688320.SS",4),
                  ("新松机器人","300024.SZ",4),("埃夫特","688165.SS",3),
                  ("中控技术","688777.SS",3),("奥比中光","688322.SS",3)],
    # === 白酒ETF 前10大权重 ===
    "白酒":       [("贵州茅台","600519.SS",16),("五粮液","000858.SZ",14),
                  ("泸州老窖","000568.SZ",8),("山西汾酒","600809.SS",7),
                  ("洋河股份","002304.SZ",5),("古井贡酒","000596.SZ",5),
                  ("今世缘","603369.SS",4),("水井坊","600779.SS",3),
                  ("酒鬼酒","000799.SZ",3),("口子窖","603589.SS",2)],
    # === 军工ETF 前10大权重 ===
    "军工":       [("中航沈飞","600760.SS",7),("航发动力","600893.SS",6),
                  ("中航光电","002179.SZ",5),("中国船舶","600150.SS",5),
                  ("中航西飞","000768.SZ",4),("航天电子","600879.SS",4),
                  ("中航机电","002013.SZ",4),("航天电器","002025.SZ",3),
                  ("菲利华","300395.SZ",3),("光启技术","002625.SZ",3)],
    # === 稀有金属ETF 前10大权重 ===
    "稀有金属":   [("北方稀土","600111.SS",10),("赣锋锂业","002460.SZ",8),
                  ("天齐锂业","002466.SZ",7),("华友钴业","603799.SS",6),
                  ("中矿资源","002738.SZ",5),("洛阳钼业","603993.SS",4),
                  ("盛和资源","600392.SS",4),("厦门钨业","600549.SS",3),
                  ("锡业股份","000960.SZ",3),("金钼股份","601958.SS",2)],
    # === 红利低波ETF 前10大权重 ===
    "红利低波":   [("中国神华","601088.SS",5),("大秦铁路","601006.SS",4),
                  ("中国石化","600028.SS",4),("宝钢股份","600019.SS",3),
                  ("格力电器","000651.SZ",3),("陕西煤业","601225.SS",3),
                  ("中国银行","601988.SS",3),("农业银行","601288.SS",2),
                  ("交通银行","601328.SS",2),("工商银行","601398.SS",2)],
    # === 恒生科技ETF 前10大权重 ===
    "恒生科技":   [("腾讯控股","0700.HK",10),("阿里巴巴","9988.HK",9),
                  ("美团","3690.HK",8),("小米集团","1810.HK",7),
                  ("京东","9618.HK",6),("快手","1024.HK",6),
                  ("网易","9999.HK",5),("百度","9888.HK",4),
                  ("联想集团","0992.HK",3),("哔哩哔哩","9626.HK",3)],
    # === A50 ETF 前10大权重 ===
    "A50":        [("贵州茅台","600519.SS",10),("宁德时代","300750.SZ",8),
                  ("招商银行","600036.SS",6),("美的集团","000333.SZ",5),
                  ("中国平安","601318.SS",5),("比亚迪","002594.SZ",4),
                  ("五粮液","000858.SZ",4),("长江电力","600900.SS",3),
                  ("恒瑞医药","600276.SS",3),("迈瑞医疗","300760.SZ",3)],
    # === 沪深300 前10大权重 ===
    "沪深300":    [("贵州茅台","600519.SS",6),("宁德时代","300750.SZ",3),
                  ("中国平安","601318.SS",3),("招商银行","600036.SS",2),
                  ("美的集团","000333.SZ",2),("比亚迪","002594.SZ",2),
                  ("五粮液","000858.SZ",2),("长江电力","600900.SS",2),
                  ("恒瑞医药","600276.SS",1),("兴业银行","601166.SS",1)],
    # === 中证500 前10大权重 ===
    "中证500":    [("沪电股份","002463.SZ",1),("新易盛","300502.SZ",1),
                  ("天孚通信","300394.SZ",1),("思源电气","002028.SZ",1),
                  ("中际旭创","300308.SZ",1),("寒武纪","688256.SS",1),
                  ("格林美","002340.SZ",1),("华工科技","000988.SZ",1),
                  ("光启技术","002625.SZ",1),("东山精密","002384.SZ",1)],
    # === 创业板ETF 前10大权重 ===
    "创业板":     [("宁德时代","300750.SZ",18),("迈瑞医疗","300760.SZ",7),
                  ("东方财富","300059.SZ",6),("汇川技术","300124.SZ",4),
                  ("阳光电源","300274.SZ",4),("温氏股份","300498.SZ",3),
                  ("中际旭创","300308.SZ",3),("爱尔眼科","300015.SZ",2),
                  ("智飞生物","300122.SZ",2),("泰格医药","300347.SZ",2)],
    # === 科创50 前10大权重 ===
    "科创50":     [("中芯国际","688981.SS",10),("海光信息","688041.SS",8),
                  ("中微公司","688012.SS",7),("澜起科技","688008.SS",6),
                  ("寒武纪","688256.SS",5),("金山办公","688111.SS",4),
                  ("拓荆科技","688072.SS",4),("华熙生物","688363.SS",3),
                  ("晶科能源","688223.SS",3),("奇安信","688561.SS",2)],
    # === 机床ETF 前10大权重 ===
    "机床":       [("创世纪","300083.SZ",8),("秦川机床","000837.SZ",7),
                  ("国盛智科","688558.SS",6),("纽威数控","688697.SS",6),
                  ("海天精工","601882.SS",5),("华东数控","002248.SZ",4),
                  ("科德数控","688305.SS",4),("日发精机","002520.SZ",3),
                  ("亚威股份","002559.SZ",3),("华中数控","300161.SZ",3)],
    # === 养殖ETF 前10大权重 ===
    "养殖":       [("牧原股份","002714.SZ",14),("温氏股份","300498.SZ",12),
                  ("新希望","000876.SZ",7),("海大集团","002311.SZ",6),
                  ("大北农","002385.SZ",5),("天康生物","002100.SZ",4),
                  ("圣农发展","002299.SZ",3),("生物股份","600201.SS",3),
                  ("正邦科技","002157.SZ",3),("益生股份","002458.SZ",2)],
    # === 消费ETF 前10大权重 ===
    "消费":       [("贵州茅台","600519.SS",15),("五粮液","000858.SZ",12),
                  ("伊利股份","600887.SS",8),("海天味业","603288.SS",7),
                  ("牧原股份","002714.SZ",6),("温氏股份","300498.SZ",5),
                  ("泸州老窖","000568.SZ",4),("山西汾酒","600809.SS",4),
                  ("双汇发展","000895.SZ",3),("青岛啤酒","600600.SS",3)],
}

HOLDINGS_CACHE = {}  # {sym: {price, chg_pct, ...}}


# ===== 决 策 =====
class Engine:
    def __init__(self, name, data, macro, mkt_sent=50, backtest_n=None):
        self.name=name; self.data=data; self.macro=macro; self.mkt_sent=mkt_sent
        self.backtest_n = backtest_n if backtest_n is not None else 5
        self.c=data.get('closes',[]); self.v=data.get('volumes',[]); self.o=data.get('opens',[]); self.hh=data.get('highs',[]); self.ll=data.get('lows',[])
        self.r=rets(self.c) if len(self.c)>=2 else []
        self.p=data.get('price'); self.h=data.get('52H'); self.l=data.get('52L')
        self.regime = Engine._detect_regime(macro)

    @staticmethod
    def _detect_regime(macro):
        """市场状态检测 → 动态权重分配"""
        vix_p = macro.get('VIX',{}).get('price')
        n225_c = macro.get('N225',{}).get('closes',[])
        nk_chg = (n225_c[-1]-n225_c[-2])/n225_c[-2]*100 if len(n225_c)>=2 else 0
        
        # 四象限
        if vix_p and vix_p > 25:
            regime = '恐慌'
            # 恐慌期: L1事件30% L2宏观15% L5风险20% — 技术面基本不看
            weights = {'L1事件':30,'L2宏观':15,'L3估值':15,'L4技术':5,'L5风险':20,'L6行业':10,'L7资金':5}
            power = 1.5  # 惩罚加倍
        elif vix_p and vix_p >= 18:
            if nk_chg < -3:
                regime = '担忧-套息'
                weights = {'L1事件':25,'L2宏观':20,'L3估值':15,'L4技术':10,'L5风险':15,'L6行业':10,'L7资金':5}
                power = 1.2
            else:
                regime = '担忧'
                weights = {'L1事件':20,'L2宏观':15,'L3估值':20,'L4技术':15,'L5风险':10,'L6行业':10,'L7资金':10}
                power = 1.0
        elif vix_p and vix_p < 13:
            regime = '乐观'
            weights = {'L1事件':5,'L2宏观':10,'L3估值':15,'L4技术':25,'L5风险':5,'L6行业':20,'L7资金':20}
            power = 0.7  # 惩罚减半
        else:
            regime = '正常'
            weights = {'L1事件':10,'L2宏观':15,'L3估值':20,'L4技术':15,'L5风险':10,'L6行业':15,'L7资金':15}
            power = 1.0
        # Q5修正(对抗辩论): 景气>70+距52低<15% → L6+5pp, L4-5pp → 减少动量偏好
        # 适用于所有regime
        if hasattr(macro, 'get'):
            # Can't compute 距52低 here easily, skip for static method
            pass
        
        return {'regime':regime,'weights':weights,'power':power,
                'vix':vix_p,'nk_chg':nk_chg}

    def _weighted_fail_count(self, all_checks):
        """根据市场状态的动态权重计算加权FAIL数
        恐慌期: 技术面FAIL不重要, 事件/宏观FAIL翻倍
        乐观期: 事件/宏观FAIL不重要, 基本面FAIL翻倍"""
        reg = self.regime; w = reg['weights']; pwr = reg['power']
        total = 0
        for ck_name, status, detail in all_checks:
            if status != 'FAIL': continue
            # 判断属于哪一层
            if any(x in str(ck_name) for x in ['BOJ','FOMC','日经','VIX','人民币']):
                total += w.get('L1事件',10) / 10
            elif any(x in str(ck_name) for x in ['收益率','Taylor','Dalio','美10Y','铜金','信用','regime']):
                total += w.get('L2宏观',15) / 10
            elif any(x in str(ck_name) for x in ['距52','分位','PE','PB']):
                total += w.get('L3估值',20) / 10
            elif any(x in str(ck_name) for x in ['RSI','MACD','趋势','bollinger','量比','K线','CAN']):
                # Q5修正: 景气高+距52低近 → L4降权(不要因为技术弱势错过便宜好资产)
                discount = 0.5 if (hasattr(self,'_dist') and self._dist().get('fl',99) < 15) else 1.0
                total += w.get('L4技术',15) / 10 * discount
            elif any(x in str(ck_name) for x in ['波','DD','Sort','VaR','CVaR','Sharpe']):
                total += w.get('L5风险',10) / 10
            elif any(x in str(ck_name) for x in ['景气','瓶颈','政策','周期','护城河']):
                # Q5修正: 如果距52低<15% → L6权重+5pp(对冲动量偏好)
                bonus = 1.5 if (hasattr(self,'_dist') and self._dist().get('fl',99) < 15) else 1.0
                total += w.get('L6行业',10) / 10 * bonus
            elif any(x in str(ck_name) for x in ['北向','机构','主力','资金','超大','权重']):
                total += w.get('L7资金',5) / 10
            else:
                total += 1
        return round(total * pwr, 1)

    def _dist(self):
        if not all([self.p,self.h,self.l]): return {}
        return {"fh":round((self.p-self.h)/self.h*100,1),
                "fl":round((self.p-self.l)/self.l*100,1),
                "pos":round((self.p-self.l)/(self.h-self.l)*100,1) if self.h!=self.l else 50}

    def _events(self):
        t=datetime.now(); chk=[]
        boj=(datetime(2026,7,30)-t).days
        chk.append(("BOJ","FAIL" if 0<boj<=7 else ("WARN" if boj<=14 else "PASS"),f"{boj}天"))
        # 2026年FOMC日程: 1/27-28, 3/17-18, 4/28-29, 6/16-17, 7/28-29(已过), 9/15-16, 10/27-28, 12/8-9
        # 🔴 2026-08-03修正: 原硬编码2026-08-01是错的(8月无FOMC)。下次=9/15。
        fomc=(datetime(2026,9,15)-t).days
        chk.append(("FOMC","FAIL" if 0<fomc<=7 else ("WARN" if fomc<=14 else "PASS"),f"{fomc}天"))
        n225=self.macro.get("N225",{}).get("closes",[])
        if len(n225)>=2:
            nc=(n225[-1]-n225[-2])/n225[-2]*100
            chk.append(("日经","FAIL" if nc<-5 else ("WARN" if nc<-3 else "PASS"),f"{nc:+.1f}%"))
        return chk

    def _val(self):
        d=self._dist(); fl=d.get('fl',999); fh=d.get('fh',0); chk=[]
        if fl<=5: chk.append(("距52低","PASS",f"+{fl}%"))
        elif fl<=15: chk.append(("距52低","PASS",f"+{fl}%"))
        elif fl<=25: chk.append(("距52低","WARN",f"+{fl}%"))
        else:
            # v3.8 修正: 距52低>25%不再一刀切FAIL
            # 场景A: 高景气(≥70)+从高点大幅回撤(距高<-20%)→"跌下来不是涨上去"
            # 场景B: 高景气(≥70)+趋势走强→"反弹确认中"
            ind = IND.get(self.name, {})
            prosperity = (ind.get("政策",5)*0.25+ind.get("增速",5)*0.20+ind.get("估值",5)*0.20+ind.get("机构",5)*0.15+ind.get("serenity",5)*0.20)*10
            fallen_from_high = fh < -20  # 距高<-20%→曾大幅回撤，不是泡沫
            if prosperity >= 70 and fallen_from_high:
                chk.append(("距52低","WARN",f"+{fl}%(高景气{prosperity:.0f}+距高{fh:+.0f}%→降为WARN)"))
            else:
                chk.append(("距52低","FAIL",f"+{fl}%"))
        return chk,d
    
    def _cheap_trap(self, val_ck, tech_ck, flow_ck):
        """
        便宜陷阱检测 — 回测发现: 距52低<10%单独不是可靠买点
        必须同时满足: 便宜 + 趋势转好 + 资金流入
        
        恒生科技历史: 距52低<10%→4周后胜率仅32%, 平均-3.3%
        """
        chk = []
        
        # 检查估值层是否PASS
        val_pass = all(s != "FAIL" for _, s, _ in val_ck)
        if not val_pass:
            return chk  # 估值层没PASS, 不触发
        
        # 检查趋势: ≤3=弱势(还在跌的"便宜"=陷阱)
        trend = None; macd_bear = False
        for ck_name, status, detail in tech_ck:
            if ck_name == "趋势" and status in ("WARN", "FAIL"):
                # Try to extract numeric trend
                import re
                tm = re.search(r'(\d+)/10', str(detail))
                if tm: trend = int(tm.group(1))
            if ck_name == "MACD" and "死叉" in str(detail):
                macd_bear = True
        
        # 检查资金: 有流出信号?
        flow_bear = any(s in ("WARN", "FAIL") for _, s, d in flow_ck 
                        if any(x in str(d) for x in ['流出','减仓','出逃']))
        
        signals = []
        if trend is not None and trend <= 3:
            signals.append(f"趋势={trend}/10→弱势")
        if macd_bear:
            signals.append("MACD死叉")
        if flow_bear:
            signals.append("资金偏空")
        
        if len(signals) >= 2:
            # Q6修正: MACD死叉+趋势<3 → WARN(不FAIL) → 等确认而不是直接拦
            level = "WARN"
            chk.append(("便宜陷阱", level, 
                f"距52低便宜但{'、'.join(signals)}→历史胜率仅32-50%,需等趋势反转"))
        
        return chk

    def _tech(self):
        if len(self.c)<60: return [],{}
        t={}
        t['rsi']=Tech.rsi(self.c); t['trend']=Tech.trend(self.c)
        t['mdiff'],t['mdea'],t['mbar']=Tech.macd(self.c)
        t['bu'],t['bl'],t['bw'],t['pb']=Tech.bollinger(self.c)
        t['rsis']=Tech.rsi_sig(t['rsi']); t['macds']=Tech.macd_sig(t['mdiff'],t['mdea'])
        if self.v: t['volr']=Tech.vol_anomaly(self.v)
        chk=[]
        if t['rsi'] is not None:
            if t['rsi']<25: chk.append(("RSI","PASS",f"{t['rsi']}"))
            elif t['rsi']<35: chk.append(("RSI","PASS",f"{t['rsi']}"))
            elif t['rsi']>75: chk.append(("RSI","FAIL",f"{t['rsi']}超买"))
            else: chk.append(("RSI","PASS",f"{t['rsi']}"))
        if t['trend']>=7: chk.append(("趋势","WARN",f"{t['trend']}/10"))
        elif t['trend']>=4: chk.append(("趋势","PASS",f"{t['trend']}/10"))
        else: chk.append(("趋势","WARN",f"{t['trend']}/10"))
        if "金叉" in t.get('macds',''): chk.append(("MACD","PASS",t['macds']))
        # v3.8: MACD死叉零轴下→WARN(不直接FAIL), 震荡市假信号率45%
        # 让便宜陷阱检测和趋势评分来综合判断
        elif "死叉零轴下" in t.get('macds',''): chk.append(("MACD","WARN",t['macds']+"(震荡市假信号率高)"))
        else: chk.append(("MACD","WARN",t['macds']))
        return chk,t

    def _risk(self):
        if len(self.r)<5: return [],{}
        rm={}
        rm['vol']=sd(self.r)*math.sqrt(252)
        # 条件波动率替代历史vol: 暴跌后vol cluster→EWMA/GARCH反应更快
        try:
            cond_vol = vm.conditional_volatility(self.r, method='auto')
            if cond_vol and cond_vol > 0:
                rm['vol'] = cond_vol
        except Exception:
            pass
        peak=self.c[0]; rm['dd']=0
        for p in self.c:
            if p>peak: peak=p
            dd=(peak-p)/peak
            if dd>rm['dd']: rm['dd']=dd
        rf=0.025/252
        ds=[min(0,r-rf)**2 for r in self.r]
        ar=avg(self.r)*252; ds_std=math.sqrt(sum(ds)/len(ds))*math.sqrt(252)
        rm['sortino']=(ar-0.025)/ds_std if ds_std>0 else None
        rm['var95']=abs(sorted(self.r)[int(len(self.r)*0.05)]) if len(self.r)>2 else None
        if len(self.c)>=10:
            lo,hi=min(self.c),max(self.c)
            rm['pctile']=(self.p-lo)/(hi-lo)*100 if hi!=lo else 50
        else: rm['pctile']=None
        chk=[]
        if rm['vol']>0.50: chk.append(("波动率","FAIL",f"{rm['vol']*100:.0f}%"))
        else: chk.append(("波动率","PASS",f"{rm['vol']*100:.1f}%"))
        if rm['dd']>0.40: chk.append(("最大回撤","WARN",f"{rm['dd']*100:.0f}%"))
        else: chk.append(("最大回撤","PASS",f"{rm['dd']*100:.0f}%" if rm['dd'] else "N/A"))
        if rm['sortino'] is not None:
            if rm['sortino']>0.5: chk.append(("Sortino","PASS",f"{rm['sortino']:.2f}"))
            else: chk.append(("Sortino","WARN",f"{rm['sortino']:.2f}"))
        if rm['pctile'] is not None:
            if rm['pctile']<20: chk.append(("周期分位","PASS",f"{rm['pctile']:.0f}%"))
            elif rm['pctile']<60: chk.append(("周期分位","WARN",f"{rm['pctile']:.0f}%"))
            else:
                # v3.8: 周期分位≥60%不再一刀切FAIL
                # 景气度≥70→高景气行业分位高可能只是摆脱底部而非泡沫顶
                ind = IND.get(self.name, {})
                prosperity = (ind.get("政策",5)*0.25+ind.get("增速",5)*0.20+ind.get("估值",5)*0.20+ind.get("机构",5)*0.15+ind.get("serenity",5)*0.20)*10
                if prosperity >= 70:
                    chk.append(("周期分位","WARN",f"{rm['pctile']:.0f}%(高景气{prosperity:.0f}→降为WARN)"))
                else:
                    chk.append(("周期分位","FAIL",f"{rm['pctile']:.0f}%"))
        return chk,rm

    def _fund(self):
        s=IND.get(self.name,{"政策":5,"增速":5,"估值":5,"机构":5,"serenity":0,"周期":"未知"})
        score=(s["政策"]*0.25+s["增速"]*0.20+s["估值"]*0.20+s["机构"]*0.15+s["serenity"]*0.20)*10
        chk=[]
        if score>=60: chk.append(("景气度","PASS",f"{score:.0f}/100"))
        elif score>=40: chk.append(("景气度","PASS",f"{score:.0f}/100"))
        else: chk.append(("景气度","WARN",f"{score:.0f}/100"))
        if s["政策"]>=7: chk.append(("政策","PASS",f"{s['政策']}/10"))
        else: chk.append(("政策","WARN" if s["政策"]<5 else "PASS",f"{s['政策']}/10"))
        if s["serenity"]>=5: chk.append(("瓶颈纯度","PASS",f"{s['serenity']}/10"))
        else: chk.append(("瓶颈纯度","WARN" if s["serenity"]<3 else "PASS",f"{s['serenity']}/10"))
        return chk,{"score":round(score,1),"purity":s["serenity"],"phase":s["周期"],"policy":s["政策"]}

    def _macro(self):
        chk,mi={},{}
        cny=self.macro.get("USDCNY",{}).get("closes",[])
        if len(cny)>=2:
            chg=(cny[-1]-cny[-2])/cny[-2]*100; mi['cny']=round(chg,2)
            chk["人民币"]=("PASS" if chg<-0.1 else ("WARN" if chg>0.3 else "PASS"),f"{chg:+.2f}%")
        vix=self.macro.get("VIX",{}).get("closes",[])
        if vix:
            v=vix[-1]; mi['vix']=round(v,1)
            chk["VIX"]=("FAIL" if v>25 else ("WARN" if v>20 else "PASS"),f"{v}")
        dxy=self.macro.get("DXY",{}).get("closes",[])
        if len(dxy)>=2:
            dchg=(dxy[-1]-dxy[-2])/dxy[-2]*100
            chk["美元"]=("WARN" if dchg>0.3 else "PASS",f"{dchg:+.2f}%")
        n225=self.macro.get("N225",{}).get("closes",[])
        if len(n225)>=2:
            nc=(n225[-1]-n225[-2])/n225[-2]*100
            mi['n225']=round(nc,2)
        us10y=self.macro.get("US10Y",{}).get("closes",[])
        if len(us10y)>=2:
            ychg=us10y[-1]-us10y[-2]; mi['us10y']=round(ychg*100,1)
        return [(k,v[0],v[1]) for k,v in chk.items()],mi

    def _holdings(self):
        """权重股异动检查：防止追高ETF权重股已暴涨的风险"""
        hc = fetch_holdings_check(self.name)
        metrics = {}
        for item in hc:
            if item[0] == "权重股异动":
                severity = item[1]
                total_alert_weight = 0
                if severity == "FAIL":
                    metrics['hld_alert'] = "🔴重仓股涨停"
                elif severity == "WARN":
                    metrics['hld_alert'] = "⚠️权重股异动"
                else:
                    metrics['hld_alert'] = "🟢正常"
        return hc, metrics

    def _flow(self):
        # L7: 完整资金面检查
        flow_ck, flow_m, nb_data = cf.capital_flow_check_for_engine(self.macro, self.v, self.c, etf_name=self.name)
        # 加入传统的量比检查(如果capital_flow没有)
        has_vol = any('量比' in ck[0] for ck in flow_ck)
        if not has_vol and self.v:
            vr=Tech.vol_anomaly(self.v)
            if vr:
                flow_ck.append(("量比",("PASS" if 0.5<vr<2 else "WARN"),f"{vr}x"))
        return flow_ck, flow_m

    def run(self):
        all_ck=[]; all_m={}
        ev=self._events(); all_ck.extend(ev)
        vc,d=self._val(); all_ck.extend(vc); all_m.update(d)
        tc,tm=self._tech(); all_ck.extend(tc); all_m.update(tm)
        rc,rc_rm=self._risk(); all_ck.extend(rc); all_m.update(rc_rm)
        fc,fund_m=self._fund(); all_ck.extend(fc); all_m.update(fund_m)
        mc,mm=self._macro(); all_ck.extend(mc); all_m.update(mm)
        wc,wm=self._risk(); all_ck.extend(wc); all_m.update(wm)

        # ===== L5.5 国际金融模型检查 =====
        # 计算日收益率用于所有模型
        if len(self.c) >= 60:
            _rets = [(self.c[i]-self.c[i-1])/self.c[i-1] for i in range(1,len(self.c))]
            # 市场基准
            _mkt_closes = self.macro.get("上证",{}).get("closes",[]) or self.macro.get("沪深300",{}).get("closes",[])
            _mkt_rets = [(_mkt_closes[i]-_mkt_closes[i-1])/_mkt_closes[i-1] for i in range(1,len(_mkt_closes))] if len(_mkt_closes)>=2 else []
            if not _mkt_rets:
                _mkt_rets = _rets  # fallback: no macro data, use self as market proxy
            if _mkt_rets:
                # FF5: 3因子 + 盈利能力(RMW) + 投资风格(CMA)
                _ff = fm.fama_french_5factor(_rets, _mkt_rets)
                _beta = _ff.get('beta',1)
                _alpha = _ff.get('alpha_annual',0)
                _rmw = _ff.get('rmw_beta',0)
                _cma = _ff.get('cma_beta',0)
                if _beta > 1.5:
                    all_ck.append(("FF5 β", "WARN", f"高beta={_beta:.1f}→熊市放大器"))
                else:
                    all_ck.append(("FF5 β", "PASS", f"beta={_beta:.1f}"))
                if _alpha < -10:
                    all_ck.append(("Jensen alpha", "WARN", f"alpha={_alpha:.1f}%/年→持续跑输"))
                else:
                    all_ck.append(("Jensen alpha", "PASS", f"alpha={_alpha:+.1f}%/年"))
                if _rmw > 0.2:
                    all_ck.append(("FF5盈利(RMW)", "PASS", f"盈利能力溢价+{_rmw:.2f}"))
                elif _rmw < -0.2:
                    all_ck.append(("FF5盈利(RMW)", "WARN", f"低盈利折价{_rmw:.2f}"))
                if _cma > 0.2:
                    all_ck.append(("FF5投资(CMA)", "PASS", f"保守投资风格+{_cma:.2f}"))
                elif _cma < -0.2:
                    all_ck.append(("FF5投资(CMA)", "WARN", f"激进投资{_cma:.2f}"))
            
            # CVaR
            _cvar = fm.conditional_var(_rets)
            if _cvar.get('cvar_95') and abs(_cvar['cvar_95']) > 5:
                all_ck.append(("CVaR(95%)", "WARN", f"尾部风险{abs(_cvar['cvar_95']):.1f}%>5%"))
            else:
                all_ck.append(("CVaR(95%)", "PASS", f"{abs(_cvar.get('cvar_95',0)):.1f}%"))
            
            # Sharpe
            _si = fm.risk_adjusted_metrics(_rets, _mkt_rets)
            if _si.get('sharpe_annual',0) < -0.5:
                all_ck.append(("Sharpe比率", "WARN", f"{_si['sharpe_annual']:.2f}→风险调整差"))
            elif _si.get('sharpe_annual',0) < 0:
                all_ck.append(("Sharpe比率", "PASS", f"{_si['sharpe_annual']:.2f}(负值,关注)"))
            else:
                all_ck.append(("Sharpe比率", "PASS", f"{_si['sharpe_annual']:.2f}"))

        # ===== L5.7: Barra CNE5风险分解 =====
        try:
            import barra_cne5
            _ind = ASSETS.get(self.name, {}).get("type", "?")
            br = barra_cne5.barra_check(self.name, _rets, _mkt_rets, sym=ASSETS.get(self.name, {}).get("sym",""), industry=_ind)
            if br.get("status") == "ok" and br.get("risk") is not None:
                all_m['barra_risk'] = br['risk']
                bfull = br.get('barra_full', {})
                all_m['barra_details'] = bfull.get('details', {})
                if br.get("signal") == "WARN":
                    all_ck.append(("Barra风险", "WARN", br.get("details","高波动")))
                else:
                    all_ck.append(("Barra风险", "PASS", br.get("details","")))
        except Exception:
            pass

        wc,wm=self._flow(); all_ck.extend(wc); all_m.update(wm)
        kc,km=kl.comprehensive_kline_check(self.o,self.hh,self.ll,self.c,self.v); all_ck.extend(kc); all_m.update(km)
        hc,hm=self._holdings(); all_ck.extend(hc); all_m.update(hm)
        # 情绪周期层 (L2.5)
        vix_v = self.macro.get("VIX",{}).get("closes",[])
        vix_now = vix_v[-1] if vix_v else None
        sc,sm=sent.sentiment_check_for_engine(vix_now,self.v,self.c,self.hh,self.ll)
        all_ck.extend(sc); all_m.update(sm)
        # 周内效应
        n225_c = self.macro.get("N225",{}).get("closes",[])
        nc = (n225_c[-1]-n225_c[-2])/n225_c[-2]*100 if len(n225_c)>=2 else 0
        asset_dc=((self.c[-1]-self.c[-2])/self.c[-2]*100) if len(self.c)>=2 and self.c[-2]>0 else None
        # 周内效应所需参数
        _rs = all_m.get('rsi')
        _tr = all_m.get('trend')
        _fl = all_m.get('fl')
        _ma20 = all_m.get('ma20')
        _vs_ma20 = ((self.p-_ma20)/_ma20*100) if self.p and _ma20 else None
        _vr = all_m.get('vol_ratio')
        _ns = all_m.get('bb_pct')
        _near_spt = (_ns is not None and _ns < 0.3)  # %B < 0.3 = near lower band
        wd_ck,wd_m=we.check_for_engine(self.mkt_sent, nc, _rs, _tr, _fl, _vs_ma20, asset_dc, _vr, _near_spt)
        all_ck.extend(wd_ck); all_m.update(wd_m)
        fn=sum(1 for _,s,_ in all_ck if s=="FAIL")
        # 聪明资金否决权：北向/机构有FAIL → 总FAIL数+1(加权)
        capital_fails = sum(1 for ck_name, _, _ in all_ck 
                           if '北向' in ck_name or '机构' in ck_name and _ == 'FAIL')
        if capital_fails > 0:
            fn += 1  # 资金面FAIL → 加权倍投，更难通过
        wn=sum(1 for _,s,_ in all_ck if s=="WARN")
        pn=sum(1 for _,s,_ in all_ck if s=="PASS")

        # ===== L8: XGBoost ML非线性增强 =====
        try:
            import ml_boost
            ml_r = ml_boost.check(self.name, {
                "dist_52h": d.get('fh',0), "dist_52l": d.get('fl',30),
                "rsi": all_m.get('rsi',50), "trend": all_m.get('trend',5),
                "volatility": (all_m.get('volatility',0.3) or 0.3)*100,
                "sortino": all_m.get('sortino',0), "percentile": all_m.get('pctile',50),
                "jingqi": all_m.get('jingqi',50), "serenity": all_m.get('serenity',0),
                "policy": all_m.get('policy',5),
                "vix": vix_now or 18, "nikkei_chg": nc,
                "dxy": self.macro.get("DXY",{}).get("price",100),
                "flow_score": all_m.get('flow_score',0),
                "volume_ratio": all_m.get('vol_ratio',1),
                "boj_days": all_m.get('boj_days',14),
                "fomc_days": all_m.get('fomc_days',14),
                "macd_dead": any(cn=='MACD' and s in ('WARN','FAIL') for cn,s,_ in all_ck),
                "bb_position": all_m.get('bb_pct',0.5),
                "max_dd": d.get('dd',0.3), "sharpe": all_m.get('sharpe',0),
            })
            if ml_r.get("status")=="ok" and ml_r.get("probability") is not None:
                all_m['ml_prob'] = ml_r["probability"]
                tag = "ML(买)" if ml_r.get("signal")=="BUY" else ("ML(卖)" if ml_r.get("signal")=="AVOID" else "ML(观)")
                st = "FAIL" if ml_r.get("signal")=="AVOID" else ("PASS" if ml_r.get("signal")=="BUY" else "PASS")
                all_ck.append((tag, st, ml_r.get("reason","")))
        except Exception:
            pass

        if fn==0:
            fl=d.get('fl',20); fh=abs(d.get('fh',15))
            wp=0.55
            if fl<=5: wp+=0.10
            elif fl<=15: wp+=0.05
            pc=all_m.get('pctile')
            if pc is not None and pc<20: wp+=0.05
            wp=min(wp,0.75)
            wlr=fh/max(fl,1) if fl>0 else 2
            kr=(wp*wlr-(1-wp))/wlr if wlr>0 else 0
            kelly_multiplier = KELLY_FRAC * (1.0 - 1.0/math.sqrt(max(self.backtest_n, 2)))
            kelly = max(0, kr * kelly_multiplier)
            tr=all_m.get('trend',5)
            if tr>=8: kelly*=0.5
            elif tr>=6: kelly*=0.75
            mp=min(kelly,0.15)
        else: kelly=mp=0
        # 便宜陷阱检测 — 回测发现: 距52低<10%不是独立买点
        val_checks = [(name, s, d) for name, s, d in all_ck if name == "距52低"]
        tech_checks = [(name, s, d) for name, s, d in all_ck if name in ('趋势','MACD','RSI')]
        flow_checks = [(name, s, d) for name, s, d in all_ck if any(x in name for x in ('北向','机构','量比','资金'))]
        trap_ck = self._cheap_trap(val_checks, tech_checks, flow_checks)
        all_ck.extend(trap_ck)

        # ===== 经济周期检查 (L0: 最优先层) =====
        cycle_info = EconomicCycle.determine(self.macro)
        cycle_name = cycle_info["name"]
        cycle_fit = EconomicCycle.asset_fit(self.name, cycle_name)
        all_m['cycle_name'] = cycle_name
        all_m['cycle_fit'] = cycle_fit
        all_m['cycle_growth'] = cycle_info['growth']
        all_m['cycle_inflation'] = cycle_info['inflation']
        if cycle_fit == 0:
            # 该资产在当前周期不匹配 → 增加一个周期FAIL
            all_ck.append(("经济周期", "FAIL", f"{cycle_name}→{self.name}不匹配(fit=0)"))
        elif cycle_fit == 2:
            all_ck.append(("经济周期", "PASS", f"{cycle_name}→{self.name}强匹配✅"))

        persistent_fails = 0; temporary_fails = 0
        for ck_name, status, ck_detail in all_ck:
            if status != "FAIL": continue
            if any(x in ck_name for x in ['BOJ','FOMC','日经','周内','周末']):
                temporary_fails += 1
            else:
                persistent_fails += 1
        if capital_fails > 0: persistent_fails += 1
        weighted_fails = self._weighted_fail_count(all_ck)
        tier = "买入" if (persistent_fails==0 and temporary_fails==0) else ("回避" if persistent_fails>0 else "观察")
        if weighted_fails > 3 and tier == "观察": tier = "回避"
        elif weighted_fails > 5 and tier == "买入": tier = "观察"
        # 经济周期fit=0的资产最高只能到"观察"，不能"买入"
        if cycle_fit == 0 and tier == "买入":
            tier = "观察"
        return {"asset":self.name,"type":ASSETS.get(self.name,{}).get("type","?"),
                "region":ASSETS.get(self.name,{}).get("region","?"),
                "tier":tier,
                "score":f"{pn}/{len(all_ck)} ({persistent_fails}永/{temporary_fails}暂/{wn}警,权重{weighted_fails:.1f})",
                "checks":all_ck,"kelly":round(kelly*100,1),"max_pos":round(mp*100,1),
                "fn_persistent":persistent_fails,"fn_temporary":temporary_fails,
                "metrics":all_m,
                "data_quality":self.data.get("quality","?"),
                "data_source":self.data.get("source","?"),
                "data_fallback":self.data.get("fallback",False)}


# ===== 宏观诊断 =====
def macro_diag(mb):
    print("\n"+"="*70); print("🌍 宏观综合诊断"); print("="*70)

    # ===== 经济周期判断 (最优先输出) =====
    cycle = EconomicCycle.determine(mb)
    print(f"\n  🔄 经济周期: {cycle['emoji']} {cycle['name']}")
    print(f"     增长信号: {'↑' if cycle['growth']=='up' else '↓'} (score={cycle['growth_score']:+d})")
    print(f"     通胀信号: {'↑' if cycle['inflation']=='up' else '↓'} (score={cycle['infl_score']:+d})")
    advice = EconomicCycle.cycle_advice(cycle['name'])
    if advice.get("首选"):
        print(f"     → 周期首选: {', '.join(advice['首选'][:5])}")
    if advice.get("回避"):
        print(f"     → 周期回避: {', '.join(advice['回避'][:3])}")

    vix=mb.get("VIX",{}); vp=vix.get("price"); vc=vix.get("closes",[])
    vchg=(vc[-1]-vc[-2])/vc[-2]*100 if len(vc)>=2 else 0
    print(f"\n  VIX: {vp:.1f} ({vchg:+.1f}%) {'🔴' if vp and vp>25 else '🟢'}")
    cny=mb.get("USDCNY",{}); cp=cny.get("price"); cc=cny.get("closes",[])
    cchg=(cc[-1]-cc[-2])/cc[-2]*100 if len(cc)>=2 else 0
    print(f"  USD/CNY: {cp:.4f} ({cchg:+.2f}%) {'🟢升值' if cchg<-0.1 else '🔴贬值'}")
    dxy=mb.get("DXY",{}); print(f"  DXY: {dxy.get('price','N/A')}")
    y10=mb.get("US10Y",{}); y2=mb.get("US2Y",{})
    if y10.get("price") and y2.get("price"):
        sp=y10["price"]-y2["price"]
        print(f"  美10Y:{y10['price']:.2f}% 2Y:{y2['price']:.2f}% 利差:{sp*100:.0f}bp {Macro.yield_curve(sp)}")
    n225=mb.get("N225",{}); nc=n225.get("closes",[])
    if len(nc)>=2:
        nchg=(nc[-1]-nc[-2])/nc[-2]*100
        print(f"  日经225: {nc[-1]:.0f} ({nchg:+.2f}%) {'🔴套息警告' if nchg<-3 else ''}")
    cu=mb.get("铜",{}); au=mb.get("黄金",{})
    if cu.get("price") and au.get("price"):
        cr=cu["price"]/au["price"]
        print(f"  铜/金比: {cr:.4f} ({'🟢' if cr>0.00020 else '🟡' if cr>0.00015 else '🔴'})")
    q,a=Macro.all_weather(cycle['growth'], cycle['inflation'])
    print(f"  Dallio全天候: {q} → {', '.join(a)}")
    print(f"  🇨🇳 信用脉冲: 社融低位 → 尚需政策发力")
    print()

# ===== MAIN =====

def fetch_holdings_check(etf_name):
    """检查ETF权重股是否有短期暴涨/涨停异动"""
    holdings = ETF_HOLDINGS.get(etf_name, [])
    if not holdings:
        return [(f"权重股({etf_name})", "PASS", "无权重数据")]
    
    alerts = []
    total_weight_alert = 0
    
    for stock_name, sym, weight in holdings[:10]:
        # Use cache to avoid duplicate fetches
        if sym not in HOLDINGS_CACHE:
            try:
                url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym.replace('.SS','sh').replace('.SZ','sz')},day,,,5,qfq"
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    d = json.loads(resp.read())
                closes = [c for c in d['chart']['result'][0]['indicators']['quote'][0]['close'] if c is not None]
                meta = d['chart']['result'][0]['meta']
                price = meta.get('regularMarketPrice')
                if len(closes) >= 2:
                    day_chg = (closes[-1]-closes[-2])/closes[-2]*100
                    # check 5-day cumulative
                    if len(closes) >= 5:
                        chg5d = (closes[-1]-closes[-5])/closes[-5]*100
                    else:
                        chg5d = day_chg
                    HOLDINGS_CACHE[sym] = {
                        "price": price, "day_chg": round(day_chg,1),
                        "chg5d": round(chg5d,1), "closes": closes
                    }
                else:
                    HOLDINGS_CACHE[sym] = {"price": price, "day_chg": 0, "chg5d": 0}
            except:
                HOLDINGS_CACHE[sym] = {"price": None, "day_chg": 0, "chg5d": 0}
        
        info = HOLDINGS_CACHE.get(sym, {})
        day_chg = info.get("day_chg", 0)
        chg5d = info.get("chg5d", 0)
        
        # 预警规则：
        # 1. 单日涨>7%（接近涨停，A股科创/创业板涨停20%，主板10%）
        # 2. 5日累计涨>15%（短期过热）
        # 3. 权重>8%的股单日涨>5%即警告
        if day_chg >= 7:
            alerts.append((f"{stock_name}({weight}%)", "WARN", 
                          f"单日+{day_chg}%(涨停预警)"))
            total_weight_alert += weight
        elif day_chg >= 5 and weight >= 8:
            alerts.append((f"{stock_name}({weight}%)", "WARN",
                          f"重仓股单日+{day_chg}%"))
            total_weight_alert += weight
        elif chg5d >= 15:
            alerts.append((f"{stock_name}({weight}%)", "WARN",
                          f"5日+{chg5d}%(短期过热)"))
            total_weight_alert += weight
        elif day_chg >= 4:
            alerts.append((f"{stock_name}({weight}%)", "WARN",
                          f"单日+{day_chg}%(关注)"))
            # 小权重的不计入total
    
    if not alerts:
        return [("权重股异动", "PASS", "无异常")]
    
    # Aggregate
    if total_weight_alert >= 25:
        severity = "FAIL"
        summary = f"重仓股异动覆盖{total_weight_alert}%权重(>25%)，ETF篮子过热"
    elif total_weight_alert >= 15:
        severity = "WARN"
        summary = f"重仓股异动覆盖{total_weight_alert}%权重"
    elif total_weight_alert >= 5:
        severity = "WARN"
        summary = f"个别权重股异动({total_weight_alert}%)"
    else:
        severity = "PASS"
        summary = "权重股无异常"
    
    return [("权重股异动", severity, summary)] + alerts




if __name__=="__main__":
    target=sys.argv[1] if len(sys.argv)>1 else "all"
    print(f"\n{'='*70}")
    print(f"  量化多因子决策引擎 v3.0  |  {datetime.now():%Y-%m-%d %H:%M}")
    print(f"  框架: 经济周期→宏观→定价→技术→资金→行业→对抗验证→决策")
    print(f"{'='*70}")
    print("⏳ 抓取宏观数据...")
    macro_batch = {k: yfetch(v, "3mo") for k, v in MACRO_SYMS.items()}
    macro_diag(macro_batch)

    ov_ck_m, ov_m_m, ov_r = sent.overnight_check_for_engine(macro_batch)
    print(f"\n🌐 美股联动: {ov_r['linkage']} (纳指5日{ov_r.get('nasdaq_5d',0):+.1f}% | CNY{ov_r.get('cny_change',0):+.1f}bp)")

    print("\n📈 大盘情绪周期"); print("="*70)
    mkt_ck, mkt_m, mkt_r = sent.market_sentiment_check_for_engine(macro_batch)
    print(f"  综合评分: {mkt_r['total_score']:.0f}/100 | 阶段: Stage{mkt_r['stage']} {mkt_r['stage_name']}")
    print(f"  操作: {mkt_r['action']}")
    # 动态权重: 根据VIX+日经自适应调整各层权重
    v = macro_batch.get('VIX',{}).get('price'); n225_c = macro_batch.get('N225',{}).get('closes',[])
    nk = (n225_c[-1]-n225_c[-2])/n225_c[-2]*100 if len(n225_c)>=2 else 0
    r_info = Engine._detect_regime(macro_batch)
    print(f"  🌡️ 市场状态: {r_info['regime']} (VIX={v:.1f}, 日经{nk:+.1f}%) → FAIL权重×{r_info['power']}")
    print(f"      权重: L1事件={r_info['weights']['L1事件']}% L3估值={r_info['weights']['L3估值']}% L4技术={r_info['weights']['L4技术']}%")
    for d in mkt_r['details']:
        si = "🔴" if d['评分']>=65 else ("🟡" if d['评分']>=50 else "🟢")
        print(f"    {si} {d['指数']}({d['权重']}): {d['评分']}分")

    assets = ASSETS if target=="all" else {target: ASSETS.get(target, {"sym":f"{target}.SS","type":"?","region":"?"})}
    print("\n"+"="*70); print("📊 全资产扫描"); print("="*70)
    decisions=[]

    for name, cfg in assets.items():
        print(f"\n  [{cfg['type']}] {name}")
        d = yfetch(cfg['sym'])
        if "error" in d: print(f"    ❌ {d['error'][:80]}"); continue
        r = Engine(name, d, macro_batch, mkt_sent=mkt_r['total_score']).run()
        if mkt_r['total_score'] <= 20:
            r['checks'].append(("大盘联动","WARN",f"全市场狂热({mkt_r['total_score']:.0f})"))
        elif mkt_r['total_score'] >= 80:
            r['checks'].append(("大盘联动","PASS",f"全市场绝望({mkt_r['total_score']:.0f})→定投窗口"))
        ov_ck, ov_m, _ = sent.overnight_check_for_engine(macro_batch)
        r['checks'].extend(ov_ck)

        ti = {"买入":"✅","观察":"🟡","回避":"❌"}.get(r['tier'],"❌")
        np = r.get('fn_persistent',0); nt = r.get('fn_temporary',0)
        print(f"    {ti} {r['tier']} | {r['score']}")

        mm = r['metrics']
        # 数据质量
        quality_src = r.get('data_source','?')
        quality_info = r.get('data_quality','?')
        fallback = r.get('data_fallback', False)
        qwarn = "⚠️" if fallback else "✅"
        stars_out = quality_info.split(" ")[0] if quality_info and " " in quality_info else quality_info
        fwarn = " ⚠️降级" if fallback else ""
        print(f"    {qwarn} 数据质量: {stars_out} {quality_src}{fwarn}")
        print(f"    估值: 距高{mm.get('fh','?')}% 距低+{mm.get('fl','?')}%")
        if mm.get('rsi'): print(f"    技术: RSI{mm['rsi']} 趋势{mm.get('trend','?')}/10 {mm.get('rsis','')}")
        print(f"    行业: 景气{mm.get('score','?')}/100 纯{'N/A' if mm.get('purity')==-1 else mm.get('purity','?')}/10 {mm.get('phase','?')}")
        # 经济周期兼容度
        cyc_fit = mm.get('cycle_fit', 1)
        cyc_name = mm.get('cycle_name', '?')
        fit_emoji = {0: "❌不匹配", 1: "🟡中性", 2: "✅强匹配"}.get(cyc_fit, "?")
        print(f"    周期: {cyc_name} {fit_emoji}")
        print(f"    风险: 波{mm.get('vol','?')} DD{mm.get('dd','?')} Sort{mm.get('sortino','?')} 分位{mm.get('pctile','?')}%")
        for ck in [x for x in r['checks'] if x[1] in ('FAIL','WARN')][:6]:
            ic2 = "❌" if ck[1]=='FAIL' else "⚠️"
            tag = "🔴永久" if ck[1]=='FAIL' and any(x in ck[0] for x in ['距52','波动','分位','MACD','Sharpe','Sortino','景气']) else ("🟡暂时" if ck[1]=='FAIL' else "")
            print(f"    {ic2} {tag} {ck[0]}: {ck[2]}")
        if r['tier'] == '买入':
            print(f"    💰 Kelly:{r['kelly']}% 上限:{r['kelly']}%")
        elif r['tier'] == '观察':
            print(f"    ⏳ Kelly参考:{r['kelly']}% ({nt}暂阻)")
            print(f"    → 等BOJ/日经/周末解除后可买")
        decisions.append(r)

    # ===== 对抗验证层 (Agentic Pattern 5: Multi-Agent Debate) =====
    print(f"\n{'='*70}")
    print(f"🔬 多源异构对抗验证")
    print(f"{'='*70}")
    try:
        import adversarial_framework as af
        # 对目标资产(或top买入候选)运行对抗分析
        debate_targets = [target] if target != "all" else [d['asset'] for d in decisions if d['tier'] in ('买入','观察')][:3]
        for dt in debate_targets:
            af_result = af.analyze(dt, macro_batch)
            if 'error' not in af_result:
                af.print_report(af_result)
    except Exception as e:
        print(f"  (对抗分析跳过: {e})")

    n_buy = [d for d in decisions if d['tier']=='买入']
    n_watch = [d for d in decisions if d['tier']=='观察']
    n_avoid = [d for d in decisions if d['tier']=='回避']
    print(f"\n{'='*70}")
    print(f"🏆 {len(n_buy)}买入 / {len(n_watch)}观察 / {len(n_avoid)}回避")
    print(f"{'='*70}")
    if n_buy:
        print("✅ 建议买入:")
        for d in sorted(n_buy, key=lambda x: x.get('kelly',0), reverse=True)[:6]:
            cyc = d.get('metrics',{}).get('cycle_name','?')
            cycfit = d.get('metrics',{}).get('cycle_fit',1)
            cyc_tag = "✅" if cycfit==2 else ("⚠️" if cycfit==0 else "")
            print(f"  {d['asset']:12s} Kelly:{d['kelly']:5.1f}% {cyc}{cyc_tag}")
    if n_watch:
        print("🟡 观察区:")
        for d in n_watch:
            rsn = [ck[0] for ck in d['checks'] if ck[1]=='FAIL'][:3]
            cyc = d.get('metrics',{}).get('cycle_name','?')
            cycfit = d.get('metrics',{}).get('cycle_fit',1)
            cyc_tag = " ⚠️周期不匹配" if cycfit==0 else ""
            print(f"  {d['asset']:12s} {cyc}{cyc_tag} → 阻塞:{', '.join(rsn)}")
    if n_avoid:
        print("❌ 回避:")
        for d in n_avoid:
            rsn = [ck[0] for ck in d['checks'] if ck[1]=='FAIL' and any(x in ck[0] for x in ['距52','波动','分位','MACD','Sharpe','Sortino','景气','经济周期'])][:3]
            print(f"  {d['asset']:12s} → {', '.join(rsn) or '质量/估值不达标'}")
    print(f"\n⚠️ 本引擎为量化辅助，不构成投资建议。")
