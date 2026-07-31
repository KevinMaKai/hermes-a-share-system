# Agentic Design Patterns → 投资分析框架映射

> Source: Antonio Gulli, "Agentic Design Patterns: A Hands-On Guide to Building Intelligent Systems",
> Springer, December 2025. 424 pages, 21 patterns. Google CTO Office.
> Also referenced: Digital Applied 2026 Agent Architecture Taxonomy (8 canonical patterns).

## 三个核心Pattern及其在投资引擎中的实现

### Pattern 5: Multi-Agent Debate (多智能体辩论)

**原书定义：** 两个或更多agent从不同角度争论同一问题，一个独立的judge/synthesizer agent综合得出结论。
用于需要多视角或有对抗价值能提升产出质量的决策场景。

**失效模式（原书警告）：**
- Agent过早收敛（还没辩够就同意了）
- 对抗方在长辩论中变弱（LLM随context变长质量下降）
- Judge偏向冗长论述而非正确论述

**缓解措施：**
- 限制辩论轮数
- 要求结构化论点（不是自由散文）
- 轮换judge身份减少偏见

**投资引擎实现 → adversarial_framework.py：**

不使用多个LLM互吵（token消耗大+信息茧房风险），而是让**六组异构数据源**各自独立判断：

```
源1 技术面(RSI/MACD) → 独立判断多/空/中性
源2 估值面(距52低)   → 独立判断
源3 经济周期          → 独立判断
源4 跨资产(DXY/利率) → 独立判断
源5 风险量化(Sortino) → 独立判断
源6 历史类比          → 独立判断
         ↓
   汇总多空信号条数 → Judge裁判 → 多空比(0-100)
```

**关键设计选择：** 六源是**数据驱动**的（每个源从不同维度的事实数据出发），不是**观点驱动**的（不是让LLM发表看法）。这样避免了LLM幻觉和信息茧房。

### Pattern 6: Verifier-Critic (验证者-批评者)

**原书定义：** 一个generator agent产出结果，一个critic agent按标准打分/标注，generator根据批评修订。
用于需要catch幻觉和策略违规的生产场景。

**投资引擎实现：**

```
Generator: quant_decision.py 引擎 → 三档判决(买入/观察/回避) + 36项检查
Critic:    adversarial_framework.py → 六源对抗验证 → 多空比
           如果引擎说"买入"但对抗框架说"看空>60%" → 标注冲突
```

集成位置：`quant_decision.py`的`__main__`末尾自动对top候选运行对抗验证。

### Pattern 2: Reflexion (自我反思)

**原书定义：** ReAct + 每次迭代后的显式自我批评步骤。批评追加到context中作为下一次迭代的指导。
减少长程任务中的重复失败模式。

**投资引擎实现 → 经济周期过滤：**

```
引擎扫描 → 某资产通过36项检查 → 判"买入"
     ↓ (Reflexion)
经济周期检查 → 该资产在当前周期fit=0
     ↓ (自我纠错)
强制降级为"观察" → 防止在错误周期买错误品种
```

## 原书关键洞见（直接适用于投资引擎）

### "Start single-agent. Escalate only when measurement says you must."

> "Most teams over-architect multi-agent systems. Start with one agent and a good tool set.
> Only split into multiple agents when a single agent's context gets too cluttered."
> — Agentic Design Patterns, Ch.4

**引擎映射：** 此前v3.8的5LLM互审管道(引擎→R1→Qwen→GLM→验证器)是过度设计。
v3.11合并为1个agent任务后效果不降反升——因为日常分析不需要5个LLM从不同角度辩论。
**对抗分析(adversarial_framework.py)用六组异构数据源代替多个LLM**，更便宜更可靠。

### "Deterministic where possible, LLM where necessary."

> "The agents that reach production fastest use LLM reasoning only for genuinely ambiguous decisions.
> Input validation, output formatting, API call construction, error handling? All deterministic code."

**引擎映射：** 36项硬检查全是确定性if-else规则。LLM(引擎扫描后的agent总结)只在最后一步做语义综合。
EconomicCycle的信号计算全是确定性阈值判断，不是让LLM"感觉"当前是什么周期。

### "Flow design beats prompt tricks."

> "The biggest shift in 2026: people stopped obsessing over prompt engineering and started designing
> better agent workflows. How you structure the loop matters more than how you phrase the prompt."

**引擎映射：** 框架的strength不在prompt（引擎是纯Python规则，没有prompt），而在**数据流设计**：
```
经济周期(先决) → 六层检查(并行) → 对抗验证(碰撞) → 周期过滤(纠错) → 最终判决
```

## 八大Canonical Pattern完整映射（参考Digital Applied 2026 Taxonomy）

| # | Pattern | 引擎对应 |
|:--:|------|------|
| 1 | ReAct | 引擎主循环(数据→分析→输出) |
| 2 | Reflexion | 周期fit=0自动降级 + 便宜陷阱检测 |
| 3 | Plan-and-Execute | (未使用，引擎是单pass) |
| 4 | Supervisor-Worker | (旧v3.8管道用，v3.11已简化) |
| 5 | Multi-Agent Debate | **adversarial_framework.py六源对抗** |
| 6 | Verifier-Critic | 引擎判决→对抗验证第二层 |
| 7 | Graph Orchestration | quant_decision.py内部36项检查的图结构 |
| 8 | Swarm/Blackboard | (未使用) |

## 文献来源

- Gulli, A. (2025). *Agentic Design Patterns: A Hands-On Guide to Building Intelligent Systems*. Springer.
- "Agent Architecture Patterns: 2026 Taxonomy Guide", Digital Applied, April 2026.
- "Agentic Design Patterns — The 424-Page Google Engineer Doc, Broken Down", Agentic Edge.
- Yao, S. et al. (2022). "ReAct: Synergizing Reasoning and Acting in Language Models."
- Shinn, N. et al. (2023). "Reflexion: Language Agents with Verbal Reinforcement Learning."
