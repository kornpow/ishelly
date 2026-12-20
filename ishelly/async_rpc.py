"""Native asyncio HTTP and WebSocket connections for one device."""

import asyncio
import json
from typing import AsyncGenerator, Optional

import httpx
from websockets.asyncio.client import connect

from ishelly.components.base import JSONRPCRequest
from ishelly.power import PowerReading, PowerSubscription
from ishelly.rpc import parse_response


class AsyncRPCTransport:
    def __init__(self, url: str, password: Optional[str] = None):
        self.url = url
        self._password = password
        self._sockets = set()
        self._closed = False
        auth = httpx.DigestAuth("admin", password) if password is not None else None
        self._http = httpx.AsyncClient(auth=auth, timeout=5, trust_env=False)

    async def __call__(
        self, request: JSONRPCRequest, *, allow_null=False, exclude_none=False
    ) -> dict:
        if self._closed:
            raise RuntimeError("Shelly client is closed")
        response = await self._http.post(
            self.url, json=request.model_dump(exclude_none=exclude_none)
        )
        return parse_response(response, request, allow_null)

    async def watch_power(
        self, switch_id: int, timeout: Optional[float]
    ) -> AsyncGenerator[PowerReading, None]:
        if self._closed:
            raise RuntimeError("Shelly client is closed")
        sub = PowerSubscription(self.url, switch_id, self._password)
        async with connect(sub.url, proxy=None, open_timeout=5, close_timeout=2) as ws:
            if self._closed:
                raise RuntimeError("Shelly client is closed")
            self._sockets.add(ws)
            try:
                await ws.send(json.dumps(sub.request))
                while True:
                    raw = await asyncio.wait_for(ws.recv(), timeout)
                    event = sub.receive(raw)
                    if isinstance(event, str):
                        await ws.send(event)
                    elif event is not None:
                        yield event
            finally:
                self._sockets.discard(ws)

    async def aclose(self):
        self._closed = True
        try:
            await asyncio.gather(*(ws.close() for ws in self._sockets))
        finally:
            await self._http.aclose()


class AsyncRPCComponent:
    def __init__(self, transport: AsyncRPCTransport):
        self._rpc = transport
        self.device_rpc_url = transport.url
