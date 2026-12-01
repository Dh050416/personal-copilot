"""Keep the user's instructions separate from extracted attachment data."""

import json

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, Field

_PACKED_INPUT = '\x1e'
IMAGE_CONTEXT = 'image_evidence'


class ImageEvidence(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=255)
    markdown: str = Field(min_length=1, max_length=24000)


def pack_input(text: str, image: ImageEvidence | None = None) -> str:
    """Use the existing text queue and keep older, plain-text rows readable."""
    if image is None and not text.startswith(_PACKED_INPUT):
        return text
    return _PACKED_INPUT + json.dumps({
        'text': text, 'image': image.model_dump() if image else None,
    }, ensure_ascii=False)


def input_message(value: str) -> HumanMessage:
    if not value.startswith(_PACKED_INPUT):
        return HumanMessage(content=value)
    try:
        data = json.loads(value[1:])
        text, image = data['text'], data['image']
        if isinstance(text, str):
            return HumanMessage(content=text, additional_kwargs={IMAGE_CONTEXT: image} if image else {})
    except (ValueError, KeyError, TypeError):
        pass  # A legacy text input may start with the separator.
    return HumanMessage(content=value)


def latest_image_message(messages) -> HumanMessage | None:
    return next((message for message in reversed(messages)
                 if isinstance(message, HumanMessage) and message.additional_kwargs.get(IMAGE_CONTEXT)), None)


def latest_image(messages) -> ImageEvidence | None:
    message = latest_image_message(messages)
    return ImageEvidence.model_validate(message.additional_kwargs[IMAGE_CONTEXT]) if message else None


def with_image_evidence(messages):
    """Send the latest available evidence to the worker, without changing checkpoint messages."""
    attached = latest_image_message(messages)
    if attached is None:
        return messages
    content = json.dumps({
        'user_message': attached.content, IMAGE_CONTEXT: attached.additional_kwargs[IMAGE_CONTEXT],
    }, ensure_ascii=False)
    return [HumanMessage(content=content) if message is attached else message for message in messages]
