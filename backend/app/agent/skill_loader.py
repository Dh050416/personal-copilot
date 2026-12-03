"""Load trusted, repository-owned process instructions for the Supervisor."""

import re
from functools import cache
from pathlib import Path

import yaml

SKILLS_DIR = Path(__file__).resolve().parents[2] / 'skills'


@cache
def load_skill_instructions(name: str) -> str:
    """Validate Agent Skills frontmatter and return only the Markdown instructions."""
    if len(name) > 64 or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name):
        raise ValueError(f'无效的 Skill 名称 {name!r}')
    path = SKILLS_DIR / name / 'SKILL.md'
    content = path.read_text(encoding='utf-8')
    opening, separator, rest = content.partition('\n')
    metadata_text, closing, body = rest.partition('\n---\n')
    if opening != '---' or not separator or not closing or not body.strip():
        raise ValueError(f'{path} 需要 YAML 元数据和非空的执行步骤')
    try:
        metadata = yaml.safe_load(metadata_text)
    except yaml.YAMLError as exc:
        raise ValueError(f'{path} 的 YAML 元数据无效') from exc
    if not isinstance(metadata, dict) or metadata.get('name') != name:
        raise ValueError(f'{path} 的 name 必须与目录名一致')
    description = metadata.get('description')
    if not isinstance(description, str) or not 1 <= len(description.strip()) <= 1024:
        raise ValueError(f'{path} 需要有效的 description')
    return body.strip()
