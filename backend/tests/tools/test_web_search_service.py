from httpx import AsyncClient, MockTransport, Request, Response

from app.tools import OUTPUT_SCHEMAS, build_tools
from app.tools.builtin.web_search import service
from app.tools.builtin.web_search.schema import WebSearchArgs, WebSearchResult


async def test_web_search_package_preserves_service_and_tool_contract(monkeypatch):
    def bing(request: Request) -> Response:
        assert dict(request.url.params) == {'q': 'Hangzhou weather', 'format': 'rss', 'count': '1'}
        return Response(200, text=(
            '<rss><channel>'
            '<item><title>Forecast</title><link>https://example.com/weather</link>'
            '<description>&lt;b&gt;Sunny&lt;/b&gt;</description></item>'
            '<item><title>Other</title></item>'
            '</channel></rss>'
        ))

    monkeypatch.setattr(service.httpx, 'AsyncClient', lambda **options: AsyncClient(
        transport=MockTransport(bing), **options,
    ))
    args = WebSearchArgs(query='Hangzhou weather', max_results=1)
    expected = await service.search(args)
    assert expected.count == 1 and expected.items[0].snippet == 'Sunny'

    tool = next(tool for tool in build_tools(db=None) if tool.name == 'web_search')
    result = await tool.arun(args.model_dump(), tool_call_id='search')
    assert OUTPUT_SCHEMAS['web_search'] is WebSearchResult
    assert result.artifact == expected
    assert 'https://example.com/weather' in result.content
