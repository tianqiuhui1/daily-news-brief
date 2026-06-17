#!/usr/bin/env python3
"""
Daily News Brief — RSS 聚合 + DeepSeek 摘要 + 飞书推送
每天 9:30 北京时间通过 GitHub Actions 自动运行
"""

import os
import sys
import json
import re
import hashlib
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

# 北京时间
BEIJING_TZ = timezone(timedelta(hours=8))

# DeepSeek 客户端
client = OpenAI(
    api_key=DEEPSEEK_API_KEY,
    base_url="https://api.deepseek.com",
)

# ============================================================
# RSS 订阅源
# ============================================================

RSS_SOURCES: dict[str, list[dict]] = {
    "🤖 AI": [
        {"name": "OpenAI Blog",       "url": "https://openai.com/news/rss.xml"},
        {"name": "Google DeepMind",   "url": "https://deepmind.google/blog/rss.xml"},
        {"name": "HuggingFace Blog",  "url": "https://huggingface.co/blog/feed.xml"},
        {"name": "MIT Tech Review",   "url": "https://www.technologyreview.com/feed/"},
    ],
    "💻 编程": [
        {"name": "Hacker News",       "url": "https://hnrss.org/frontpage"},
        {"name": "GitHub Blog",       "url": "https://github.blog/feed/"},
        {"name": "Ars Technica",      "url": "https://feeds.arstechnica.com/arstechnica/index"},
    ],
    "🌍 全球科技": [
        {"name": "The Verge",         "url": "https://www.theverge.com/rss/index.xml"},
        {"name": "BBC Technology",    "url": "http://feeds.bbci.co.uk/news/technology/rss.xml"},
        {"name": "Wired",             "url": "https://www.wired.com/feed/rss"},
    ],
    "💰 财经": [
        {"name": "CNBC Top News",     "url": "https://www.cnbc.com/id/100003114/device/rss/rss.html"},
        {"name": "BBC Business",      "url": "http://feeds.bbci.co.uk/news/business/rss.xml"},
        {"name": "Reuters Business",  "url": "https://www.reutersagency.com/feed/?best-topics=business-finance&post_type=best"},
    ],
}

# ============================================================
# 工具函数
# ============================================================

def _strip_html(text: str) -> str:
    """去除 HTML 标签，合并空白"""
    if not text:
        return ""
    clean = re.sub(r"<[^>]+>", "", text)
    clean = re.sub(r"&[a-z]+;", " ", clean)
    clean = re.sub(r"\s+", " ", clean)
    return clean.strip()


def _make_id(entry: dict) -> str:
    """为文章生成短 ID"""
    raw = (entry.get("link", "") or entry.get("title", "")).encode()
    return hashlib.md5(raw).hexdigest()[:12]


def fetch_all_feeds() -> list[dict]:
    """抓取所有 RSS 源，返回文章列表"""
    articles: list[dict] = []

    for category, sources in RSS_SOURCES.items():
        for src in sources:
            try:
                print(f"  📡 {src['name']}...", end=" ", flush=True)

                # 先通过 requests 获取（带超时），再交给 feedparser 解析
                resp = requests.get(src["url"], timeout=20, headers={
                    "User-Agent": "Mozilla/5.0 (compatible; NewsBrief/1.0)"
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
    """过滤过去 3 天内已推送的，并将新 URL 写入 seen.json"""
    today = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d")

    seen_data: dict = {"date": "", "urls": []}
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                seen_data = json.load(f)
        except (json.JSONDecodeError, IOError):
            pass

    # 跨天重置
    if seen_data.get("date") != today:
        seen_data = {"date": today, "urls": []}

    seen_urls: set[str] = set(seen_data.get("urls", []))

    fresh = [a for a in articles if a["link"] not in seen_urls]

    # 更新已见
    for a in articles:
        seen_urls.add(a["link"])

    # 只保留最近 500 条
    updated = {
        "date": today,
        "urls": list(seen_urls)[-500:],
    }
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)

    print(f"  🔍 过滤已推送: {len(articles)} → {len(fresh)} 条新内容")
    return fresh


# ============================================================
# AI 摘要
# ============================================================

SYSTEM_PROMPT = """你是一位资深科技与财经新闻主编。你的任务是从 RSS 资讯中精选最重要的内容，用中英双语撰写每日简报。

要求：
1. 从所有候选中 **精选 10–15 条** 最重要的新闻，按类别分组
2. **每条格式**：
   ```
   **英文标题（加粗）**
   > 2–3 句中文深度解读：不仅复述事实，还要点出背景、趋势、行业影响。关键术语、公司名、产品名保留英文原文。
   🔗 [来源名称](url)
   ```
3. **类别顺序**：🤖 AI → 💻 编程 → 🌍 全球科技 → 💰 财经
4. 同一事件多源报道 → 合并为一条
5. 文末附统计：`> 📊 今日共抓取 X 条，精选 Y 条`

只输出简报内容，不要额外说明。"""


def generate_summary(articles: list[dict]) -> str:
    """调用 DeepSeek 生成精选摘要"""

    # 组装输入
    items_text: list[str] = []
    for i, a in enumerate(articles, 1):
        items_text.append(
            f"{i}. [{a['category']}] {a['title']}\n"
            f"   来源: {a['source']} | {a['link']}\n"
            f"   原文: {a['summary'][:200]}"
        )
    feed_text = "\n\n".join(items_text)

    try:
        print(f"  🤖 DeepSeek 摘要中（{len(articles)} 条 → 10-15 条精选）...")

        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"今日新闻候选列表：\n\n{feed_text}"},
            ],
            temperature=0.6,
            max_tokens=4096,
        )

        summary = response.choices[0].message.content or ""
        print(f"  ✅ 摘要完成 ({len(summary)} 字符)")
        return summary

    except Exception as e:
        print(f"  ❌ DeepSeek API 失败: {e}")
        return _fallback_summary(articles)


