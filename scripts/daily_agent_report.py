"""每日新闻简报：抓取 tophub.today 热榜真实链接，交给 DeepSeek 归纳成规整报告。

流程：
    1. 抓取 tophub.today 首页 HTML（服务端渲染，含所有热榜节点的标题+真实原文链接）。
    2. 解析综合热点节点（热搜榜/实时热点等）+ AI 节点，每条带真实链接。
    3. 交给 DeepSeek 去重、排序、归纳成十大热点 + AI 消息 10 条。
    4. 输出 Markdown：docs/daily-news.md（每条「标题 —— 真实链接」）。

数据源特点：tophub 每条热点的 href 直接指向原文/搜索详情页（如
s.weibo.com/weibo?q=、zhihu.com/question/xxx），点开即可看到详情，
解决了 Bing RSS 只返回站点首页、点开看不到原文的问题。

环境变量：
    MODEL_API_KEY   DeepSeek API Key（必填）
    MODEL_BASE_URL  默认 https://api.deepseek.com
    MODEL_NAME      默认 deepseek-v4-flash
    REPORT_DIR      输出目录，默认 docs
"""
import os
import re
import sys
from datetime import datetime, timezone, timedelta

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

TOPHUB_URL = "https://tophub.today/"

# 综合热点节点关键词（用于「十大热点」）
HOT_NODE_KEYWORDS = [
    "热搜榜", "热榜", "实时热点", "实时热榜", "热点", "24小时热榜",
    "24h热文榜", "热议榜", "今日话题", "十大热门话题", "热问",
]
# AI 相关节点关键词（用于「AI 最新消息」）
AI_NODE_KEYWORDS = [
    "AI", "人工智能", "AI行业", "大模型", "AI资讯", "AI前沿",
]


def fetch_html(url: str) -> str:
    r = httpx.get(url, headers=UA, timeout=20, follow_redirects=True)
    r.raise_for_status()
    return r.text


def parse_nodes(html: str) -> list[dict]:
    """解析 tophub 首页，返回各热榜节点 [{node, items:[{title, link}]}]。

    每个节点：<span class="cc-cd-sb-st">节点名</span>，下面若干
    <a href=真实链接>…<span class="t">标题</span>…</a>。
    用「节点名 → 下一个节点名」切分片段，逐条提取 (title, link)。
    """
    # 匹配节点标题：cc-cd-sb-st"> … 名称 … </span>（中间有空白/换行）
    node_re = re.compile(r'cc-cd-sb-st">\s*([^<]{1,40}?)\s*</span>', re.S)
    node_matches = list(node_re.finditer(html))

    nodes = []
    for i, m in enumerate(node_matches):
        name = m.group(1).strip()
        start = m.end()  # 节点标题之后的片段开始
        end = node_matches[i + 1].start() if i + 1 < len(node_matches) else len(html)
        segment = html[start:end]

        # 片段内所有 <a href=真实链接>…<span class="t">标题</span>…</a>
        items = []
        for a in re.finditer(r'<a href="(https?://[^"]+)"[^>]*>(.*?)</a>', segment, re.S):
            href = a.group(1)
            inner = a.group(2)
            t = re.search(r'<span class="t">([^<]+)</span>', inner)
            if not t:
                continue
            title = t.group(1).strip()
            if title and href:
                items.append({"title": title, "link": href})
        if items:
            nodes.append({"node": name, "items": items})
    return nodes


def classify_nodes(nodes: list[dict]) -> tuple[list[dict], list[dict]]:
    """把节点分成「综合热点」和「AI 相关」两类，返回各自扁平化的条目列表。"""
    hot_items: list[dict] = []
    ai_items: list[dict] = []
    for n in nodes:
        name = n["node"]
        if any(k in name for k in AI_NODE_KEYWORDS):
            target = ai_items
        elif any(k in name for k in HOT_NODE_KEYWORDS):
            target = hot_items
        else:
            continue
        for it in n["items"]:
            target.append(it)
    return hot_items, ai_items


def dedupe(items: list[dict]) -> list[dict]:
    """按标题去重（保留首个）。"""
    seen = set()
    out = []
    for it in items:
        key = it["title"]
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def build_context(hot_items: list[dict], ai_items: list[dict]) -> str:
    lines = ["### 综合热点（供挑选十大热点）"]
    for i, it in enumerate(hot_items[:60], 1):
        lines.append(f"{i}. {it['title']}")
        lines.append(f"   链接：{it['link']}")
    lines.append("")
    lines.append("### AI 相关（供挑选 10 条 AI 消息）")
    for i, it in enumerate(ai_items[:40], 1):
        lines.append(f"{i}. {it['title']}")
        lines.append(f"   链接：{it['link']}")
    return "\n".join(lines)


def build_prompt(context: str, date_label: str) -> str:
    return f"""下面是今日抓取到的真实热榜数据（来自 tophub.today，含标题和真实原文链接）。

{context}

请严格基于以上真实数据，写一份《每日新闻简报》，要求：

1. **今日十大热点**：从「综合热点」里挑选最重要的 10 条，每条一行，格式为「- 标题 —— 链接」（注意以「- 」开头）。
2. **AI 相关最新消息（10 条）**：从「AI 相关」里挑选 10 条，每条一行，格式为「- 标题 —— 链接」（注意以「- 」开头）。

硬性要求：
- 标题和链接必须原样来自上面提供的数据，禁止编造、禁止替换链接。
- 同类话题只保留最相关的一条，去重。
- 如果某一类凑不满目标条数，就写实际能确认的条数。
- 直接输出两个二级标题（## 今日十大热点、## AI 相关最新消息）及其条目，不要输出总标题和日期（脚本会自动加）。
- 不要输出原始数据清单，只输出整理后的简报。"""


def main() -> int:
    if not API_KEY:
        print("::error:: 缺少 MODEL_API_KEY 环境变量", file=sys.stderr)
        return 1

    beijing = timezone(timedelta(hours=8))
    now = datetime.now(beijing)
    date_label = now.strftime("%Y-%m-%d")

    # 1. 抓取 + 解析
    try:
        html = fetch_html(TOPHUB_URL)
    except httpx.HTTPError as exc:
        print(f"::error:: 抓取 tophub 失败: {exc}", file=sys.stderr)
        return 1

    nodes = parse_nodes(html)
    hot_items, ai_items = classify_nodes(nodes)
    hot_items = dedupe(hot_items)
    ai_items = dedupe(ai_items)
    print(f"[fetch] 解析节点 {len(nodes)} 个，热点 {len(hot_items)} 条，AI {len(ai_items)} 条")

    if not hot_items and not ai_items:
        print("::error:: 未解析到任何热点条目", file=sys.stderr)
        return 1

    # 2. 归纳
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    context = build_context(hot_items, ai_items)
    prompt = build_prompt(context, date_label)
    print(f"[agent] 调 {MODEL_NAME} 归纳，上下文 {len(context)} 字符")

    resp = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
    )
    content = resp.choices[0].message.content or ""

    # 3. 输出（脚本固定加标题+来源，模型只输出两个章节）
    report = (
        f"# 每日新闻简报（{date_label}）\n\n"
        f"> 来源：今日热榜 tophub.today 实时抓取 · 归纳模型 {MODEL_NAME}\n\n"
        f"{content.strip()}\n"
    )
    out_dir = os.getenv("REPORT_DIR", "docs")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "daily-news.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(report)

    print(f"[done] 简报已写入 {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
