import pytest
from pydantic import ValidationError

from app.mcp.catalog import MCPCatalog, load_catalog


def test_mcp_catalog_validates_yaml_and_tool_policy(tmp_path):
    load_catalog()
    path = tmp_path / 'catalog.yaml'
    path.write_text(
        'servers:\n'
        '  - id: weather\n'
        '    endpoint: https://example.invalid/mcp\n'
        '    enabled: true\n'
        '    credential_ref: env:WEATHER_MCP_TOKEN\n'
        '    tools:\n'
        '      get_forecast:\n'
        '        effect: read\n',
        encoding='utf-8',
    )
    [server] = load_catalog(path).servers
    assert server.enabled and server.tools['get_forecast'].effect == 'read'
    assert server.credential_ref == 'env:WEATHER_MCP_TOKEN'


@pytest.mark.parametrize(('updates', 'error'), [
    ({'endpoint': 'https://user:password@example.invalid/mcp'}, 'credential_ref'),
    ({'enabled': True}, '必须声明可调用的工具'),
    ({'credential_ref': 'plain-secret'}, 'pattern'),
    ({'tools': {'delete_entry': {'effect': 'write'}}}, '必须声明授权范围'),
])
def test_mcp_catalog_rejects_invalid_entries(updates, error):
    server = {'id': 'weather', 'endpoint': 'https://example.invalid/mcp', **updates}
    with pytest.raises(ValidationError, match=error):
        MCPCatalog.model_validate({'servers': [server]})


def test_mcp_catalog_rejects_duplicate_server_ids():
    server = {'id': 'weather', 'endpoint': 'https://example.invalid/mcp'}
    with pytest.raises(ValidationError, match='不能重复'):
        MCPCatalog.model_validate({'servers': [server, server]})
