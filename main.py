#!/usr/bin/env python3
"""
Daily News Brief — RSS 聚合 + DeepSeek 摘要 + 飞书分类推送
每天 9:30 北京时间通过 GitHub Actions 自动运行
按 🤖AI / 💻编程 / 🌍全球科技 / 💰财经 分四次推送
"""

import os
import sys
import json
import re
import hashlib
import time as _time
from datetime import datetime, timezone, timedelta

import feedparser
import requests
from openai import OpenAI

# ============================================================
# 配置
# ============================================================

DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK", "")
SEEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen.json")

BEIJING_TZ = timezone(timedelta(hours=8))

client = OpenAI(
    api_key=DEEPSEEK_API_KEY,
    base_url="https://api.deepseek.com",
)

# ============================================================
# RSS 订阅源（25 个）
# ============================================================

RSS_SOURCES: dict[str, list[dict]] = {
    "🤖 AI 人工智能": [
        {"name": "OpenAI 官方博客",   "url": "https://openai.com/news/rss.xml"},
        {"name": "Google DeepMind",   "url": "https://deepmind.google/blog/rss.xml"},
        {"name": "HuggingFace 博客",  "url": "https://huggingface.co/blog/feed.xml"},
        {"name": "MIT 科技评论",      "url": "https://www.technologyreview.com/feed/"},
        {"name": "Google AI 博客",    "url": "https://blog.google/technology/ai/rss/"},
        {"name": "arXiv AI 论文",     "url": "https://rss.arxiv.org/rss/cs.AI"},
        {"name": "MarkTechPost",      "url": "https://www.marktechpost.com/feed/"},
    ],
    "💻 编程与技术": [
        {"name": "Hacker News 热榜",  "url": "https://hnrss.org/frontpage"},
        {"name": "GitHub 官方博客",   "url": "https://github.blog/feed/"},
        {"name": "Ars Technica",      "url": "https://feeds.arstechnica.com/arstechnica/index"},
        {"name": "Dev.to 社区",       "url": "https://dev.to/feed"},
        {"name": "The Register",      "url": "https://www.theregister.com/headlines.atom"},
        {"name": "Lobsters",          "url": "https://lobste.rs/rss"},
    ],
    "🌍 全球科技": [
        {"name": "The Verge",         "url": "https://www.theverge.com/rss/index.xml"},
        {"name": "BBC 科技频道",      "url": "http://feeds.bbci.co.uk/news/technology/rss.xml"},
        {"name": "Wired 杂志",        "url": "https://www.wired.com/feed/rss"},
        {"name": "TechCrunch",        "url": "https://techcrunch.com/feed/"},
        {"name": "ZDNet",             "url": "https://www.zdnet.com/news/rss.xml"},
        {"name": "The Next Web",      "url": "https://thenextweb.com/feed"},
    ],
    "💰 财经与商业": [
        {"name": "CNBC 头条",         "url": "https://www.cnbc.com/id/100003114/device/rss/rss.html"},
        {"name": "BBC 财经频道",      "url": "http://feeds.bbci.co.uk/news/business/rss.xml"},
        {"name": "路透社商业",        "url": "https://www.reutersagency.com/feed/?best-topics=business-finance&post_type=best"},
        {"name": "MarketWatch 头条",  "url": "https://feeds.marketwatch.com/marketwatch/topstories"},
        {"name": "卫报商业版",        "url": "https://www.theguardian.com/business/rss"},
        {"name": "NPR 财经",          "url": "https://feeds.npr.org/1017/rss.xml"},
    ],
}

CATEGORY_ORDER = list(RSS_SOURCES.keys())

# ============================================================
# 工具函数
# ============================================================

def _strip_html(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r"<[^>]+>", "", text)
    clean = re.sub(r"&[a-z]+;", " ", clean)
    clean = re.sub(r"\s+", " ", clean)
    return clean.strip()


def _make_id(entry: dict) -> str:
    raw = (entry.get("link", "") or entry.get("title", "")).encode()
    return hashlib.md5(raw).hexdigest()[:12]


def fetch_all_feeds() -> list[dict]:
    """抓取所有 RSS 源"""
    articles: list[dict] = []

    for category, sources in RSS_SOURCES.items():
        for src in sources:
            try:
                print(f"  📡 {src['name']}...", end=" ", flush=True)
                resp = requests.get(src["url"], timeout=20, headers={
                    "User-Agent": "Mozilla/5.0 (compatible; NewsBrief/2.0)"
                })
                resp.raise_for_status()
                feed = feedparser.parse(resp.content)

                count = 0
                for entry in feed.entries[:6]:
                    title = (entry.get("title") or "Untitled").strip()
                    link = entry.get("link", "")
                    summary = entry.get("summary") or entry.get("description") or ""
                    summary = _strip_html(summary)[:300]

                    articles.append({
                        "id":        _make_id(entry),
                        "title":     title,
                        "link":      link,
                        "source":    src["name"],
                        "category":  category,
                        "summary":   summary,
                        "published": entry.get("published", ""),
                    })
                    count += 1

                print(f"✓ {count} 条")

            except Exception as e:
                print(f"✗ {e}")
                continue

    return articles


