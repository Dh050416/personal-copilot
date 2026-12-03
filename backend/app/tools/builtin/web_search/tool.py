"""Adapt the web search service to the Agent's tool contract."""

from langchain_core.tools import tool

from app.tools.builtin.web_search.schema import WebSearchArgs, WebSearchResult
from app.tools.builtin.web_search.service import search
from app.tools.definitions import ToolDefinition

WEB_SEARCH_DEFINITION = ToolDefinition('web_search', WebSearchResult, cacheable=True)


def build_search_tools(db, embedding_client=None):
    @tool(WEB_SEARCH_DEFINITION.name, args_schema=WebSearchArgs, response_format='content_and_artifact')
    async def web_search(**kwargs):
        """搜索互联网获取实时信息（新闻、攻略、天气、价格、评测、路线等本地账单里没有的外部资料）。

        适合旅游规划、最新消息、产品对比、路线攻略等需要外部信息的查询；
        账单/收支类查询不要用本工具，用 query_bill。结果来自公开网页，注意时效与来源可靠性。
        """
        args = WebSearchArgs.model_validate(kwargs)
        result = await search(args)
        summary = f'搜索「{args.query}」共 {result.count} 条结果（来源：必应）：'
        for item in result.items:
            summary += f'\n- {item.title}｜{item.url}'
            if item.snippet:
                summary += f'｜{item.snippet[:120]}'
        return summary, result

    return [web_search]
