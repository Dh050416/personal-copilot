# MCP 接入目录

- `clients/` 放连接外部 MCP 服务和适配工具契约的代码。
- `servers/` 放向外部开放 PersonalCopilot 能力的 MCP 服务。
- `catalog.yaml` 存放可接入的外部服务和工具清单，配置由 `catalog.py` 校验。

在 `backend` 目录运行 `python -m app.mcp.catalog` 检查配置。目录示例：

```yaml
servers:
  - id: weather
    endpoint: https://example.invalid/mcp
    transport: streamable_http
    enabled: false
    credential_ref: env:WEATHER_MCP_TOKEN
    tools:
      get_forecast:
        effect: read
        scopes: [weather:read]
```

当前目录用于声明和验证配置。选择实际服务后，再由客户端读取已启用的条目并适配到工具注册表。更多约定见 [工具与 MCP 接入规范](../../../docs/tool-plugin-architecture.md)。
