import asyncio
import logging

import httpx
from fastapi import APIRouter, HTTPException, Request

from app.services.speech import MAX_AUDIO_BYTES, Transcript, validate_audio

router = APIRouter(prefix='/api/speech', tags=['speech'])
logger = logging.getLogger(__name__)


@router.post('/transcribe', response_model=Transcript)
async def transcribe(request: Request):
    client = request.app.state.speech_client
    if client is None:
        raise HTTPException(503, '语音转写服务尚未配置')

    audio = bytearray()
    try:
        async with asyncio.timeout(20):
            async for chunk in request.stream():
                if len(audio) + len(chunk) > MAX_AUDIO_BYTES:
                    raise HTTPException(413, '录音过大，请保持在 60 秒以内')
                audio.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, '录音上传超时，请重试') from None
    recording = bytes(audio)
    try:
        validate_audio(recording)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    try:
        async with asyncio.timeout(client.timeout):
            result = await client.transcribe(recording)
    except (TimeoutError, httpx.TimeoutException):
        logger.warning('speech.transcription_timeout')
        raise HTTPException(504, '语音转写超时，请重试') from None
    except (httpx.HTTPError, ValueError) as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        logger.warning('speech.transcription_failed', extra={'provider_status': status, 'error_type': type(exc).__name__})
        if status == 429:
            raise HTTPException(429, '语音转写服务繁忙，请稍后重试') from None
        raise HTTPException(502, '语音转写失败，请重试') from None
    text = result.text.strip()
    if not text:
        raise HTTPException(422, '未识别到语音，请靠近麦克风重试')
    return Transcript(text=text)
