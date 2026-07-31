#!/usr/bin/env python3
"""
确定性投资验证器 v1.0
=======================
纯规则引擎，不调用任何LLM。
零幻觉、零温度、零随机性。
同一输入永远产生同一输出。

职责：
  1. 校验数据完整性
  2. 验证引擎规则是否正确执行
  3. 检测绕过语言（"但是""硬逻辑""我觉得"）
  4. Kelly公式复核
  5. 最终裁决：通过 / 拒绝

调用方式：
  python3 scripts/deterministic_validator.py <target> [--strict]
  
  从 ~/.hermes/macro_data/ 读取当日缓存数据
  输出 JSON + 人类可读裁决书
"""

import json, os, re, sys
from datetime import datetime, timedelta

HERMES_HOME = os.path.expanduser("~/.hermes")
MACRO_DIR = os.path.join(HERMES_HOME, "macro_data")
today = datetime.now().strftime("%Y%m%d")


# ============================================================
# 一、硬编码规则库（这些是铁律，不可参数化）
# ============================================================

class IronRules:
    """铁律——修改这些需要人工审核"""
    
    # 禁止买入的绝对条件
    NO_BUY_CONDITIONS = {
        "日经暴跌": {
            "check": lambda data: data.get("nikkei_day_chg", 0) < -5,
            "msg": "日经单日跌幅>{:.1f}%→紧急制动，所有资产禁止买入",
            "level": "FATAL",
        },
        "日经连续暴跌": {
            "check": lambda data: data.get("nikkei_5d_chg", 0) < -12,
            "msg": "日经5日累计跌幅>{:.1f}%→系统性风险",
            "level": "FATAL",
        },
        "距52低过远": {
            "check": lambda data: data.get("from_52low", 0) > 30,
            "msg": "距52周低+{:.1f}%>30%→估值偏贵",
            "level": "FAIL_ASSET",
        },
        "波动率爆炸": {
            "check": lambda data: data.get("volatility", 0) > 50,
            "msg": "年化波动率{:.1f}%>50%→不适合定投",
            "level": "FAIL_ASSET",
        },
        "周期过热": {
            "check": lambda data: data.get("cycle_pct", 0) > 80,
            "msg": "周期分位{:.1f}%>80%→处于高位",
            "level": "FAIL_ASSET",
        },
        "权重股涨停": {
            "check": lambda data: data.get("holdings_alert_pct", 0) > 25,
            "msg": "权重股异动覆盖{:.1f}%>25%→追高风险",
            "level": "FAIL_ASSET",
        },
    }
    
    # 周四陷阱
    THURSDAY_RULES = {
        "rsi_max": 50,        # RSI>50 → 周四不追
        "trend_max": 4,       # 趋势评分≥5 → 周四不追
        "ma20_rule": "价格>MA20→周四常为周内高点",
    }
    
    # 周五破例条件
    FRIDAY_EXCEPTIONS = [
        ("情绪≥85", lambda d: d.get("market_sentiment", 50) >= 85),
        ("暴跌≥5%", lambda d: d.get("asset_day_chg", 0) <= -5),
        ("跌≥3%+恐慌", lambda d: d.get("asset_day_chg", 0) <= -3 and d.get("market_sentiment", 50) >= 55),
        ("跌≥2%+触支撑", lambda d: d.get("asset_day_chg", 0) <= -2 and d.get("near_support", False)),
    ]
    
    # BOJ/FOMC 窗口
    EVENT_WINDOWS = {
        "BOJ_7_30": datetime(2026, 7, 30),
        "FOMC_7_30": datetime(2026, 7, 30),
    }
    
    # Kelly 参数
    KELLY_PARAMS = {
        "max_leverage": 0.25,  # 最大杠杆（25%）
        "default_p": 0.55,     # 默认胜率
        "default_b": 1.5,      # 默认赔率
    }
    
    # 禁词表 — 出现在分析中的词=自动拒绝
    FORBIDDEN_PHRASES = [
        # 绕过语言（创新药教训）
        "硬逻辑", "我觉得", "感觉会涨", "大概率涨",
        "无脑买入", "闭眼买", "肯定的", "绝对",
        "不会亏", "稳赚", "ALL IN", "梭哈", "满仓", "加杠杆",
        # 利弗莫尔禁语
        "预测涨幅", "目标价", "一定能",
        # 马克斯禁语——周期理论最危险的五个字
        "这次不一样",
        # 邓普顿禁语
        "这次肯定能涨", "不会跌了", "永远上涨",
    ]
    
    # 利弗莫尔止损规则
    LIVERMORE_RULES = {
        "stop_loss_pct": -7,      # 单笔亏损>7%自动限仓
        "trailing_stop": -5,       # 回撤>5%从高点减半
        "max_consecutive_losses": 3, # 连亏3笔自动空仓一天
    }
    
    # 绕过语言 — 出现这些=标黄
    BYPASS_PHRASES = [
        "但是", "不过", "然而有个硬逻辑",
        "框架说不行但", "引擎FAIL但",
    ]


