import wave
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.speech import router
from app.auth import AuthMiddleware, sign_token
from app.services.speech import MAX_AUDIO_BYTES, Transcript

SECRET = 'speech-test'
PATH = '/api/speech/transcribe'
AUTH = {'Authorization': f'Bearer {sign_token(1, SECRET)}'}


def audio() -> bytes:
    buffer = BytesIO()
    with wave.open(buffer, 'wb') as recording:
        recording.setparams((1, 2, 16_000, 0, 'NONE', 'not compressed'))
        recording.writeframes(b'\x10\x00' * 8_000)
    return buffer.getvalue()


def speech_app():
    app = FastAPI()
    app.add_middleware(AuthMiddleware, secret=SECRET)
    app.include_router(router)
    provider = AsyncMock(return_value=Transcript(text=' 今天跑了五公里。 '))
    app.state.speech_client = SimpleNamespace(timeout=1, transcribe=provider)
    return app, provider


def test_speech_requires_auth_and_valid_bounded_wav():
    app, provider = speech_app()
    with TestClient(app) as client:
        assert client.post(PATH, content=audio()).status_code == 401
        assert client.post(PATH, headers=AUTH, content=b'not audio').status_code == 422
        assert client.post(PATH, headers=AUTH, content=b'x' * (MAX_AUDIO_BYTES + 1)).status_code == 413
        provider.assert_not_awaited()
        sample = audio()
        result = client.post(PATH, headers=AUTH, content=sample)
        assert result.status_code == 200
        assert result.json() == {'text': '今天跑了五公里。'}
        provider.assert_awaited_once_with(sample)


def test_speech_distinguishes_timeout_and_empty_transcript():
    app, provider = speech_app()
    with TestClient(app) as client:
        provider.return_value = Transcript(text='')
        assert client.post(PATH, headers=AUTH, content=audio()).status_code == 422
        provider.side_effect = httpx.ReadTimeout('timeout')
        assert client.post(PATH, headers=AUTH, content=audio()).status_code == 504
