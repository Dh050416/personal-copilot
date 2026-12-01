"""OpenAI-compatible model clients for the conversational application."""

from langchain_openai import ChatOpenAI

from app.config import Settings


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
