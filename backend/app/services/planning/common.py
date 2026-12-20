"""Planning domain shared helpers."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

DEFAULT_TIMEZONE = 'Asia/Shanghai'
_FENCE_RE = re.compile(r'^```(?:json)?\s*|\s*```$', re.IGNORECASE)


def get_zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(422, '无效的时区') from exc


def strip_fences(content: str) -> str:
    """剥离模型输出里常见的 Markdown 代码围栏。"""
    text = (content or '').strip()
    if text.startswith('```'):
        text = re.sub(r'^```[a-zA-Z0-9_-]*\s*\n?', '', text, count=1)
        if text.rstrip().endswith('```'):
            text = text.rstrip()[:-3]
    return text.strip()


def parse_json_object(content: str) -> dict:
    text = strip_fences(content)
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        start, end = text.find('{'), text.rfind('}')
        if start == -1 or end <= start:
            raise ValueError('模型未返回 JSON 对象') from exc
        try:
            data = json.loads(text[start:end + 1])
        except ValueError as exc2:
            raise ValueError('模型返回的 JSON 无法解析') from exc2
    if not isinstance(data, dict):
        raise ValueError('模型返回的不是 JSON 对象')
    return data


def content_text(response) -> str:
    """兼容 ChatOpenAI 消息对象与直接返回字符串的测试替身。"""
    value = getattr(response, 'content', response)
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                parts.append(str(item.get('text', '')))
            else:
                parts.append(str(item))
        return ''.join(parts)
    return str(value or '')


def parse_when(value, tz: ZoneInfo, *, end_of_day: bool = False) -> datetime | None:
    """解析 ISO 日期/时间（含 Z 或偏移）；纯日期按当地 23:59（或 00:00）处理。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=tz)
    raw = str(value).strip()
    if not raw or raw.lower() in {'null', 'none', '无'}:
        return None
    text = raw.replace('Z', '+00:00')
    try:
        if len(text) == 10 and text[4] == '-' and text[7] == '-':
            day = date.fromisoformat(text)
            clock = time(23, 59) if end_of_day else time(0, 0)
            return datetime.combine(day, clock, tzinfo=tz)
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f'无法解析时间：{raw[:40]}') from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
