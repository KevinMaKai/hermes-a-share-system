#!/usr/bin/env python3
"""
全媒体新闻聚合系统 v2.0
========================
4大可用源 + 关键词过滤

数据源（2026-07-22实测可用）:
  1. 华尔街见闻 — 快讯(global/a-stock/forex三频道) + 热门文章
  2. 证券时报 — 要闻频道HTML
  3. 新浪财经 — 滚动新闻API
  4. 同花顺 — 快讯 + 概念板块

已移除（API已死）: 东方财富, 财联社, Google新闻, 微信公众号

输出: ~/.hermes/macro_data/news_digest_YYYYMMDD.json
"""

import urllib.request, json, re, os, hashlib
from datetime import datetime
from collections import Counter

HERMES_HOME = os.path.expanduser("~/.hermes")
OUTPUT_DIR = os.path.join(HERMES_HOME, "macro_data")
os.makedirs(OUTPUT_DIR, exist_ok=True)
today = datetime.now().strftime("%Y%m%d")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15",
    "Accept": "text/html,application/json",
}
HEADERS_PC = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
}

KEYWORDS = [
    "AI", "人工智能", "半导体", "芯片", "机器人", "创新药", "医药", "生物",
    "北向资金", "外资", "社保", "汇金", "国家队",
    "BOJ", "日本央行", "日元", "日经", "套息",
    "FOMC", "美联储", "加息", "降息", "美债", "美元",
    "稀土", "稀有金属", "锂电", "光伏", "新能源",
    "科创", "创业板", "中证500", "沪深300", "恒生科技",
    "人形机器人", "算力", "数据", "东数西算",
    "证券", "基金", "ETF",
    "财政部", "央行", "发改委", "工信部", "国务院",
    "关税", "制裁", "实体清单", "出口管制",
    "伊朗", "中东", "台海", "地缘",
]


def fetch_jin10(limit=40):
    """金十快讯(备用源) — 见闻失败时自动启用,12/8管道修复"""
    items = []
    try:
        req = urllib.request.Request(
            "https://flash-api.jin10.com/get_flash_list?channel=-8200&vip=1&max_time=",
            headers={"User-Agent": "Mozilla/5.0", "x-app-id": "bVBF4FyRTn5NJF5n", "x-version": "1.0.0"})
        raw = json.loads(urllib.request.urlopen(req, timeout=10).read())
        for it in raw.get("data", [])[:limit]:
            c = it.get("data", {}).get("content", "")
            if c:
                items.append({"time": it.get("time", ""), "title": c[:60],
                              "content": c, "source": "金十快讯", "url": ""})
    except Exception as e:
        print(f"  金十源失败: {e}")
    return items

def fetch_wallstreetcn():
    """华尔街见闻 — 快讯3频道 + 热门文章"""
    results = []
    
    # 1. 快讯频道
    channels = ["global", "a-stock", "forex"]
    for ch in channels:
        try:
            url = f"https://api-one.wallstcn.com/apiv1/content/lives?channel={ch}-channel&limit=15"
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=10) as r:
                d = json.loads(r.read())
            for item in d.get("data", {}).get("items", []):
                content = (item.get("content", "") or item.get("title", ""))[:200]
                content = re.sub(r'<[^>]+>', '', content)  # strip HTML
                if content:
                    results.append({
                        "source": f"华尔街见闻·{ch}",
                        "title": content,
                        "time": item.get("display_time", ""),
                    })
        except Exception:
            pass
    
    # 2. 热门文章
    try:
        url = "https://api-one.wallstcn.com/apiv1/content/articles/popular?limit=10"
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.loads(r.read())
        day_items = d.get("data", {}).get("day_items", [])
        for item in day_items[:10]:
            title = item.get("title", "")
            if title:
                results.append({
                    "source": "华尔街见闻·热门",
                    "title": title,
                    "time": item.get("display_time", ""),
                })
    except Exception:
        pass
    
    return results


def fetch_stcn():
    """证券时报 — 要闻频道HTML"""
    results = []
    try:
        url = "https://www.stcn.com/"
        req = urllib.request.Request(url, headers=HEADERS_PC)
        with urllib.request.urlopen(req, timeout=10) as r:
            html = r.read().decode("utf-8", errors="replace")
        
        # 提取标题
        titles = re.findall(r'title="([^"]{10,})"', html)
        seen = set()
        for t in titles:
            t = t.strip()
            if t not in seen and len(t) > 10:
                seen.add(t)
                results.append({
                    "source": "证券时报",
                    "title": t,
                })
    except Exception:
        pass
    return results