def deduplicate(articles: list[dict]) -> list[dict]:
    """按标题去重"""
    seen: set[str] = set()
    unique: list[dict] = []
    for a in articles:
        key = a["title"].lower()[:80].strip()
        if key and key not in seen:
            seen.add(key)
            unique.append(a)
    print(f"  📊 去重: {len(articles)} → {len(unique)} 条")
    return unique


def filter_seen(articles: list[dict]) -> list[dict]:
    """过滤已推送的 URL"""
    today = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d")

    seen_data: dict = {"date": "", "urls": []}
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                seen_data = json.load(f)
        except (json.JSONDecodeError, IOError):
            pass

    if seen_data.get("date") != today:
        seen_data = {"date": today, "urls": []}

    seen_urls: set[str] = set(seen_data.get("urls", []))
    fresh = [a for a in articles if a["link"] not in seen_urls]

    for a in articles:
        seen_urls.add(a["link"])

    updated = {"date": today, "urls": list(seen_urls)[-500:]}
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)

    print(f"  🔍 过滤已推送: {len(articles)} → {len(fresh)} 条新内容")
    return fresh


# ============================================================
# AI 摘要（按分类，全中文风格）
# ============================================================

# 各分类专属提示词
CATEGORY_PROMPTS = {
    "🤖 AI 人工智能": """你是一位 AI 领域资深编辑。请从以下 AI / 人工智能相关的 RSS 资讯中，精选 **4–6 条** 最重要的新闻撰写简报。

要求：
1. 每条新闻格式如下：
   **中文标题（可保留关键英文术语）**
   > 2–3 句中文深度解读：要点出技术突破的核心、对行业的潜在影响、与竞品或历史背景的关联。公司名、模型名、论文名保留英文原文。
   🔗 [来源](url)

2. 排版清爽，每条之间留一个空行
3. 文末附统计行：`> 📊 本分类共抓取 X 条，精选 Y 条`

输出纯中文，只保留必要的英文专业术语。直接输出内容，不额外说明。""",

    "💻 编程与技术": """你是一位开发者社区主编。请从以下编程 / 技术开发相关的 RSS 资讯中，精选 **4–6 条** 最重要的新闻撰写简报。

要求：
1. 每条新闻格式如下：
   **中文标题（可保留关键英文术语）**
   > 2–3 句中文深度解读：要点出技术选型的意义、对开发者生态的影响、与现有方案的对比。语言名、框架名、工具名保留英文原文。
   🔗 [来源](url)

2. 排版清爽，每条之间留一个空行
3. 文末附统计行：`> 📊 本分类共抓取 X 条，精选 Y 条`

输出纯中文，只保留必要的英文专业术语。直接输出内容，不额外说明。""",

    "🌍 全球科技": """你是一位科技媒体主编。请从以下全球科技 / 互联网相关的 RSS 资讯中，精选 **4–6 条** 最重要的新闻撰写简报。

要求：
1. 每条新闻格式如下：
   **中文标题（可保留关键英文术语）**
   > 2–3 句中文深度解读：要点出事件背后的产业逻辑、监管/竞争格局变化、对消费者和行业的影响。公司名、产品名保留英文原文。
   🔗 [来源](url)

2. 排版清爽，每条之间留一个空行
3. 文末附统计行：`> 📊 本分类共抓取 X 条，精选 Y 条`

输出纯中文，只保留必要的英文专业术语。直接输出内容，不额外说明。""",

    "💰 财经与商业": """你是一位财经科技主编。请从以下财经 / 商业 / 科技金融相关的 RSS 资讯中，精选 **4–6 条** 最重要的新闻撰写简报。

要求：
1. 每条新闻格式如下：
   **中文标题（可保留关键英文术语）**
   > 2–3 句中文深度解读：要点出市场影响、公司战略意图、行业趋势信号。公司名、指数名、货币名保留英文原文。
   🔗 [来源](url)

2. 排版清爽，每条之间留一个空行
3. 文末附统计行：`> 📊 本分类共抓取 X 条，精选 Y 条`

输出纯中文，只保留必要的英文专业术语。直接输出内容，不额外说明。""",
}


def generate_category_summary(articles: list[dict], category: str) -> str:
    """为单个分类生成摘要"""
    system_prompt = CATEGORY_PROMPTS.get(category, CATEGORY_PROMPTS["🌍 全球科技"])

    items_text: list[str] = []
    for i, a in enumerate(articles, 1):
        items_text.append(
            f"{i}. {a['title']}\n"
            f"   来源: {a['source']} | {a['link']}\n"
            f"   原文摘要: {a['summary'][:200]}"
        )
    feed_text = "\n\n".join(items_text)

    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"以下是「{category}」分类下的今日 RSS 新闻，请精选摘要：\n\n{feed_text}"},
            ],
            temperature=0.6,
            max_tokens=2048,
        )
        return response.choices[0].message.content or ""

    except Exception as e:
        print(f"    ❌ DeepSeek API 失败: {e}")
        return _fallback_category(articles, category)


