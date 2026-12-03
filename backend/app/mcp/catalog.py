"""Validate the checked-in catalog with `python -m app.mcp.catalog`."""

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import Field, HttpUrl, ValidationError, model_validator

from app.schemas import StrictModel

CATALOG_PATH = Path(__file__).with_name('catalog.yaml')
ServerId = Annotated[str, Field(pattern=r'^[a-z0-9]+(?:-[a-z0-9]+)*$', max_length=48)]
CredentialRef = Annotated[str, Field(pattern=r'^env:[A-Z_][A-Z0-9_]*$')]
ToolName = Annotated[str, Field(min_length=1, max_length=128)]
Scope = Annotated[str, Field(min_length=1, max_length=128)]


class MCPToolPolicy(StrictModel):
    effect: Literal['read', 'write']
    scopes: list[Scope] = Field(default_factory=list)

    @model_validator(mode='after')
    def require_write_scope(self):
        if self.effect == 'write' and not self.scopes:
            raise ValueError('MCP 写工具必须声明授权范围')
        return self


class MCPServerConfig(StrictModel):
    id: ServerId
    endpoint: HttpUrl
    transport: Literal['streamable_http'] = 'streamable_http'
    enabled: bool = False
    credential_ref: CredentialRef | None = None
    tools: dict[ToolName, MCPToolPolicy] = Field(default_factory=dict)

    @model_validator(mode='after')
    def validate_server_policy(self):
        if self.endpoint.username is not None or self.endpoint.password is not None:
            raise ValueError('MCP 地址内不能放凭据，请使用 credential_ref')
        if self.enabled and not self.tools:
            raise ValueError('启用 MCP 服务前必须声明可调用的工具')
        return self


class MCPCatalog(StrictModel):
    servers: list[MCPServerConfig]

    @model_validator(mode='after')
    def validate_unique_ids(self):
        if len({server.id for server in self.servers}) != len(self.servers):
            raise ValueError('MCP 服务 ID 不能重复')
        return self


def load_catalog(path: Path = CATALOG_PATH) -> MCPCatalog:
    return MCPCatalog.model_validate(yaml.safe_load(path.read_text(encoding='utf-8')))


if __name__ == '__main__':
    try:
        catalog = load_catalog()
    except ValidationError as exc:
        details = '\n'.join(
            f'{".".join(map(str, item["loc"])) or "catalog"} - {item["msg"]}'
            for item in exc.errors(include_input=False, include_url=False)
        )
        raise SystemExit(details) from None
    except (OSError, yaml.YAMLError):
        raise SystemExit('MCP 目录文件无法读取或 YAML 格式有误') from None
    print(f'MCP catalog valid ({len(catalog.servers)} servers)')
