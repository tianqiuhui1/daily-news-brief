# 📰 Daily News Brief

每天早上 9:30（北京时间）自动抓取 13 个精选 RSS 源，经由 DeepSeek AI 生成中英双语精要解读，推送到飞书机器人。

## 🏗️ 架构

```
GitHub Actions (UTC 1:30 定时触发)
  │
  ├── 📡 feedparser 抓取 13 个 RSS 源
  ├── 🔍 去重 + 跨天过滤
  ├── 🤖 DeepSeek API 生成双语摘要
  └── 📤 飞书 Webhook 卡片推送
```

## 📡 RSS 源

| 类别 | 来源 |
|------|------|
| 🤖 AI | OpenAI, DeepMind, HuggingFace, MIT Tech Review |
| 💻 编程 | Hacker News, GitHub Blog, Ars Technica |
| 🌍 全球科技 | The Verge, BBC Technology, Wired |
| 💰 财经 | CNBC, BBC Business, Reuters Business |

## 🔧 快速开始

### 1. Fork / Clone

```bash
git clone <repo-url>
cd daily-news-brief
```

### 2. 本地测试

```bash
# 设置环境变量
export DEEPSEEK_API_KEY="sk-xxxx"
export FEISHU_WEBHOOK="https://open.feishu.cn/open-apis/bot/v2/hook/xxxx"

# 安装依赖
pip install -r requirements.txt

# 运行
python main.py
```

### 3. GitHub Actions 部署

在仓库 Settings → Secrets and variables → Actions 中添加两个 Secret：

| Secret | 说明 |
|--------|------|
| `DEEPSEEK_API_KEY` | DeepSeek API Key |
| `FEISHU_WEBHOOK` | 飞书机器人 Webhook 地址 |

推送代码后，Actions 会在每天 UTC 1:30（北京时间 9:30）自动运行。

### 4. 手动触发

在 GitHub 仓库的 Actions 标签页 → Daily News Brief → Run workflow 即可立即测试。

## 📊 成本估算

| 项目 | 消耗 |
|------|------|
| GitHub Actions | 免费（公开仓库无限，私有仓库 2000 分钟/月） |
| DeepSeek API | 约 ¥0.1–0.3 / 天（4K token 输出） |
| 飞书 Webhook | 免费 |
| **月均总成本** | **≈ ¥5–10** |

## ⚙️ 自定义

编辑 `main.py` 中的 `RSS_SOURCES` 字典即可增删 RSS 源。如需调整推送时间，修改 `.github/workflows/daily-brief.yml` 中的 `cron` 表达式。