def _fallback_category(articles: list[dict], category: str) -> str:
    """降级纯标题"""
    lines = [f"## ⚠️ AI 摘要暂不可用\n"]
    for a in articles[:5]:
        lines.append(f"- [{a['title']}]({a['link']}) — *{a['source']}*")
    lines.append(f"\n> 📊 本分类共抓取 {len(articles)} 条")
    return "\n".join(lines)


# ============================================================
# 飞书推送（分类卡片）
# ============================================================

CATEGORY_COLORS = {
    "🤖 AI 人工智能": "purple",
    "💻 编程与技术": "green",
    "🌍 全球科技": "blue",
    "💰 财经与商业": "orange",
}


def push_category_card(category: str, markdown: str, article_count: int, source_count: int) -> bool:
    """推送单个分类的卡片到飞书"""
    now = datetime.now(BEIJING_TZ)
    date_str = now.strftime("%Y年%m月%d日")
    time_str = now.strftime("%H:%M")

    color = CATEGORY_COLORS.get(category, "blue")

    payload = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {
                    "content": f"{category} · {date_str}",
                    "tag": "plain_text",
                },
                "template": color,
            },
            "elements": [
                {
                    "tag": "markdown",
                    "content": markdown,
                },
                {"tag": "hr"},
                {
                    "tag": "note",
                    "elements": [
                        {
                            "tag": "plain_text",
                            "content": (
                                f"⏰ {time_str} 北京时间 | "
                                f"📡 {source_count} 个源 · {article_count} 条候选 | "
                                f"🤖 DeepSeek 摘要"
                            ),
                        }
                    ],
                },
            ],
        },
    }

    try:
        resp = requests.post(
            FEISHU_WEBHOOK,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=15,
        )
        result = resp.json()
        if result.get("code") == 0:
            return True
        else:
            print(f"    ⚠️ 飞书返回异常: {result}")
            return False
    except Exception as e:
        print(f"    ❌ 推送失败: {e}")
        return False


# ============================================================
# 主流程
# ============================================================

def main() -> None:
    print("=" * 60)
    print(
        f"🚀 每日新闻简报 · 启动\n"
        f"   北京时间: {datetime.now(BEIJING_TZ).strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"   模式: 按分类 → 四次推送"
    )
    print("=" * 60)

    # 参数校验
    if not DEEPSEEK_API_KEY:
        print("❌ 缺少环境变量 DEEPSEEK_API_KEY")
        sys.exit(1)
    if not FEISHU_WEBHOOK:
        print("❌ 缺少环境变量 FEISHU_WEBHOOK")
        sys.exit(1)

    # ── 1. 抓取 ──
    print("\n📡 步骤 1/4: 抓取 RSS 源")
    articles = fetch_all_feeds()
    if not articles:
        print("❌ 未能抓取到任何文章，退出")
        sys.exit(1)
    print(f"   📦 总计抓取: {len(articles)} 条")

    # ── 2. 去重 & 过滤 ──
    print("\n🔍 步骤 2/4: 去重与过滤")
    articles = deduplicate(articles)
    articles = filter_seen(articles)

    if not articles:
        print("📭 今日无新内容，跳过全部推送")
        sys.exit(0)

    # 按分类分组
    grouped: dict[str, list[dict]] = {}
    for a in articles:
        grouped.setdefault(a["category"], []).append(a)

    print(f"   📂 分类分布: { {k: len(v) for k, v in grouped.items()} }")

    # ── 3. 逐分类摘要 + 推送 ──
    print("\n🤖📤 步骤 3/4: 逐分类摘要 & 推送")

    success_count = 0
    for category in CATEGORY_ORDER:
        cat_articles = grouped.get(category, [])
        if not cat_articles:
            print(f"\n  ⏭️  {category}: 无内容，跳过")
            continue

        source_count = len(RSS_SOURCES.get(category, []))

        # 摘要
        print(f"\n  📝 {category} ({len(cat_articles)} 条) → DeepSeek 摘要...")
        summary = generate_category_summary(cat_articles, category)
        print(f"     ✅ 摘要完成 ({len(summary)} 字符)")

        # 推送
        print(f"  📤 {category} → 飞书推送...")
        ok = push_category_card(category, summary, len(cat_articles), source_count)
        if ok:
            print(f"     ✅ 推送成功")
            success_count += 1
        else:
            print(f"     ⚠️ 推送失败")

        # 飞书机器人有速率限制，间隔 2 秒
        if category != CATEGORY_ORDER[-1]:
            _time.sleep(2)

    # ── 汇总 ──
    print("\n" + "=" * 60)
    total_cats = len([c for c in CATEGORY_ORDER if c in grouped])
    print(
        f"🏁 完成 — "
        f"{success_count}/{total_cats} 个分类推送成功 | "
        f"{len(articles)} 条新内容"
    )
    print("=" * 60)

    if success_count == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
