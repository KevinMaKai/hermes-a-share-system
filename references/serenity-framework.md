# Serenity (@aleabitoreddit) 分析框架

## 身份

- X平台匿名博主，二次元白发头像
- 自称AI科学家、AI/半导体供应链分析师
- 2026年4月粉丝21万 → 6月80万+，一度超越马斯克成X订阅第一
- 2026年初至5月创45倍收益
- Bio: "AI/Semi Supply Chains — Sharing free AI chokepoint research"

## 核心方法论

### 瓶颈理论 (Bottleneck Theory)
找到AI产业里最短缺的环节，投资该环节的唯一或少数供应商。
- ❌ 不投AI应用层（门槛低，无壁垒）
- ❌ 不投大模型公司（太卷）
- ✅ 投物理瓶颈：精密机械件、特殊材料、半导体设备、光芯片

### 卖水人逻辑 (Picks & Shovels)
- 不在淘金热里挖金矿
- 卖铲子给所有挖金矿的人
- A股映射：半导体设备 > 芯片设计，谐波减速器 > 机器人整机

### 产业链逆向推导
从终端产品（Nvidia GPU、特斯拉机器人）向上游溯源，找到卡脖子环节。

## 主要关注赛道

### 2026年6月：人形机器人（A股）
- 点名绿的谐波 → 机器人板块集体涨停
- 核心逻辑：谐波减速器是人形机器人的物理瓶颈，全球只有少数供应商

### 2025年11月至今：Neocloud（美股）
- 最看好：$NBIS (Nebius) — 目标$355，+248%
- 其次：$WULF、$CIFR
- 核心逻辑：AI算力需求爆炸，大厂自建不够用，外包给Neocloud
- 瓶颈：能拿到大厂长期合同的第三方AI云极其稀缺

## Neocloud持仓汇总

| 股票 | 市值 | 他的态度 |
|------|------|----------|
| $NBIS Nebius | $32.85B | 🟢🟢🟢 最看好，微软合同 |
| $WULF Terawulf | $6.36B | 🟢 财报正面 |
| $CIFR Cipher Mining | $7.3B | 🟢 AWS合作出色 |
| $CRWV CoreWeave | $66.2B | 🟡 财报偏空 |
| $IREN Iris Energy | $16.52B | 🟡 利润率不如NBIS |

## 推文追踪方法

### 方法1：Twitter Syndication API（免费，无认证）
```
curl -sL "https://syndication.twitter.com/srv/timeline-profile/screen-name/aleabitoreddit"
```
提取 `__NEXT_DATA__` JSON中的tweet text。
- 优点：不需要API Key
- 缺点：数据可能延迟，部分推文被过滤

### 方法2：xurl CLI（需OAuth认证）
```bash
xurl user aleabitoreddit
xurl timeline --of aleabitoreddit -n 10
```
需先在 developer.x.com 注册App并完成OAuth 2.0 PKCE认证。

## 公开diss对象

- Michael Burry（大空头原型）：公开反驳他对Neocloud的看空
- The Information（媒体）：指责其Oracle唱空文章导致恐慌抛售，@了SEC
