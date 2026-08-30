# 预期差情报雷达（gap_radar.py + cron d78189cc3b1b）

> 2026-08-30 部署。用户定位："你的价值就是捕捉预期差投资机会"——预期差是超额收益来源，追共识只能喝汤。

## 定时任务

- **Cron `d78189cc3b1b`**：每周日 21:30（周一盘前），deliver=origin，enabled_toolsets=[web,terminal,file]
- 流程：跑 `python3 ~/.hermes/scripts/news_agg.py`（2026-08-30晚起为主源，五源聚合+滤噪）→ 按三条硬标准筛 → 对候选 web_search 核实（时效性事实禁止凭记忆）→ 微信发候选表+池内更新+风险提示
- 观察池归属：硬科技7只见 `tech_watchlist.json`；预期差方向池（地产经纪/生猪/航运/面板/消费电子/券商/金健米业-厄尔尼诺农业线）

## 数据源（2026-08-30实测，墙内可达，无第三方依赖）

**⚠️ 2026-08-30晚升级：cron主数据源已从gap_radar.py切换为`~/.hermes/scripts/news_agg.py`（五源聚合+噪音过滤，~80条/次），gap_radar.py保留为雪球情绪辅助源。**

### news_agg.py 五源（信噪比排序，全部实测200 OK）

| 源 | 价值 | API |
|---|---|---|
| 华尔街见闻（双频道） | 宏观/政策/外盘深度最高 ★核心 | `https://api-one.wallstcn.com/apiv1/content/lives?channel=global-channel\|a-stock-channel&client=pc&limit=25` |
| 金十数据 | 外汇/贵金属专用，快 ★盯黄金必备 | `https://www.jin10.com/flash_newest.js`（jsonp切片`[`..`]`，Referer必带） |
| 新浪7x24 | A股公司公告速递 | `https://zhibo.sina.com.cn/api/zhibo/feed?callback=&page=1&page_size=20&zhibo_id=152&tag_id=0`（create_time为unix秒） |
| 东方财富快讯 | A股市场+公司动态 | `https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=20&req_trace=<ts>`（showTime为毫秒） |
| 雪球热帖 | 散户情绪温度计（降权辅助） | 先GET首页拿匿名cookie，再GET `xueqiu.com/statuses/hot/listV2.json?since_id=-1&max_id=-1&size=15` |

**内置噪音过滤器**：`NOISE = ['沪深两市','涨停','跌停家数','全天成交','北向资金净','融资余额','打新','申购代码','中签','分红派息','除权除息','停牌公告','解禁']`——用户明确要求"噪音多没意义"的源直接滤掉。

**淘汰源（测过，勿重测）**：财联社（反爬返HTML壳）、智通财经（接口500）、36氪（API改版返HTML）、选股宝（404）。

### gap_radar.py（保留版：见闻+雪球）

首跑61条/次，信号质量高（实测捞到：塞尔维亚中塞人形机器人基地投产、沐曦GPU扭亏、电投水电净利+123%、巴克莱AI算力流向）。

## 三条硬筛选标准（写在cron prompt里，不可软化）

1. **业绩拐点已证实** — 中报扭亏/增速转正/大额订单（公告或权威媒体），不是传闻
2. **股价尚未兑现第一段** — 没连涨到60日高点附近（距60日高<5% = 已price in = 排除）
3. **行业β同步见底** — 它反转+行业也反转；单独反转的多数是假反转

## 案例一：我爱我家(000560) — "反转真、位置差"（2026-08-30）

用户因看到H1归母净利+110.4%、Q2 GTV环比+29.7%而想追。SR+趋势体检拆穿：

| 维度 | 数据 | 判读 |
|---|---|---|
| 基本面 | 净利+110.4%（8/27中报） | ✅ 反转逻辑真 |
| 位置 | 2.640正踩60日最高点、距MA20 +15.8% | ⚠️ 中报已price in大半 |
| 量能 | 5日均量=60日的2.06倍 | ⚠️ 放量赶顶，不是埋伏 |
| SR | 下方真空至2.34(-11%)/2.22(-16%)，上方2.97/3.19阻力 | 脚下空、头顶密 |

**教训（用户错失长鑫38→58的镜像错误）：** 长鑫="逻辑对了没上车"，我爱我家="车已开了一站才追"。预期差策略两条腿缺一不可：拐点证实 + 位置还在第一段之前。真想要→2.34带回踩第一档。

## 案例二：Agent-Reach（github.com/Panniantong/Agent-Reach）— 试过，弃用

- `pip install agent-reach` 成功、`agent-reach doctor` 可跑
- **公开索引只有 rss + youtube 两个channel**；xueqiu/twitter/小红书需要从浏览器导cookie+装opencli闭源daemon——风险收益不成比例
- rss channel 实测抓墙外feed DNS失败
- **结论：不要重测。** 它能干的（雪球热帖/财经快讯）已被 gap_radar.py 直连API替代，零依赖更稳

## 案例三：Microduck机器鸭 — "势的信号≠利的信号"（2026-08-30）

HuggingFace $399开源机器鸭24小时卖$260万（Axios/TechCrunc/Mashable三源核实）。对A股机器人板块的含义分层：**方向意义真实**（$399把机器人拉到游戏机价位+开源生态，与塞尔维亚量产基地/沐曦GPU扭亏同属行业β筑底信号），但**$260万/天是玩具量级**——不采购A股供应链的核心部件（减速器/丝杠/灵巧手），A股机器人板块不会因它赚钱。**用行业β信号辅助择时（159770缩量条件已满足），不用它直接推板块。**

## 案例四：燧原打新+沐曦次新 — 打新门槛/未盈利/次新SR约束（2026-08-30）

- **打新门槛纠错**：用户以为科创板要"日均50万"→实际是申购前20个交易日日均**持仓市值≥1万**。直接纠正，不犹豫。
- **燧原688801**（9/2申购，募60亿，未盈利入科创成长层）：可申购（门槛低），但未盈利新股破发率显著高——不抱必赚预期，中签后按当日板块温度判，别为打新专门凑市值。
- **沐曦688802**（H1扭亏，净利6.12亿，PS 20倍+）：**上市仅25根日K，Density-SR输出不可信**——次新股<60根K线只给"等K线积累后重算"的触发条件，不给具体支撑位。扭亏利好已price in（上市涨幅），现价追=我爱我家同款错误。

## 附：XAU现货日K API（Density-SR可直接跑国际金）

```
https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20t=/GlobalFuturesService.getGlobalFuturesDailyKLine?symbol=XAU
Header: Referer: https://finance.sina.com.cn
返回5186根日K（date/open/high/low/close），jsonp包裹需切片[ ]后json.loads
volume列缺失→填1.0即可（SR算法兼容）
```

2026-08-28实测输出：XAU支撑 4516(-1.7%)/4352(-5.2%)/4071(-11.4%)，阻力5009(+9.1%)——JH砸坑当晚实际跌到4544→4454，第一带整条跌穿，验证方法有效。

## 附：XAU市场时间（2026-08-30用户纠正）

**北京时间周日全天XAU现货无行情**（周五收盘后停盘，周一早才开）。不要在周日说"今晚21:30美盘开盘"——这是把期货/外汇的开盘节奏套到现货金上。周日盯盘=看周五收盘价，周一执行单在周日晚就可以定稿，不必等"美盘收盘"。
