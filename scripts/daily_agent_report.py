"""每日新闻简报：抓取 Bing 搜索真实结果，交给 DeepSeek 归纳成规整报告。

流程：
    1. 用 Bing RSS 抓两批结果（昨日新闻热点 + AI 最新进展），无需 API key。
    2. 把标题/摘要/链接交给 DeepSeek 归纳。
    3. 输出 Markdown 报告：十大热点 + AI 相关最新消息 10 条。

环境变量：
    MODEL_API_KEY   DeepSeek API Key（必填）
    MODEL_BASE_URL  默认 https://api.deepseek.com
    MODEL_NAME      默认 deepseek-v4-flash
    REPORT_DIR      输出目录，默认 reports
"""
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from html import unescape

import httpx
from openai import OpenAI

BASE_URL = os.getenv("MODEL_BASE_URL", "https://api.deepseek.com")
MODEL_NAME = os.getenv("MODEL_NAME", "deepseek-v4-flash")
API_KEY = os.getenv("MODEL_API_KEY")

UA = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36'
    )
}

# 两个搜索主题：(关键词, 结果数)
SEARCH_TOPICS = [
    ("今日 新闻 要闻 热点", 15),
    ("AI 大模型 发布 最新消息", 15),
]


def fetch_bing(query: str, count: int) -> list[dict]:
    """抓取 Bing RSS 并解析出 title/link/snippet。失败返回空列表，不中断。"""
    try:
        r = httpx.get(
            'https://cn.bing.com/search',
            params={'q': query, 'format': 'rss', 'count': count},
            timeout=12,
            follow_redirects=True,
            headers=UA,
        )
        r.raise_for_status()
    except httpx.HTTPError as exc:
        print(f"[warn] 搜索失败（{query}）: {exc}", file=sys.stderr)
        return []

    try:
        root = ET.fromstring(r.content)
    except ET.ParseError as exc:
        print(f"[warn] RSS 解析失败（{query}）: {exc}", file=sys.stderr)
        return []

    items = []
    for entry in root.findall('.//item'):
        title = (entry.findtext('title') or '').strip()
        link = (entry.findtext('link') or '').strip()
        snippet = unescape(re.sub(r'<[^>]+>', '', entry.findtext('description') or '')).strip()
        if title:
            items.append({'title': title, 'link': link, 'snippet': snippet})
        if len(items) >= count:
            break
    return items


def build_context(all_items: dict[str, list[dict]]) -> str:
    """把搜索结果拼成一段结构化文本，喂给模型。"""
    lines = []
    for topic, items in all_items.items():
        lines.append(f"### 主题：{topic}")
        for i, it in enumerate(items, 1):
            lines.append(f"{i}. {it['title']}")
            if it['snippet']:
                lines.append(f"   摘要：{it['snippet'][:120]}")
            if it['link']:
                lines.append(f"   链接：{it['link']}")
        lines.append("")
    return "\n".join(lines)


def build_prompt(context: str, date_label: str) -> str:
    return f"""下面是今日抓取到的真实新闻搜索结果（来自搜索引擎，含标题、摘要、链接）。

{context}

请严格基于以上搜索到的真实内容，写一份《每日新闻简报》，要求：

1. **今日十大热点**：挑选 10 条最重要的热点新闻，每条一行，格式为「标题 —— 链接」。
   只保留有真实链接的条目，不要编造不存在的新闻或链接。
2. **AI 相关最新消息（10 条）**：挑选 10 条与 AI/大模型相关的消息，每条一行，同样格式「标题 —— 链接」。

硬性要求：
- 所有链接必须来自上面提供的搜索结果，禁止自己构造链接。
- 如果某一类凑不满 10 条，就写实际能确认的条数，并注明「本日有效结果 N 条」。
- 用 Markdown 输出，日期标注为 {date_label}。
- 不要输出搜索原文，只输出整理后的简报。"""


def main() -> int:
    if not API_KEY:
        print("::error:: 缺少 MODEL_API_KEY 环境变量", file=sys.stderr)
        return 1

    beijing = timezone(timedelta(hours=8))
    now = datetime.now(beijing)
    date_label = now.strftime("%Y-%m-%d")

    # 1. 抓取
    all_items: dict[str, list[dict]] = {}
    for query, count in SEARCH_TOPICS:
        items = fetch_bing(query, count)
        all_items[query] = items
        print(f"[fetch] 「{query}」 抓到 {len(items)} 条")

    if not any(all_items.values()):
        print("::error:: 两次搜索都失败，无法生成简报", file=sys.stderr)
        return 1

    # 2. 归纳
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    context = build_context(all_items)
    prompt = build_prompt(context, date_label)
    print(f"[agent] 调 {MODEL_NAME} 归纳，上下文 {len(context)} 字符")

    resp = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
    )
    content = resp.choices[0].message.content or ""

    # 3. 输出
    report = (
        f"# 每日新闻简报（{date_label}）\n\n"
        f"> 来源：Bing 实时搜索 · 归纳模型 {MODEL_NAME}\n\n"
        f"{content}\n"
    )
    out_dir = os.getenv("REPORT_DIR", "reports")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "daily_news.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(report)

    print(f"[done] 简报已写入 {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
