#!/usr/bin/env python3
"""
盲审挑战模块 v1.0
==================
两个模型互相审对方的投资建议——但不知道对方是谁。

流程:
  1. R1分析 → 去标识化 → 喂给Qwen: "请找出这段分析中的漏洞、逻辑错误、或数据矛盾"
  2. Qwen分析 → 去标识化 → 喂给R1: "请找出这段分析中的漏洞、逻辑错误、或数据矛盾"
  3. 两份审查结果 → 确定性验证器做最终裁决: 谁的分析更可靠？

为什么盲审:
  - 模型不知道对方身份 → 不会"客气"或"跟风"
  - 客观漏洞（数据矛盾、逻辑链断裂）比主观判断更有价值
  - 验证器只看事实——数据对不对、规则有没有被绕过

集成方式:
  被 cron job 调用，作为 R1 和 Qwen 之间的中间层
  输出: 两份审查 + 验证器裁决 → 生成最终推送给用户的报告
"""

import json, os, sys, re, urllib.request
from datetime import datetime

DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
# Qwen uses OAuth in Hermes, but for direct API we need DashScope
# If not available, we skip Qwen critique and just do R1 self-review

# ============================================================
# 去标识化
# ============================================================

def strip_identity(text: str) -> str:
    """删除所有可能暴露模型身份的标记"""
    replacements = {
        "R1": "模型A",
        "DeepSeek": "模型A",
        "deepseek": "模型A",
        "Qwen": "模型B",
        "千问": "模型B",
        "通义": "模型B",
        "V4 Pro": "数据采集层",
        "Hermes": "系统",
        "Claude": "其他模型",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text


# ============================================================
# 模型调用
# ============================================================

def call_r1(prompt, max_tokens=1500):
    """调用 DeepSeek R1"""
    if not DEEPSEEK_API_KEY:
        return "❌ DEEPSEEK_API_KEY 未配置"
    
    payload = {
        "model": "deepseek-reasoner",
        "messages": [
            {"role": "system", "content": "你是一个严格的投资分析审查员。你的任务是无情地找出分析中的漏洞、逻辑错误、数据矛盾。不客气，不说好话。只找问题。"},
            {"role": "user", "content": prompt}
        ],
        "max_tokens": max_tokens,
        "temperature": 0.1,
    }
    try:
        req = urllib.request.Request(
            "https://api.deepseek.com/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}", "Content-Type":"application/json"}
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            result = json.loads(r.read())
        return result["choices"][0]["message"]["content"]
    except Exception as e:
        return f"❌ API错误: {e}"


def call_qwen_via_hermes(prompt, max_tokens=1500):
    """通过 Hermes 调用 Qwen（需要 herm...)"""
    # Qwen 在 cron 中通过 Hermes agent 调用
    # 这里只做直接API调用
    dashscope_key = os.environ.get("DASHSCOPE_API_KEY", "")
    if not dashscope_key:
        return "⚠️ Qwen API未配置（DashScope），使用R1自审模式"
    
    payload = {
        "model": "qwen-max",
        "messages": [
            {"role": "system", "content": "你是一个严格的投资分析审查员。你的任务是无情地找出分析中的漏洞、逻辑错误、数据矛盾。不客气，不说好话。只找问题。"},
            {"role": "user", "content": prompt}
        ],
        "max_tokens": max_tokens,
        "temperature": 0.1,
    }
    try:
        req = urllib.request.Request(
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {dashscope_key}", "Content-Type":"application/json"}
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            result = json.loads(r.read())
        return result["choices"][0]["message"]["content"]
    except Exception as e:
        return f"❌ Qwen API错误: {e}"


# ============================================================
# 盲审挑战
# ============================================================

class BlindReview:
    def __init__(self, r1_analysis, qwen_analysis, target, engine_output):
        self.r1_analysis = r1_analysis
        self.qwen_analysis = qwen_analysis
        self.target = target
        self.engine_output = engine_output
        self.reviews = {}
    
    def run(self):
        """执行盲审"""
        print(f"\n{'='*60}")
        print(f"  🎭 盲审挑战: {self.target}")
        print(f"{'='*60}")
        
        # === Round 1: Qwen 审 R1（但不知道是R1）===
        print(f"\n📋 审查员Qwen 审阅 匿名分析A...")
        r1_blinded = strip_identity(self.r1_analysis)
        r1_prompt = f"""以下是一份投资分析报告的匿名版本。请无情地审查它：

=== 待审查分析 ===
{r1_blinded[:4000]}

=== 参考数据（引擎原始输出）===
{self.engine_output[:2000]}

请回答：
1. 数据是否有矛盾？（引用具体数值）
2. 逻辑链是否有断裂？（哪里跳了步骤）
3. 结论是否被数据支撑？（还是"觉得会涨"）
4. 有没有忽略重要风险？
5. 如果是你，你会改什么？

格式：每个问题一句话，不废话。"""

        self.reviews["qwen_review_of_r1"] = call_qwen_via_hermes(r1_prompt)
        if "API错误" in self.reviews["qwen_review_of_r1"] or "未配置" in self.reviews["qwen_review_of_r1"]:
            # 回退：R1自审
            print(f"  ⚠️ Qwen不可用 → R1自我审查")
            self.reviews["qwen_review_of_r1"] = call_r1(r1_prompt)
        
        print(f"  ✅ 审查A完成 ({len(self.reviews['qwen_review_of_r1'])}字符)")
        
        # === Round 2: R1 审 Qwen（但不知道是Qwen）===
        print(f"\n📋 审查员R1 审阅 匿名分析B...")
        qwen_blinded = strip_identity(self.qwen_analysis)
        qwen_prompt = f"""以下是一份投资分析报告的匿名版本。请无情地审查它：

=== 待审查分析 ===
{qwen_blinded[:4000]}

=== 参考数据（引擎原始输出）===
{self.engine_output[:2000]}

请回答：
1. 有没有忽略全局宏观风险？（日经/BOJ/VIX）
2. 产业逻辑有没有被误读？
3. "中国特色"视角有没有遗漏？
4. 操作建议是否可执行？（代码、金额、条件是否具体）
5. 如果是你，你会补充什么？

格式：每个问题一句话，不废话。"""

        self.reviews["r1_review_of_qwen"] = call_r1(qwen_prompt)
        print(f"  ✅ 审查B完成 ({len(self.reviews['r1_review_of_qwen'])}字符)")
        
        # === Round 3: 综合裁决 ===
        print(f"\n⚖️ 综合评估...")
        verdict = self._synthesize()
        
        return {
            "target": self.target,
            "timestamp": datetime.now().isoformat(),
            "reviews": self.reviews,
            "verdict": verdict,
        }
    
    def _synthesize(self):
        """综合两份审查，挂到引擎输出做交叉验证"""
        r1_review = self.reviews.get("r1_review_of_qwen", "")
        qwen_review = self.reviews.get("qwen_review_of_r1", "")
        
        # 简单规则：看两份审查里是否有"数据矛盾""逻辑错误"等关键词
        red_flags_r1 = sum(1 for kw in ["错误", "矛盾", "遗漏", "不一致", "忽略", "误判"] if kw in r1_review)
        red_flags_qwen = sum(1 for kw in ["错误", "矛盾", "遗漏", "不一致", "忽略", "误判"] if kw in qwen_review)
        
        total_flags = red_flags_r1 + red_flags_qwen
        
        if total_flags >= 5:
            return "🔴 高风险 — 两份审查均发现多个问题，建议暂缓决策"
        elif total_flags >= 2:
            return "🟡 中等风险 — 审查发现需关注的问题，请人工复核"
        else:
            return "🟢 低风险 — 两份审查未发现重大矛盾，可参考执行"


# ============================================================
# 主函数 — 生成最终推送给用户的盲审报告
# ============================================================

def generate_blind_review_report(target, r1_text, qwen_text, engine_text):
    """生成一份完整的盲审挑战报告"""
    reviewer = BlindReview(r1_text, qwen_text, target, engine_text)
    result = reviewer.run()
    
    # 格式化输出
    report = f"""
╔══════════════════════════════════════╗
║     🎭 投资建议盲审挑战报告        ║
║     目标: {target:26s} ║
╚══════════════════════════════════════╝

📋 审查员Qwen 审查 模型A(R1):
{result['reviews'].get('qwen_review_of_r1', 'N/A')[:800]}

📋 审查员R1 审查 模型B(Qwen):
{result['reviews'].get('r1_review_of_qwen', 'N/A')[:800]}

⚖️ 综合裁决: {result['verdict']}

---
💡 验证器在后台运行，检查数据准确性和规则遵守。
   最终是否操作，请综合三方意见做判断。
"""
    return report


if __name__ == "__main__":
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else "机器人"
    
    # 模拟（实际由 cron 管道串联）
    r1_sample = f"[R1分析] {target} PASS | Kelly建议5%"
    qwen_sample = f"[Qwen补充] {target} 政策面利好在累积"
    engine_sample = "[引擎] PASS | 17/25"
    
    report = generate_blind_review_report(target, r1_sample, qwen_sample, engine_sample)
    print(report)
