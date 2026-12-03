"""Fetch and parse Bing RSS results independently of LangGraph."""

import re
import xml.etree.ElementTree as ET
from html import unescape

import httpx

from app.errors import ToolError
from app.tools.builtin.web_search.schema import WebSearchArgs, WebSearchItem, WebSearchResult


async def search(args: WebSearchArgs) -> WebSearchResult:
    try:
        async with httpx.AsyncClient(
            timeout=8,
            follow_redirects=True,
            headers={
                'User-Agent': (
                    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36'
                ),
            },
        ) as client:
            response = await client.get(
                'https://cn.bing.com/search',
                params={'q': args.query, 'format': 'rss', 'count': args.max_results},
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ToolError(
            'SEARCH_UNAVAILABLE',
            f'搜索服务暂时不可用（{exc.__class__.__name__}），请稍后重试。',
            stage='execution',
            retryable=True,
        ) from exc

    try:
        root = ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise ToolError(
            'SEARCH_UNAVAILABLE',
            '搜索服务返回内容无法解析，请稍后重试。',
            stage='execution',
            retryable=True,
        ) from exc

    items = []
    for entry in root.findall('.//item'):
        title = (entry.findtext('title') or '').strip()
        link = (entry.findtext('link') or '').strip()
        snippet = unescape(re.sub(r'<[^>]+>', '', entry.findtext('description') or '')).strip()
        if title:
            items.append(WebSearchItem(title=title, url=link, snippet=snippet))
        if len(items) >= args.max_results:
            break
    if not items:
        raise ToolError(
            'SEARCH_EMPTY',
            f'没有找到与「{args.query}」相关的搜索结果，可换关键词重试。',
            stage='execution',
            retryable=True,
        )
    return WebSearchResult(query=args.query, count=len(items), provider='bing', items=items)
