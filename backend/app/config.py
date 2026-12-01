from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / '.env', extra='ignore')
    data_dir: Path = BACKEND_DIR / 'data'
    # 业务数据库连接串（SQLAlchemy 方言）。切 PostgreSQL 后由 DATABASE_URL 决定，
    # 默认指向本地 Docker 的 pgvector/pg16（开发环境）；生产在 .env 里覆盖为容器内网地址。
    # 注意：Windows 本机 localhost 优先解析到 IPv6 ::1，而 Docker 只映射 IPv4 0.0.0.0，
    # 写 localhost 会连不上（同 Langfuse 的坑），必须写 127.0.0.1。
    database_url: str = 'postgresql+asyncpg://postgres:123456@127.0.0.1:5432/PersonManager'
    # LangGraph checkpoint 连接串。checkpoint-postgres 用 psycopg（同步方言），
    # 与业务库的 asyncpg 方言不同，故单独一个 URL。生产覆盖为容器内网地址。
    checkpoint_url: str = 'postgresql://postgres:123456@127.0.0.1:5432/PersonManager'
    # 测试专用库：pytest fixture 用它建表/清表，避免污染开发库。仅测试环境使用。
    test_database_url: str = 'postgresql+asyncpg://postgres:123456@127.0.0.1:5432/PersonManager_test'
    # Redis 连接串（工具结果缓存）。留空则回退到进程内内存缓存（单实例够用）；
    # 生产多实例/多 worker 需共享缓存时配置为 redis://host:6379/0。
    # 注意：Windows 本机也用 127.0.0.1 而非 localhost（同 DATABASE_URL 的 IPv6 坑）。
    redis_url: str = ''
    model_provider: Literal['openai_compatible'] = 'openai_compatible'
    model_api_key: str = 'local'
    model_base_url: str = 'http://127.0.0.1:11434/v1'
    model_name: str = 'qwen3:8b'
    allow_cloud_model: bool = False
    intent_model_name: str = ''
    review_model_name: str = ''
    vision_model_name: str = ''
    vision_model_base_url: str = ''
    vision_model_api_key: str = Field(default='', repr=False)
    vision_model_timeout_seconds: float = Field(default=45, gt=0)
    speech_asr_base_url: str = ''
    speech_asr_api_key: str = Field(default='', repr=False)
    speech_asr_timeout_seconds: float = Field(default=30, gt=0)
    # ----- RAG embedding（向量化）配置：与 chat 模型完全独立 -----
    # 默认使用硅基流动 Qwen3-VL Embedding，4096 维，与当前数据库向量列一致。
    # EMBEDDING_API_KEY 与聊天模型 MODEL_API_KEY 独立配置；文档内容会发送至该服务。
    embedding_base_url: str = 'https://api.siliconflow.cn/v1'
    embedding_model_name: str = 'Qwen/Qwen3-VL-Embedding-8B'
    embedding_revision: str = 'v1'  # Change whenever weights or embedding preprocessing change.
    embedding_api_key: str = ''
    # 单次 /embeddings 请求的批大小（一次向量化多少块，减少网络往返）
    embedding_batch_size: int = Field(default=16, ge=1, le=128)
    max_steps: int = Field(default=8, ge=1, le=30)
    max_tokens: int = Field(default=20000, ge=512)
    model_output_tokens: int = Field(default=1500, ge=128)
    model_timeout_seconds: float = Field(default=180, gt=0)
    run_timeout_seconds: float = Field(default=120, gt=0)
    tool_timeout_seconds: float = Field(default=15, gt=0)
    approval_ttl_seconds: int = Field(default=86400, gt=0)
    # 运行时治理：每次 run 的工具调用硬上限（成本护栏，跨审批续跑累计）
    max_tool_calls_per_run: int = Field(default=20, ge=1, le=500)
    # 模型调用失败重试次数（指数退避：backoff * 2^attempt）
    model_retries: int = Field(default=2, ge=0, le=5)
    retry_backoff_seconds: float = Field(default=0.5, gt=0)
    # 工具执行失败自动重试次数（指数退避：backoff * 2^attempt；0=禁用）。
    # 只重试瞬时错误（超时/显式 retryable），参数校验与确定性业务失败不重试；
    # 重试复用同一 tool call id → 幂等键不变 → 写工具查重兜底，不会重复建卡。
    tool_retries: int = Field(default=2, ge=0, le=5)
    # 上下文卫生：工具结果回喂模型前的治理（防上下文爆炸）
    context_max_chars: int = Field(default=2000, ge=100, le=20000,
                                   description='单条工具结果文本字符上限，超长截断并提示分页。')
    context_max_lines: int = Field(default=40, ge=5, le=200,
                                   description='单条工具结果文本行数上限，超行保留前 N 行。')
    # 对话历史滑动窗口：续轮时保留最近 N 条原始消息，更早的普通文本消息压入递进摘要。
    # 0 或负数 = 不启用摘要（退化为旧的全量截断）。
    history_window_size: int = Field(default=10, ge=0, le=100,
                                     description='滑动窗口保留的最近消息条数；超出的文本消息增量合并进摘要。')
    summary_max_chars: int = Field(default=4000, ge=500, le=20000,
                                   description='单条对话摘要文本字符上限，超长截断（保留尾部）。')
    # ----- RAG 分块参数：结构感知 + 递归字符 + 重叠 -----
    chunk_size: int = Field(default=400, ge=100, le=2000,
                            description='分块目标字符数；太小语义不完整，太大稀释检索精度。')
    chunk_overlap: int = Field(default=50, ge=0, le=500,
                               description='相邻块重叠字符数（约块大小10-15%），防止边界信息被切断。')
    tool_result_cache_ttl: int = Field(default=300, ge=0, le=86400,
                                       description='查询工具结果缓存秒数；0=禁用缓存。')
    nlu_threshold: float = Field(default=0.82, ge=0, le=1)
    nlu_margin: float = Field(default=0.18, ge=0, le=1)
    nlu_min_coverage: float = Field(default=0.90, ge=0, le=1)
    routing_timeout_seconds: float = Field(default=20, gt=0)
    parameter_retries: int = Field(default=1, ge=0, le=3)
    classification_threshold: float = Field(default=0.85, ge=0, le=1)
    classification_max_batches: int = Field(default=5, ge=1, le=50)
    sensitive_terms: list[str] = ['密码', '验证码', '密钥', '转账', '付款', '删除', '清空', '绕过', '免确认']
    # 允许访问后端的前端来源（CORS）。部署到非默认端口或域名时必须配置，
    # 环境变量用 JSON 数组：CORS_ORIGINS=["http://example.com:5173"]
    cors_origins: list[str] = ['http://127.0.0.1:5173', 'http://localhost:5173']

    # ----- Langfuse 可观测性（可选）-----
    # 三个变量都留空时追踪整体关闭，对主流程零影响、零网络请求。
    # 自托管时 host 必须写 127.0.0.1 而不是 localhost：
    # 本机 localhost 优先解析到 IPv6 ::1，而 ::1:3000 被 dllhost.exe 占着，会连不上。
    langfuse_public_key: str = ''
    langfuse_secret_key: str = ''
    langfuse_host: str = 'http://127.0.0.1:3000'

    @model_validator(mode='after')
    def privacy_boundary(self):
        for name, url in (('MODEL_BASE_URL', self.model_base_url),
                          ('VISION_MODEL_BASE_URL', self.vision_model_base_url),
                          ('SPEECH_ASR_BASE_URL', self.speech_asr_base_url)):
            if name != 'MODEL_BASE_URL' and not url:
                continue
            endpoint = urlparse(url)
            if endpoint.scheme not in {'http', 'https'} or not endpoint.hostname:
                raise ValueError(f'{name} 必须是 http(s) URL')
            if endpoint.hostname not in {'127.0.0.1', 'localhost', '::1'} and not self.allow_cloud_model:
                raise ValueError('使用云端模型需显式设置 ALLOW_CLOUD_MODEL=true')
        if self.vision_model_base_url and not self.vision_model_api_key:
            raise ValueError('设置 VISION_MODEL_BASE_URL 时需同时设置 VISION_MODEL_API_KEY')
        if self.speech_asr_base_url and not self.speech_asr_api_key:
            raise ValueError('设置 SPEECH_ASR_BASE_URL 时需同时设置 SPEECH_ASR_API_KEY')
        return self


settings = Settings()
