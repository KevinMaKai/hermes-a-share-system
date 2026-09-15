# TrendRadar 部署与LiteLLM国内Provider坑 (2026-09-06)

## 组件信息
- sansan0/TrendRadar v6.10: 热榜雷达(11平台+RSS+AI分析/翻译/筛选→HTML报告)
- 部署: `/home/admin/trendradar-app` + `/home/admin/trendradar-venv`
- Python 3.12.14 via `uv python install 3.12` (Debian 12无3.12,uv装预编译版1.43秒)
- AI引擎: `anthropic/glm-4.5-air` @ `https://open.bigmodel.cn/api/anthropic`
- MCP: 27工具已接入Hermes (`hermes mcp add trendradar --command "..."`, echo Y跳过交互确认)
- 每日wrapper: `~/.hermes/scripts/trendradar_daily.sh`
- 用户口误"tenderReader"实际是TrendRadar——查不到组件时先smart_search确认真名

## LiteLLM + 智谱GLM 关键坑

### 坑1: thinking模型返回空content
- glm-5.3-flash默认开thinking → litellm的`message.content=None`,文本全在`reasoning_content`
- TrendRadar报"AI 返回空响应"
- 解法: 用无思考链的glm-4.5-air(实测anthropic端点content正常)
- 或litellm传`extra_body={"thinking":{"type":"disabled"}}`(需改源码)

### 坑2: paas/v4端点账户级429
- OpenAI兼容端点(open.bigmodel.cn/api/paas/v4): glm-5.3/5.3-flash/5.2全部429(限流/余额),仅glm-4.5-flash偶尔通
- Anthropic兼容端点(open.bigmodel.cn/api/anthropic): 同key同模型全通
- 解法: LiteLLM里用`anthropic/glm-X`格式+`api_base`指anthropic端点

### 坑3: LiteLLM provider命名
- `zai/glm-5.3`在litellm有效但指向api.z.ai国际站(用户的key是bigmodel.cn国内站→401)
- 智谱国内站=bigmodel.cn: OpenAI兼容=paas/v4, Anthropic兼容=api/anthropic
- 用户GLM key格式`137d14...`=bigmodel.cn站

### 坑4: max_tokens太小时thinking吃光token
- glm-5.2是推理模型,max_tokens<500时reasoning耗尽预算→content空+finish_reason=length
- litellm单测时max_tokens给2000+

## 验证流程(装完必跑)
1. `trendradar --doctor` → 9项通过0失败
2. 后台跑一次完整(含AI分析): 检查日志出现"[AI] 分析完成"
3. 若报"AI 返回空响应"→按坑1/2换模型或端点
4. AI分析结果在HTML报告(内嵌),不在ai_filter_*表(current模式)

## 交付状态
- HTML报告路径: `/home/admin/trendradar-app/output/html/YYYY-MM-DD/HH-MM.html`
- 数据库: `output/news/YYYY-MM-DD.db` (266+条/日,11平台)
- MCP 27工具: 数据查询/搜索/文章阅读/分析——新会话生效