def _fallback_summary(articles: list[dict]) -> str:
    """降级：纯标题列表"""
    lines = ["## ⚠️ AI 摘要暂不可用，今日标题汇总\n"]

    by_cat: dict[str, list] = {}
    for a in articles:
        by_cat.setdefault(a["category"], []).append(a)

    for cat, items in by_cat.items():
        lines.append(f"### {cat}\n")
        for a in items[:5]:
            lines.append(f"- [{a['title']}]({a['link']}) — *{a['source']}*")
        lines.append("")

    return "\n".join(lines)


# ============================================================
# 飞书推送
# ============================================================

def push_to_feishu(markdown: str) -> bool:
    """推送富文本卡片到飞书 webhook"""
    now = datetime.now(BEIJING_TZ)
    date_str = now.strftime("%Y年%m月%d日")
    time_str = now.strftime("%H:%M")

    payload = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {
                    "content": f"📰 每日科技简报 · {date_str}",
                    "tag": "plain_text",
                },
                "template": "blue",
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
                                f"🤖 DeepSeek 摘要 | "
                                f"📡 13 个精选 RSS 源 | "
                                f"零人工干预"
                            ),
                        }
                    ],
                },
            ],
        },
    }

    try:
        print("  📤 推送到飞书...")
        resp = requests.post(
            FEISHU_WEBHOOK,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=15,
        )
        result = resp.json()

        if result.get("code") == 0:
            print("  ✅ 飞书推送成功")
            return True
        else:
            print(f"  ⚠️ 飞书返回异常: {result}")
            return False

    except Exception as e:
        print(f"  ❌ 推送失败: {e}")
        return False


# ============================================================
# 主流程
# ============================================================

def main() -> None:
    print("=" * 60)
    print(
        f"🚀 每日新闻简报 · 启动\n"
        f"   北京时间: {datetime.now(BEIJING_TZ).strftime('%Y-%m-%d %H:%M:%S')}"
    )
    print("=" * 60)

    # --- 参数校验 ---
    if not DEEPSEEK_API_KEY:
        print("❌ 缺少环境变量 DEEPSEEK_API_KEY")
        sys.exit(1)
    if not FEISHU_WEBHOOK:
        print("❌ 缺少环境变量 FEISHU_WEBHOOK")
        sys.exit(1)

    # --- 1. 抓取 RSS ---
    print("\n📡 步骤 1/4: 抓取 RSS 源")
    articles = fetch_all_feeds()
    if not articles:
        print("❌ 未能抓取到任何文章，退出")
        sys.exit(1)
    print(f"   总计: {len(articles)} 条")

    # --- 2. 去重 & 过滤 ---
    print("\n🔍 步骤 2/4: 去重与过滤")
    articles = deduplicate(articles)
    articles = filter_seen(articles)

    if not articles:
        print("📭 今日无新内容，跳过推送")
        sys.exit(0)

    # --- 3. AI 摘要 ---
    print("\n🤖 步骤 3/4: DeepSeek 生成摘要")
    summary = generate_summary(articles)

    # --- 4. 飞书推送 ---
    print("\n📤 步骤 4/4: 飞书推送")
    success = push_to_feishu(summary)

    print("\n" + "=" * 60)
    print(f"🏁 {'✅ 完成' if success else '⚠️ 部分失败'}")
    print("=" * 60)


if __name__ == "__main__":
    main()
