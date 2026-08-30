# Pattern 7: 跨模型对抗审查 + ICL学习机制

> Added v3.15 (2026-08-05). User requested: "另起一个没有任何上下文的多源异构agent（如果当前是glm，这个就用DeepSeek 反之亦然），专门负责挑毛病。从它那里学习，然后继续往下推进。实现上下文学习（ICL）机制。"
> Commits: `bc3e84b`(初版) → `afd103d`(JSON解析鲁棒性修复)

## Architecture

```
主模型(GLM-5.1)                           审查模型(DeepSeek-V4)
┌─────────────────────┐                   ┌──────────────────────┐
│ 7源信号采集         │                   │                      │
│ ↓                   │  分析结果摘要      │ 6维对抗审查           │
│ 加权多空对抗        │ ──────────────→   │ (事实/逻辑/完整/      │
│ ↓                   │                   │  偏见/操作/风险)      │
│ Reflexion反思       │                   │ ↓                    │
│ ↓                   │                   │ 评级A-D + 批评 + 教训  │
│ 判决(看多/空/中性)  │ ←──────────────  │                      │
└─────────────────────┘   ICL教训注入     └──────────────────────┘
                                ↓
                    ┌───────────────────────┐
                    │ icl_lessons.json      │
                    │ ~/.hermes/macro_data/ │
                    │ (最近30条,自动去重)   │
                    │ 下次分析前自动注入    │
                    └───────────────────────┘
```

## Key Design Decisions

1. **Cross-model enforcement**: MODEL_CROSS dict maps current→critic. GLM→DeepSeek, DeepSeek→GLM. Never same provider.
2. **Zero context**: Critic only sees the analysis summary (via `_summarize_for_critic()`), never the conversation history.
3. **ICL injection**: Last 5 lessons loaded into critic's system prompt before each review.
4. **Deduplication**: Jaccard similarity >0.7 skips new lesson as duplicate.
5. **Max 30 lessons**: Rolling window, oldest dropped.

## CLI Usage

```bash
# Enable critic on any analysis
python3 adversarial_framework.py 黄金 --critic

# View accumulated ICL lessons
python3 adversarial_critic.py x --icl

# Standalone review of any analysis text
python3 adversarial_critic.py "分析文本..." --asset 半导体设备
```

## Integration into adversarial_framework.py

- `ENABLE_CRITIC=1` env var or `--critic` CLI flag → after debate result, calls `CriticEngine.review()`
- `_summarize_for_critic()` generates a concise summary: asset/price/cycle/verdict/confidence + bull/bear signals (each capped at 120 chars, max 5 each) + real macro data (GDP/CPI/unemployment/Fed rate from FRED)
- Summary deliberately excludes neutral signals and Reflexion to keep length short (prevents DeepSeek output truncation)

## JSON Parsing: Bracket-Matching + Truncation Repair (v1.1, commit `afd103d`)

DeepSeek API returns JSON with several wrapping/truncation issues. The `_extract_json()` method handles them via a **4-level fallback chain**:

### Level 1: Bracket Matching (replaces weak regex)
The old regex `\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}` only matched 2 levels of nesting. DeepSeek's JSON has 3+ levels (criticisms array → objects → fields). New approach: character-by-character bracket matching that handles arbitrary depth, with proper string/escape awareness:
```python
for i in range(start, len(text)):
    ch = text[i]
    if escape: escape = False; continue
    if ch == "\\" and in_string: escape = True; continue
    if ch == '"' and not escape: in_string = not in_string; continue
    if in_string: continue
    if ch == "{": depth += 1
    elif ch == "}":
        depth -= 1
        if depth == 0: end = i; break
```

### Level 2: Clean trailing commas
After extracting the JSON block, remove trailing commas before `}` or `]`:
```python
cleaned = re.sub(r',\s*([}\]])', r'\1', json_str)
```

### Level 3: Truncation Repair
When `end == -1` (no matching close brace = output was truncated by max_tokens), auto-repair:
1. Count unmatched `{` → `[` brackets
2. Count unmatched `"` quotes (odd = string was cut mid-value) → append closing `"`
3. Append missing `]` and `}` brackets
4. Clean trailing commas again
5. Retry `json.loads()`

### Level 4: Partial Extraction
If repair still fails, use regex to extract individual fields from the broken JSON:
```python
for m in re.finditer(r'"type"\s*:\s*"([^"]*)".*?"point"\s*:\s*"([^"]*)"', json_str, re.DOTALL):
    criticisms.append({"type": m.group(1), "point": m.group(2)[:200]})
```
This salvages whatever DeepSeek managed to output before truncation.

### Root cause prevention
- `_summarize_for_critic()` was trimmed: each signal capped at 120 chars, max 5 per side, neutral signals removed entirely
- This keeps the summary short enough that DeepSeek's response fits within max_tokens=4000

## First Review Results (2026-08-05)

DeepSeek reviewed GLM's gold analysis and gave **D rating** with 5 criticisms. Second review of 半导体设备 also D with 5 criticisms. ICL accumulated 15 lessons across 9 categories. Two rounds of code fixes applied based on critic feedback.

## File Paths

- Engine: `scripts/adversarial_critic.py`
- Integration: `scripts/adversarial_framework.py` (Pattern 7 block in `analyze()`)
- ICL store: `~/.hermes/macro_data/icl_lessons.json`
- Helper function: `_summarize_for_critic()` in adversarial_framework.py