# ============================================================
# 二、数据校验
# ============================================================

class DataValidator:
    """校验数据完整性——缺数据=拒绝分析"""
    
    REQUIRED_FIELDS = {
        "price": "现价",
        "52H": "52周高",
        "52L": "52周低",
        "closes": "收盘价序列",
        "volumes": "成交量序列",
    }
    
    @staticmethod
    def check(asset_data):
        errors = []
        for field, label in DataValidator.REQUIRED_FIELDS.items():
            val = asset_data.get(field)
            if val is None or (isinstance(val, list) and len(val) < 5):
                errors.append(f"缺失: {label}({field})")
        
        # 交叉验证：52H必须>price>52L
        p, h, l = asset_data.get("price"), asset_data.get("52H"), asset_data.get("52L")
        if all(x is not None for x in [p, h, l]):
            if h < l:
                errors.append(f"数据异常: 52H({h}) < 52L({l})")
            if p > h * 1.01:
                errors.append(f"数据异常: 现价({p}) > 52H({h}) +1%")
            if p < l * 0.99:
                errors.append(f"数据异常: 现价({p}) < 52L({l}) -1%")
        
        # 交叉验证：最新close = price（允许0.5%误差）
        closes = asset_data.get("closes", [])
        if closes and p:
            latest = closes[-1]
            if abs(latest - p) / p > 0.005:
                errors.append(f"价格不符: 现价{p} vs 收盘{latest} (差{abs(latest-p)/p*100:.1f}%)")
        
        return {"valid": len(errors) == 0, "errors": errors}
    
    @staticmethod
    def check_macro(macro_data):
        """校验宏观数据"""
        errors = []
        required = ["VIX", "N225", "USDCNY", "DXY"]
        for key in required:
            if key not in macro_data or not macro_data[key].get("closes"):
                errors.append(f"缺失宏观指标: {key}")
        
        # VIX 合理性
        vix_p = macro_data.get("VIX", {}).get("price")
        if vix_p and (vix_p < 8 or vix_p > 80):
            errors.append(f"VIX异常值: {vix_p}")
        
        return {"valid": len(errors) == 0, "errors": errors}


# ============================================================
# 三、规则执行验证
# ============================================================

