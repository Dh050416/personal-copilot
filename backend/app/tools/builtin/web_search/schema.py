from pydantic import BaseModel, Field

from app.schemas import StrictModel


class WebSearchArgs(StrictModel):
    """web_search 参数：保留用户搜索原意，max_results 控制返回条数。"""
    query: str = Field(min_length=1, max_length=300,
                       description='搜索关键词，尽量保留用户原意（中文英文均可），不要自行添加多余修饰词。')
    max_results: int = Field(default=5, ge=1, le=10, strict=True,
                             description='返回结果条数上限。')


class WebSearchItem(BaseModel):
    title: str
    url: str
    snippet: str


class WebSearchResult(BaseModel):
    """web_search 输出契约：搜索词、结果数、条目列表与来源。"""
    query: str
    count: int
    provider: str
    items: list[WebSearchItem]
