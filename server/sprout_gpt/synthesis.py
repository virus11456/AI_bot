"""Cancellable transport for XiaoZhi's existing Doubao request payload."""
import asyncio
import base64
import json

MAX_BODY = 8 * 1024 * 1024


async def fetch_audio(url, payload, headers, timeout):
    # Only the optional speech integration needs XiaoZhi's aiohttp dependency.
    import aiohttp

    async with asyncio.timeout(timeout), aiohttp.ClientSession() as client:
        async with client.post(url, json=payload, headers=headers, allow_redirects=False) as reply:
            if reply.status != 200:
                raise RuntimeError('Speech request failed')
            body = bytearray()
            async for chunk in reply.content.iter_chunked(65536):
                if len(body) + len(chunk) > MAX_BODY:
                    raise RuntimeError('Speech response too large')
                body.extend(chunk)

    data = json.loads(body)
    if not isinstance(data, dict) or not isinstance(data.get('data'), str) or not data['data']:
        raise RuntimeError('Missing speech audio')
    return base64.b64decode(data['data'], validate=True)
