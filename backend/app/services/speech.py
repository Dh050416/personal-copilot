import wave
from io import BytesIO
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel

SAMPLE_RATE = 16_000
MAX_SECONDS = 60
MAX_AUDIO_BYTES = SAMPLE_RATE * MAX_SECONDS * 2 + 1024


class Transcript(BaseModel):
    text: str


def validate_audio(data: bytes) -> None:
    try:
        with wave.open(BytesIO(data), 'rb') as recording:
            if (recording.getnchannels(), recording.getsampwidth(), recording.getframerate()) != (1, 2, SAMPLE_RATE):
                raise ValueError('录音格式不正确，请重新录制')
            frames = recording.getnframes()
            if frames < SAMPLE_RATE // 5 or frames > SAMPLE_RATE * MAX_SECONDS:
                raise ValueError('请录制 0.2 至 60 秒的语音')
            if len(recording.readframes(frames)) != frames * 2:
                raise ValueError('录音文件不完整，请重新录制')
    except (wave.Error, EOFError):
        raise ValueError('无法读取录音，请重新录制') from None


class SpeechClient:
    """Client for the DeepSeek compatible file transcription endpoint."""

    def __init__(self, base_url: str, api_key: str, timeout: float):
        base_url = base_url.rstrip('/')
        if not urlparse(base_url).path:
            base_url += '/v1'
        self.url = base_url + '/tools/asr'
        self.api_key = api_key
        self.timeout = timeout

    async def transcribe(self, audio: bytes) -> Transcript:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                self.url, headers={'Authorization': f'Bearer {self.api_key}'},
                files={'file': ('recording.wav', audio, 'audio/wav')},
            )
        response.raise_for_status()
        return Transcript.model_validate_json(response.content)