class RuleValidator:
    """验证引擎的规则是否正确执行"""
    
    @staticmethod
    def check_engine_consistency(engine_output, asset_data, macro_data):
        """核心：检查引擎输出与实际数据是否一致"""
        violations = []
        
        # 从引擎输出提取关键指标
        p = asset_data.get("price")
        h = asset_data.get("52H")
        l = asset_data.get("52L")
        if p and l:
            from_low = round((p - l) / l * 100, 1)
            if from_low > 30:
                violations.append(f"距52低+{from_low}%>30%→应FAIL，检查引擎是否正确拒绝")
        
        # 检查日经
        n225_c = macro_data.get("N225", {}).get("closes", [])
        if len(n225_c) >= 2:
            nk_chg = (n225_c[-1] - n225_c[-2]) / n225_c[-2] * 100
            if nk_chg < -5:
                violations.append(f"日经{nk_chg:.1f}%<5%→应触发紧急制动，检查引擎是否FAIL")
        
        # 检查BOJ/FOMC窗口
        now = datetime.now()
        for event_name, event_date in IronRules.EVENT_WINDOWS.items():
            days_left = (event_date - now).days
            if 0 < days_left <= 7:
                violations.append(f"{event_name}还有{days_left}天→宽基指数应禁止买入")
        
        # 检查周四
        if now.weekday() == 3:
            violations.append("今天是周四→应检查是否触发周四陷阱")
        
        # 检查周五
        if now.weekday() == 4:
            violations.append("今天是周五→应检查周五破例条件")
        
        return {"valid": len(violations) == 0, "violations": violations}
    
    @staticmethod
    def check_analysis_text(analysis_text):
        """
        检查分析文本中的禁词和绕过语言
        
        返回: {clean: bool, forbidden: [...], bypass: [...]}
        """
        forbidden = []
        bypass = []
        
        for phrase in IronRules.FORBIDDEN_PHRASES:
            if phrase in analysis_text:
                forbidden.append(phrase)
        
        for phrase in IronRules.BYPASS_PHRASES:
            if phrase in analysis_text:
                bypass.append(phrase)
        
        return {
            "clean": len(forbidden) == 0,
            "forbidden": forbidden,
            "bypass": bypass,
            "score": max(0, 100 - len(forbidden) * 30 - len(bypass) * 10),
        }
    
    @staticmethod
    def validate_kelly(kelly_pct, from_52low, trend_score, volatility, sortino):
        """
        Kelly公式验证：检查推荐仓位是否在合理范围
        
        Kelly f* = p - (1-p)/b
        p = 胜率(基于分位推断)
        b = 赔率(基于距52高推断)
        """
        if from_52low is None:
            return {"valid": False, "reason": "缺数据无法验证Kelly"}
        
        # 从分位推断胜率和赔率
        pct = from_52low / 100  # 转换成小数
        p_est = 0.65 - pct  # 越低越便宜，胜率越高
        p_est = max(0.40, min(0.75, p_est))
        
        # 赔率 = (52H - price) / (price - 52L) —— 简化
        b_est = 2.5 - pct * 2
        b_est = max(0.5, min(4.0, b_est))
        
        # Kelly 公式
        kelly_raw = p_est - (1 - p_est) / b_est
        kelly_raw = max(0, min(IronRules.KELLY_PARAMS["max_leverage"], kelly_raw))
        kelly_pct_expected = round(kelly_raw * 100, 1)
        
        # 额外扣分：高波-30%，负Sortino-20%
        if volatility and volatility > 40:
            kelly_pct_expected *= 0.7
        if sortino and sortino < 0:
            kelly_pct_expected *= 0.8
        
        kelly_pct_expected = round(kelly_pct_expected, 1)
        
        # 验证引擎Kelly是否在合理区间
        if kelly_pct is not None:
            deviation = abs(kelly_pct - kelly_pct_expected)
            if deviation > 10:
                return {
                    "valid": False,
                    "engine_kelly": kelly_pct,
                    "expected_kelly": kelly_pct_expected,
                    "deviation": deviation,
                    "reason": f"Kelly偏差{deviation:.1f}%>10%→可能计算有误"
                }
        
        return {
            "valid": True,
            "engine_kelly": kelly_pct,
            "expected_kelly": kelly_pct_expected,
            "method": f"p={p_est:.2f} b={b_est:.2f} f*={kelly_raw*100:.1f}%"
        }


# ============================================================
# 四、综合裁决
# ============================================================