def fetch_sina_news():
    """新浪财经 — 滚动新闻API"""
    results = []
    try:
        url = "https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2509&k=&num=25&page=1"
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.loads(r.read())
        for item in d.get("result", {}).get("data", []):
            title = item.get("title", "")
            results.append({
                "source": "新浪财经",
                "title": title,
                "time": item.get("ctime", ""),
                "url": item.get("url", ""),
            })
    except Exception:
        pass
    return results


def fetch_10jqka():
    """同花顺 — 快讯"""
    results = []
    try:
        url = "https://news.10jqka.com.cn/tapp/news/push/stock/?page=1"
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read().decode("utf-8", errors="ignore")
        titles = re.findall(r'"title":"([^"]*)"', raw)
        for t in titles[:20]:
            if any(kw in t for kw in KEYWORDS):
                results.append({"source": "同花顺", "title": t})
    except Exception:
        pass
    return results


def aggregate_and_categorize(all_news):
    """去重 + 分类"""
    seen = set()
    unique = []
    for item in all_news:
        title = item.get("title", "")[:80]
        h = hashlib.md5(title.encode()).hexdigest()
        if h not in seen:
            seen.add(h)
            # 分类
            if any(kw in title for kw in ["AI", "人工智能", "机器人", "芯片", "算力", "半导体"]):
                item["category"] = "AI/硬科技"
            elif any(kw in title for kw in ["创新药", "医药", "生物", "CXO"]):
                item["category"] = "医药/创新药"
            elif any(kw in title for kw in ["BOJ", "日本", "日元", "日经", "美联储", "FOMC", "加息", "美债"]):
                item["category"] = "央行/宏观"
            elif any(kw in title for kw in ["国资委", "财政部", "发改委", "工信部", "国务院", "央行", "政策"]):
                item["category"] = "政策"
            elif any(kw in title for kw in ["军工", "伊朗", "中东", "台海", "地缘"]):
                item["category"] = "地缘/军工"
            elif any(kw in title for kw in ["稀土", "稀有金属", "锂", "光伏", "新能源"]):
                item["category"] = "新能源/资源"
            else:
                item["category"] = "综合"
            unique.append(item)
    return unique


def run():
    print("=" * 60)
    print("📰 全媒体新闻聚合 v2.0")
    print("=" * 60)

    all_news = []

    fetchers = [
        ("华尔街见闻", fetch_wallstreetcn),
        ("金十快讯", fetch_jin10),
        ("证券时报", fetch_stcn),
        ("新浪财经", fetch_sina_news),
        ("同花顺", fetch_10jqka),
    ]

    for name, fn in fetchers:
        try:
            items = fn()
            all_news.extend(items)
            print(f"  ✅ {name}: {len(items)}条")
        except Exception as e:
            print(f"  ❌ {name}: {e}")

    unique = aggregate_and_categorize(all_news)
    cats = Counter(item["category"] for item in unique)

    print(f"\n📊 总计: {len(unique)}条 (去重后)")
    for cat, count in cats.most_common():
        print(f"  {cat}: {count}条")

    # AI/硬科技高亮
    print(f"\n🤖 AI/硬科技头条:")
    for item in unique:
        if item["category"] == "AI/硬科技":
            title = item["title"][:120]
            print(f"  [{item['source']}] {title}")

    # 医药
    print(f"\n💊 医药/创新药:")
    for item in unique:
        if item["category"] == "医药/创新药":
            print(f"  [{item['source']}] {item['title'][:120]}")

    # 政策
    print(f"\n🏛️ 政策:")
    for item in unique:
        if item["category"] == "政策":
            print(f"  [{item['source']}] {item['title'][:120]}")

    # 保存
    outfile = os.path.join(OUTPUT_DIR, f"news_digest_{today}.json")
    with open(outfile, "w") as f:
        json.dump({"date": today, "total": len(unique), "items": unique},
                  f, indent=2, ensure_ascii=False)
    print(f"\n💾 已保存: {outfile}")

    return unique


if __name__ == "__main__":
    run()
