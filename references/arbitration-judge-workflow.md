# 仲裁官裁决工作流 (Arbitration Judge Workflow)

> 本文件记录2026-07-21 GLM-5.2仲裁官完整工作模式 + delegate_task沙箱教训。
> 当引擎+挑战者+洪灏三份证据到齐后，按此流程执行裁决。

## 前置条件

- 引擎扫描数据可用: `~/.hermes/macro_data/scan_*.txt` (最新文件)
- 挑战者文本可用: `~/.hermes/macro_data/challenger_*.txt`
- 洪灏宏观JSON可用: `~/.hermes/macro_data/honghao_<资产>_*.json`
- 风险报告可用: `~/.hermes/macro_data/risk_*.txt`
- judge_rules.py v2.0可用: `scripts/judge_rules.py`

## 标准仲裁流程（5步）

### Step 1: 吃下全部证据

读取: scan文件(引擎原始输出) → challenger文本(挑战者论点) → honghao JSON(宏观视角) → risk报告(回测+相关性)
交叉对比: 挑战者引用的数字 vs 引擎扫描的实际数字 → 标记不一致

### Step 2: ReAct交叉验证

对每个挑战者声称的关键数据进行验证。验证方法同原有协议。

## GLM沙箱误判事件 (2026-07-21 科创50三模对抗) ⚠️

### 背景
父agent(Hermes v4-pro)派发delegate_task给GLM-5.2做裁判裁决。
GLM的terminal被tirith沙箱拦截，无法独立拉取实时数据。

### 误判
引擎7/20 scan "距52低+8.9%" vs 实时7/21 "距52低+2.2%" → GLM判为"张冠李戴"(说是SOX的数据不是科创50的)。

### 真相
7/20→7/21科创50又跌了一天，RSI 25→距52低自然缩到2.2%。两个数字都是对的，时间差而已。

### 修复规则
1. 父agent在派发前先拉实时数据写入context，标注"今日实时 vs 引擎t-1"
2. 争议数据点标注时间戳
3. delegate_task子agent terminal被沙箱封时 → 标记"未验证"而非"驳回"
4. 倾向采纳两个挑战者都同意的方向
5. RSI<25+距52低<3%时，先报位置再启动对抗（6分钟够科创50涨9%）

## 降级模式（terminal不可用/子agent离线）

当实时数据拉取不可用时，切换到静态交叉验证模式：

```
① 仅用已缓存文件: scan + challenger + honghao JSON + risk报告
② ReAct改为: 同资产不同源文件数字比对（而非实时API拉取）
③ 输出标注: "⚠️ 数据源: 缓存(<timestamp>)，非实时"
④ 降级声明: 在报告顶部注明哪些验证项因环境限制未执行
```

**不因环境限制而放弃裁决** — 有证据裁证据，无证据标不确定性。