class DeterministicValidator:
    """主裁决器"""
    
    def __init__(self, target, strict=False):
        self.target = target
        self.strict = strict
        self.verdict = {
            "target": target,
            "timestamp": datetime.now().isoformat(),
            "stages": {},
            "final": "PENDING",
            "score": 100,
            "penalties": [],
        }
    
    def load_data(self):
        """加载当日缓存数据——自动找最新文件"""
        import glob
        
        self.data = {}
        
        # 找最新引擎扫描文件 (scan_{today}_*.txt)
        scan_pattern = os.path.join(MACRO_DIR, f"scan_{today}_*.txt")
        scan_files = sorted(glob.glob(scan_pattern))
        if scan_files:
            with open(scan_files[-1]) as f:
                self.data["quant_scan"] = f.read()
        
        # 找最新新闻文件
        news_pattern = os.path.join(MACRO_DIR, f"news_{today}_*.txt")
        news_files = sorted(glob.glob(news_pattern))
        wallstreetcn = []
        if news_files:
            with open(news_files[-1]) as f:
                news_text = f.read()
                wallstreetcn = [l for l in news_text.split('\n') if l.strip()]
            self.data["wallstreetcn_headlines"] = wallstreetcn
        
        # 每日简报
        brief_path = os.path.join(MACRO_DIR, f"daily_brief_{today}.json")
        if os.path.exists(brief_path):
            try:
                with open(brief_path) as f:
                    brief = json.load(f)
                self.data["macro_raw"] = json.dumps(brief, ensure_ascii=False, indent=2)
            except (json.JSONDecodeError, ValueError):
                # 不是JSON格式，直接当文本读
                with open(brief_path) as f:
                    self.data["macro_raw"] = f.read()
        else:
            self.data["macro_raw"] = self.data.get("quant_scan", "")
        
        # 加载 R1/Qwen 分析（如果存在）
        r1_pattern = os.path.join(MACRO_DIR, f"r1_analysis_{today}_*.txt")
        r1_files = sorted(glob.glob(r1_pattern))
        if r1_files:
            with open(r1_files[-1]) as f:
                self.data["r1_analysis"] = f.read()
        
        qwen_pattern = os.path.join(MACRO_DIR, f"qwen_analysis_{today}_*.txt")
        qwen_files = sorted(glob.glob(qwen_pattern))
        if qwen_files:
            with open(qwen_files[-1]) as f:
                self.data["qwen_analysis"] = f.read()
    
    def run(self):
        """运行全部验证"""
        print(f"\n{'='*60}")
        print(f"  确定性验证器 v1.0")
        print(f"  目标: {self.target}  |  严格模式: {'ON' if self.strict else 'OFF'}")
        print(f"{'='*60}")
        
        self.load_data()
        
        # Stage 1: 数据完整性
        print(f"\n🔍 Stage 1/5: 数据完整性校验")
        data_ok = self._stage_data()
        self.verdict["stages"]["data"] = data_ok
        
        # Stage 2: 铁律检查
        print(f"\n🔍 Stage 2/5: 铁律检查")
        rules_ok = self._stage_rules()
        self.verdict["stages"]["rules"] = rules_ok
        
        # Stage 3: 引擎一致性
        print(f"\n🔍 Stage 3/5: 引擎一致性")
        eng_ok = self._stage_engine()
        self.verdict["stages"]["engine"] = eng_ok
        
        # Stage 4: Kelly验证
        print(f"\n🔍 Stage 4/5: Kelly公式验证")
        kelly_ok = self._stage_kelly()
        self.verdict["stages"]["kelly"] = kelly_ok
        
        # Stage 5: 文本禁词
        print(f"\n🔍 Stage 5/5: 文本内容审计")
        text_ok = self._stage_text()
        self.verdict["stages"]["text"] = text_ok
        
        # 最终裁决
        all_ok = all(s.get("valid", False) for s in self.verdict["stages"].values())
        self.verdict["final"] = "✅ 通过" if all_ok else "❌ 拒绝"
        
        if not all_ok:
            failures = [k for k, v in self.verdict["stages"].items() if not v.get("valid")]
            self.verdict["final"] += f" — {', '.join(failures)}未通过"
        
        print(f"\n{'='*60}")
        print(f"  🏛️ 最终裁决: {self.verdict['final']}")
        print(f"  📊 综合评分: {self.verdict['score']}/100")
        print(f"{'='*60}")
        
        return self.verdict
    
    def _stage_data(self):
        errors = []
        scans = self.data.get("quant_scan", "")
        
        # 有数据吗
        if not scans or scans == "EMPTY" or len(scans) < 100:
            errors.append("引擎扫描数据为空")
        
        # 华尔街见闻有吗
        wscn = self.data.get("wallstreetcn_headlines", [])
        if not wscn:
            errors.append("缺少华尔街见闻快讯")
        else:
            print(f"  ✅ 华尔街见闻: {len(wscn)}条快讯")
        
        # 宏观数据
        macro = self.data.get("macro_raw", "")
        if not macro or len(macro) < 200:
            errors.append("宏观数据不足")
        else:
            print(f"  ✅ 宏观数据: {len(macro)}字符")
        
        valid = len(errors) == 0
        self.verdict["score"] -= len(errors) * 20
        if errors:
            for e in errors: print(f"  ❌ {e}")
            self.verdict["penalties"].extend(errors)
        
        return {"valid": valid, "errors": errors}
    
    def _stage_rules(self):
        violations = []
        
        # 提取引擎输出中的关键数据
        scans = self.data.get("quant_scan", "")
        
        # 检查日经
        if "日经" in scans and "-4" in scans:
            self.verdict["penalties"].append("日经仍在下跌→系统风险未解除")
        
        # 检查BOJ
        now = datetime.now()
        boj = IronRules.EVENT_WINDOWS["BOJ_7_30"]
        days_to_boj = (boj - now).days
        if 0 < days_to_boj <= 14:
            print(f"  ⚠️ BOJ {days_to_boj}天后 — 宽基应禁止")
            if days_to_boj <= 7:
                violations.append(f"BOJ {days_to_boj}天后(≤7天)→宽基必须FAIL")
        
        # 利弗莫尔止损规则：检查目标资产是否已触发止损
        target_data = self.data.get(f"scan_{self.target}", "")
        if "距高" in target_data:
            # 尝试提取跌幅数据
            import re
            from_low_match = re.search(r'距低\+?(\d+\.?\d*)%', target_data)
            if from_low_match:
                from_low = float(from_low_match.group(1))
                if from_low > 20:
                    violations.append(f"利弗莫尔止损: 距52低+{from_low}%，单笔潜在回撤>7%，应限仓")
        
        # 检查周四/周五
        wd = now.weekday()
        day_name = {0:"周一",1:"周二",2:"周三",3:"周四",4:"周五",5:"周六",6:"周日"}[wd]
        print(f"  📅 今天是{day_name}")
        if wd == 3:
            violations.append("周四→必须检查周四陷阱")
        if wd == 4:
            print(f"  ⚠️ 周五→需验证破例条件")
        
        valid = len(violations) == 0
        self.verdict["score"] -= len(violations) * 25
        if valid:
            print(f"  ✅ 铁律检查通过")
        
        return {"valid": valid, "violations": violations}
    
    def _stage_engine(self):
        """检查引擎输出中是否存在FAIL被绕过"""
        issues = []
        scans = self.data.get("quant_scan", "")
        
        # 检查 全资产扫描结果
        if "0可买" in scans and "1禁止" not in scans and "0禁止" not in scans:
            pass  # 正常
        
        # 检查特定资产
        target_scan = self.data.get(f"scan_{self.target}", "")
        if "FAIL" in target_scan and "禁止买入" not in target_scan:
            issues.append(f"{self.target}引擎FAIL但分析未说禁止→可能绕过")
        
        valid = len(issues) == 0
        self.verdict["score"] -= len(issues) * 30
        if valid:
            print(f"  ✅ 引擎一致性检查通过")
        else:
            for i in issues: print(f"  ❌ {i}")
        
        return {"valid": valid, "issues": issues}
    
    def _stage_kelly(self):
        """Kelly公式交叉验证"""
        target_scan = self.data.get(f"scan_{self.target}", "")
        
        # 提取Kelly
        kelly_match = re.search(r'Kelly:(\d+\.?\d*)%', target_scan)
        if not kelly_match:
            print(f"  ⚠️ 未找到Kelly输出（可能已缓存或引擎未跑）")
            return {"valid": True, "note": "跳过(无Kelly数据)"}
        
        kelly_pct = float(kelly_match.group(1))
        
        # 提取估值数据
        from_low_match = re.search(r'距低\+?(\d+\.?\d*)%', target_scan)
        from_low = float(from_low_match.group(1)) if from_low_match else 20
        
        # 验证
        result = RuleValidator.validate_kelly(kelly_pct, from_low, None, None, None)
        
        if result["valid"]:
            print(f"  ✅ Kelly {kelly_pct}% 合理 (预期{result.get('expected_kelly','?')}% | {result.get('method','')})")
        else:
            print(f"  ❌ {result['reason']}")
            self.verdict["penalties"].append(result["reason"])
            self.verdict["score"] -= 15
        
        return result
    
    def _stage_text(self):
        """审计分析文本"""
        # 读取最新R1/Qwen输出（如果存在）
        r1_path = os.path.join(MACRO_DIR, f"r1_analysis_{self.target}_{today}_*.txt")
        audits = []
        
        # 从引擎输出审计
        scans = self.data.get("quant_scan", "")
        r = RuleValidator.check_analysis_text(scans[:5000])
        
        if r["forbidden"]:
            print(f"  ❌ 禁词: {r['forbidden']}")
            self.verdict["score"] -= len(r["forbidden"]) * 30
            self.verdict["penalties"].append(f"禁词: {r['forbidden']}")
        
        if r["bypass"]:
            print(f"  ⚠️ 绕过语言: {r['bypass']}")
            self.verdict["score"] -= len(r["bypass"]) * 10
            self.verdict["penalties"].append(f"绕过: {r['bypass']}")
        
        valid = r["clean"]
        if valid:
            print(f"  ✅ 文本审计通过 (评分:{r['score']})")
        
        return {"valid": valid, "score": r["score"], "forbidden": r.get("forbidden", []), "bypass": r.get("bypass", [])}


# ============================================================
# Main
# ============================================================
if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "全资产"
    strict = "--strict" in sys.argv
    
    validator = DeterministicValidator(target, strict=strict)
    verdict = validator.run()
    
    # 返回码：拒绝=非0
    if "拒绝" in verdict["final"]:
        sys.exit(1)
