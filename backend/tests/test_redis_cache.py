import os
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from app.cache import RedisToolResultCache


async def test_redis_cache_shares_results_and_sets_ttl():
    url = os.environ.get('TEST_REDIS_URL')
    if not url:
        pytest.skip('TEST_REDIS_URL is required for Redis integration tests')

    key = (f'ci:{uuid4().hex}', '{}')
    artifact = {'count': 1}
    ttl = 30
    async with (
        Redis.from_url(url, decode_responses=True) as writer_client,
        Redis.from_url(url, decode_responses=True) as reader_client,
    ):
        writer = RedisToolResultCache(writer_client, ttl)
        reader = RedisToolResultCache(reader_client, ttl)
        redis_key = writer._redis_key(key)
        try:
            assert await reader.get(key) is None
            await writer.set(key, 'cached result', artifact)
            assert await reader.get(key) == ('cached result', artifact)
            assert 0 < await reader_client.ttl(redis_key) <= ttl
        finally:
            await writer_client.delete(redis_key)
