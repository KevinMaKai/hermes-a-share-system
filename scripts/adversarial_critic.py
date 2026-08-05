#!/usr/bin/env python3
"""
对抗性审查引擎 (Adversarial Critic Engine) v1.0
=================================================
Pattern 7: Cross-Model Adversarial Critique + ICL

工作原理:
  1. 主模型(如GLM)输出投资分析结果
  2. 本引擎用不同模型(DeepSeek)做零上下文独立审查
  3. 输出结构化批评: 偏差/遗漏/逻辑错误/风险盲点
  4. 批评提炼为"教训",写入ICL文件
  5. 下次分析时自动注入历史教训(In-Context Learning)

设计原则:
  - 审查者与被审查者模型不同(GLM↔DeepSeek交叉)
  - 审查者无上下文(只看分析结果,不看对话历史)
  - 批评必须具体、可操作、可验证
  - ICL教训自动去重+限长(防止膨胀)

使用:
  from adversarial_critic import CriticEngine
  critic = CriticEngine()
  review = critic.review(analysis_text, asset_name="半导体设备")
  
CLI:
  python3 adversarial_critic.py "分析文本" --asset 半导体设备
"""

import json, os, sys, time, hashlib
import urllib.request
from datetime import datetime
from collections import OrderedDict

# ===== 配置 =====
HERMES_HOME = os.path.expanduser("~/.hermes")
ICL_FILE = os.path.join(HERMES_HOME, "macro_data", "icl_lessons.json")
os.makedirs(os.path.dirname(ICL_FILE), exist_ok=True)

# 确保ICL文件存在
if not os.path.exists(ICL_FILE):
    with open(ICL_FILE, "w") as f:
        json.dump({"lessons": [], "version": "1.0", "total_reviews": 0}, f, ensure_ascii=False, indent=2)

# 当前主模型→审查模型映射 (交叉审查)
MODEL_CROSS = {
    "glm": {"provider": "deepseek", "model": "deepseek-v4-flash", "name": "DeepSeek-V4"},
    "deepseek": {"provider": "zai", "model": "glm-5.1", "name": "GLM-5.1"},
    "zai": {"provider": "deepseek", "model": "deepseek-v4-flash", "name": "DeepSeek-V4"},
}


