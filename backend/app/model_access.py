"""Model clients for the conversational application."""

from urllib.parse import urlparse

from langchain_openai import ChatOpenAI

from app.config import Settings
from app.services.speech import SpeechClient


def create_chat_model(settings: Settings, name: str, *, temperature: float | None = None,
                      max_tokens: int | None = None) -> ChatOpenAI:
    """按当前配置构建一个对话模型实例（管理员运行时配置切换模型时复用）。"""
    return ChatOpenAI(
        model=name,
        api_key=settings.model_api_key,
        base_url=settings.model_base_url,
        temperature=0 if temperature is None else temperature,
        max_tokens=settings.model_output_tokens if max_tokens is None else max_tokens,
        timeout=settings.model_timeout_seconds,
        max_retries=2,
    )


class ModelClients:
    def __init__(self, settings: Settings):
        def chat(name: str, **overrides) -> ChatOpenAI:
            options = {
                'api_key': settings.model_api_key,
                'base_url': settings.model_base_url,
                'temperature': 0,
                'max_tokens': settings.model_output_tokens,
                'timeout': settings.model_timeout_seconds,
                'max_retries': 2,
            }
            return ChatOpenAI(model=name, **(options | overrides))

        self.agent = chat(settings.model_name)
        self.intent = chat(settings.intent_model_name) if settings.intent_model_name else self.agent
        self.review = chat(settings.review_model_name) if settings.review_model_name else self.agent
        self.vision = chat(
            settings.vision_model_name or settings.model_name,
            base_url=settings.vision_model_base_url or settings.model_base_url,
            api_key=settings.vision_model_api_key or settings.model_api_key,
            timeout=settings.vision_model_timeout_seconds,
            max_tokens=max(settings.model_output_tokens, 4096),
            max_retries=0,
        )
        self.speech: SpeechClient | None = None
        if settings.speech_asr_base_url or urlparse(settings.model_base_url).hostname == 'api.deepseek.com':
            self.speech = SpeechClient(
                settings.speech_asr_base_url or settings.model_base_url,
                settings.speech_asr_api_key or settings.model_api_key,
                settings.speech_asr_timeout_seconds,
            )