class CriticEngine:
    """对抗性审查引擎"""
    
    def __init__(self, current_model="glm", verbose=False):
        self.verbose = verbose
        self.current_model = current_model.lower()
        # 选择交叉审查模型
        for key in MODEL_CROSS:
            if key in self.current_model:
                self.critic_config = MODEL_CROSS[key]
                break
        else:
            self.critic_config = MODEL_CROSS["glm"]  # 默认用DeepSeek审查
        
        # 加载API key
        self.api_key = os.environ.get("DEEPSEEK_API_KEY", "")
        if not self.api_key:
            # 从.env加载
            env_path = os.path.join(HERMES_HOME, ".env")
            if os.path.exists(env_path):
                with open(env_path) as f:
                    for line in f:
                        if line.startswith("DEEPSEEK_API_KEY="):
                            self.api_key = line.split("=", 1)[1].strip().strip('"').strip("'")
                            break
        self.base_url = "https://api.deepseek.com/anthropic"
    
    def _extract_json(self, text):
        """
        从文本中提取JSON — 三级容错:
        1. 括号匹配提取最大JSON块
        2. 截断JSON自动修复(补全缺失的右括号/引号/逗号)
        3. 修复失败则降级保留原始文本
        """
        import re
        
        # --- 第1步: 括号匹配找JSON边界 ---
        # 找第一个 {
        start = text.find("{")
        if start == -1:
            return self._fallback_review(text)
        
        depth = 0
        in_string = False
        escape = False
        end = -1
        
        for i in range(start, len(text)):
            ch = text[i]
            if escape:
                escape = False
                continue
            if ch == "\\" and in_string:
                escape = True
                continue
            if ch == '"' and not escape:
                in_string = not in_string
                continue
            if in_string:
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        
        if end == -1:
            # JSON被截断了 — 没有匹配的右括号
            # 尝试修复: 取从start到文本末尾,逐步补全
            json_str = text[start:].strip()
        else:
            json_str = text[start:end+1]
        
        # --- 第2步: 尝试直接解析 ---
        try:
            return json.loads(json_str)
        except json.JSONDecodeError:
            pass
        
        # --- 第3步: 清理常见格式问题后重试 ---
        # 去尾部多余逗号
        cleaned = re.sub(r',\s*([}\]])', r'\1', json_str)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass
        
        # --- 第4步: 截断修复 — 补全缺失的括号 ---
        if end == -1:
            # 统计未闭合的括号
            opens_braces = json_str.count("{") - json_str.count("}")
            opens_brackets = json_str.count("[") - json_str.count("]")
            
            # 先尝试闭合字符串
            fixed = json_str.strip()
            # 如果在字符串中间被截断,补一个引号
            # 统计未转义的引号数
            quote_count = 0
            i = 0
            while i < len(fixed):
                if fixed[i] == "\\":
                    i += 2
                    continue
                if fixed[i] == '"':
                    quote_count += 1
                i += 1
            if quote_count % 2 == 1:
                fixed += '"'
            
            # 补逗号(如果最后一个非空白字符不是,或{或[)
            fixed_stripped = fixed.rstrip()
            if fixed_stripped and fixed_stripped[-1] not in ",{[:\"":
                fixed += ","
            
            # 闭合括号
            fixed += "]" * max(0, opens_brackets) + "}" * max(0, opens_braces)
            
            # 清理多余的逗号
            fixed = re.sub(r',\s*([}\]])', r'\1', fixed)
            
            try:
                return json.loads(fixed)
            except json.JSONDecodeError:
                # 最后尝试: 逐个补全
                for attempt in range(3):
                    try:
                        return json.loads(fixed)
                    except json.JSONDecodeError as e:
                        pos = e.pos if hasattr(e, 'pos') else 0
                        err_msg = str(e)
                        if "Expecting" in err_msg and "delimiter" in err_msg:
                            # 在错误位置插入逗号
                            fixed = fixed[:pos] + "," + fixed[pos:]
                        elif "Expecting" in err_msg and "value" in err_msg:
                            # 可能是键没有值,删除这个键
                            pass
                        elif "Unqualified" in err_msg or "control" in err_msg:
                            # 控制字符问题
                            fixed = re.sub(r'[\x00-\x1f]', ' ', fixed)
                        else:
                            break
            
            # 修复失败 — 至少提取已解析的部分
            return self._partial_review(text, json_str)
        
        return self._fallback_review(text)
    
    def _partial_review(self, text, json_str):
        """从截断的JSON中尽力提取已有内容"""
        import re
        # 尝试提取每条criticism的point字段
        criticisms = []
        for m in re.finditer(r'"type"\s*:\s*"([^"]*)".*?"point"\s*:\s*"([^"]*)"', json_str, re.DOTALL):
            criticisms.append({"type": m.group(1), "severity": "中", "point": m.group(2)[:200]})
        
        # 尝试提取quality
        quality = "?"
        qm = re.search(r'"overall_quality"\s*:\s*"([^"]*)"', json_str)
        if qm:
            quality = qm.group(1)
        
        # 尝试提取lessons
        lessons = []
        for m in re.finditer(r'"category"\s*:\s*"([^"]*)".*?"lesson"\s*:\s*"([^"]*)"', json_str, re.DOTALL):
            lessons.append({"category": m.group(1), "lesson": m.group(2)})
        
        if criticisms or quality != "?" or lessons:
            return {
                "criticisms": criticisms or [{"type": "解析部分失败", "severity": "低", "point": text[:200]}],
                "overall_quality": quality,
                "lessons": lessons,
            }
        
        return self._fallback_review(text)
    
    @staticmethod
    def _fallback_review(text):
        """降级: 无法解析JSON时保留原始文本"""
        return {
            "criticisms": [{"type": "解析失败", "severity": "低", "point": text[:300]}],
            "overall_quality": "?",
            "lessons": [],
        }
    
    def _load_icl(self):
        """加载历史教训"""
        try:
            with open(ICL_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return {"lessons": [], "version": "1.0", "total_reviews": 0}
    
    def _save_icl(self, icl):
        """保存教训"""
        with open(ICL_FILE, "w", encoding="utf-8") as f:
            json.dump(icl, f, ensure_ascii=False, indent=2)
    
    def _format_icl_prompt(self):
        """将历史教训格式化为prompt注入"""
        icl = self._load_icl()
        lessons = icl.get("lessons", [])
        if not lessons:
            return ""
        
        # 按重要性排序,取最近的5条
        recent = lessons[-5:] if len(lessons) > 5 else lessons
        lines = ["⚠️ 历史审查教训(从过去的错误中学习,避免重复):"]
        for i, lesson in enumerate(recent, 1):
            lines.append(f"  {i}. [{lesson.get('category', '通用')}] {lesson.get('lesson', '')}")
        return "\n".join(lines) + "\n\n"
    
    def review(self, analysis_text, asset_name="资产", context=None):
        """
        对分析结果进行对抗性审查
        
        参数:
          analysis_text: 主模型输出的分析文本
          asset_name: 资产名称
          context: 额外上下文(可选,如持仓信息)
        
        返回:
          {
            "criticisms": [{"type": "...", "severity": "...", "point": "..."}],
            "overall_quality": "A/B/C/D",
            "lessons": [{"category": "...", "lesson": "..."}],
            "raw_response": "..."
          }
        """
        icl_prompt = self._format_icl_prompt()
        
        system_prompt = """你是投资分析审查者。只输出纯JSON,不要markdown,不要多余文字。
JSON格式: {"criticisms":[{"type":"类型","severity":"高/中/低","point":"具体问题"}],"overall_quality":"A或B或C或D","lessons":[{"category":"类别","lesson":"一句话教训"}]}
审查维度: 事实准确性,逻辑一致性,完整性,偏见,可操作性,风险盲点。
只挑毛病,不要说好的方面。criticisms最多5条,lessons最多3条。"""
        
        user_prompt = f"""请审查以下关于「{asset_name}」的投资分析:

---
{analysis_text[:4000]}
---

{f'额外上下文: {context}' if context else ''}

找出所有问题。不要客气,不要说好的方面,只挑毛病。"""
        
        if self.verbose:
            print(f"🔍 审查模型: {self.critic_config['name']} (交叉审查{self.current_model})")
        
        # 调用API
        try:
            payload = {
                "model": self.critic_config["model"],
                "max_tokens": 4000,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
            req = urllib.request.Request(
                f"{self.base_url}/v1/messages",
                data=json.dumps(payload).encode(),
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.loads(resp.read())
            
            # 解析响应
            text = ""
            for block in result.get("content", []):
                if block.get("type") == "text":
                    text += block.get("text", "")
            
            # 清理可能的markdown包裹和转义
            text = text.strip()
            # 去掉外层引号转义 (有些API返回 \"...\" 包裹)
            if text.startswith('"') and text.endswith('"'):
                try:
                    text = json.loads(text)  # 解除字符串转义
                except:
                    pass
            if text.startswith("```"):
                lines = text.split("\n")
                text = "\n".join(lines[1:])
            if text.rstrip().endswith("```"):
                text = text.rstrip()[:-3].rstrip()
            text = text.strip()
            
            try:
                review = json.loads(text)
            except json.JSONDecodeError:
                # 用括号匹配提取完整JSON (替代弱正则)
                review = self._extract_json(text)
            
            review["raw_response"] = text[:500]
            review["critic_model"] = self.critic_config["name"]
            review["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            
            # 沉淀教训到ICL
            self._update_icl(review, asset_name)
            
            return review
            
        except Exception as e:
            return {
                "criticisms": [{"type": "审查失败", "severity": "高", "point": f"API调用失败: {e}"}],
                "overall_quality": "?",
                "lessons": [],
                "error": str(e),
            }
    
    def _update_icl(self, review, asset_name):
        """将新教训沉淀到ICL文件"""
        icl = self._load_icl()
        
        new_lessons = review.get("lessons", [])
        quality = review.get("overall_quality", "?")
        
        for lesson in new_lessons:
            lesson_text = lesson.get("lesson", "")
            if not lesson_text:
                continue
            
            # 去重: 检查是否已有类似教训
            existing_texts = [l.get("lesson", "") for l in icl["lessons"]]
            if any(self._similarity(lesson_text, existing) > 0.7 for existing in existing_texts):
                continue
            
            icl["lessons"].append({
                "category": lesson.get("category", "通用"),
                "lesson": lesson_text,
                "asset": asset_name,
                "quality_grade": quality,
                "date": datetime.now().strftime("%Y-%m-%d"),
            })
        
        # 限制ICL长度(保留最近30条)
        if len(icl["lessons"]) > 30:
            icl["lessons"] = icl["lessons"][-30:]
        
        icl["total_reviews"] = icl.get("total_reviews", 0) + 1
        self._save_icl(icl)
    
    @staticmethod
    def _similarity(a, b):
        """简单的文本相似度(Jaccard)"""
        wa = set(a)
        wb = set(b)
        if not wa or not wb:
            return 0
        return len(wa & wb) / len(wa | wb)
    
    def get_icl_summary(self):
        """获取当前ICL教训摘要"""
        icl = self._load_icl()
        lessons = icl.get("lessons", [])
        if not lessons:
            return "无历史教训"
        
        lines = [f"📚 ICL教训库 ({len(lessons)}条, {icl.get('total_reviews', 0)}次审查):"]
        # 按类别分组
        cats = OrderedDict()
        for l in lessons:
            cat = l.get("category", "通用")
            if cat not in cats:
                cats[cat] = []
            cats[cat].append(l)
        
        for cat, items in cats.items():
            lines.append(f"\n  [{cat}] ({len(items)}条)")
            for item in items[-3:]:  # 每类最近3条
                lines.append(f"    • {item['lesson']}")
        
        return "\n".join(lines)


def print_review(review, asset_name=""):
    """格式化打印审查结果"""
    print(f"\n{'='*70}")
    print(f"  🔍 对抗性审查报告: {asset_name}")
    print(f"  审查模型: {review.get('critic_model', '?')} | 时间: {review.get('timestamp', '?')}")
    print(f"{'='*70}")
    
    quality = review.get("overall_quality", "?")
    quality_emoji = {"A": "🟢", "B": "🟡", "C": "🟠", "D": "🔴"}.get(quality, "⚪")
    print(f"\n  综合评级: {quality_emoji} {quality}")
    
    criticisms = review.get("criticisms", [])
    if criticisms:
        print(f"\n  📋 批评意见 ({len(criticisms)}条):")
        for i, c in enumerate(criticisms, 1):
            sev = c.get("severity", "?")
            sev_emoji = {"高": "🔴", "中": "🟡", "低": "⚪"}.get(sev, "⚪")
            print(f"    {i}. {sev_emoji} [{c.get('type', '?')}] {c.get('point', '?')}")
    else:
        print(f"\n  ✅ 无批评意见")
    
    lessons = review.get("lessons", [])
    if lessons:
        print(f"\n  📚 新增ICL教训:")
        for l in lessons:
            print(f"    • [{l.get('category', '?')}] {l.get('lesson', '?')}")
    
    if review.get("error"):
        print(f"\n  ⚠️ 审查错误: {review['error']}")
    
    print(f"\n{'='*70}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="对抗性审查引擎")
    parser.add_argument("analysis", help="要审查的分析文本(或文件路径)")
    parser.add_argument("--asset", default="资产", help="资产名称")
    parser.add_argument("--model", default="glm", help="当前主模型名称")
    parser.add_argument("--icl", action="store_true", help="只查看ICL教训库")
    args = parser.parse_args()
    
    if args.icl:
        engine = CriticEngine()
        print(engine.get_icl_summary())
        sys.exit(0)
    
    # 读取分析文本
    if os.path.exists(args.analysis):
        with open(args.analysis, "r", encoding="utf-8") as f:
            text = f.read()
    else:
        text = args.analysis
    
    engine = CriticEngine(current_model=args.model, verbose=True)
    review = engine.review(text, asset_name=args.asset)
    print_review(review, args.asset)
    
    # 显示当前ICL状态
    print(f"\n{engine.get_icl_summary()}")
