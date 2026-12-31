"""Async device clients. Constructing a client performs no network I/O."""

from typing import Optional

from ishelly.async_components import (
    AsyncDeviceMethods,
    AsyncRGBW,
    AsyncSwitch,
)
from ishelly.async_rpc import AsyncRPCTransport
from ishelly.rpc import rpc_url


class AsyncShellyClient(AsyncDeviceMethods):
    def __init__(self, device_url: str, *, password: Optional[str] = None):
        self.device_api_url = rpc_url(device_url)
        self.shelly_gen = None
        self.shelly_app = None
        self._rpc = AsyncRPCTransport(self.device_api_url, password)
        self._init_components()

    async def __aenter__(self):
        try:
            info = await self.get_device_info()
            self.shelly_gen = info.gen
            self.shelly_app = info.app
            return self
        except BaseException:
            await self.aclose()
            raise

    async def __aexit__(self, exc_type, exc_value, traceback):
        await self.aclose()

    async def aclose(self) -> None:
        """Close live streams and the device's HTTP connection pool."""
        await self._rpc.aclose()


class AsyncShellyPlug(AsyncShellyClient):
    def __init__(self, device_url: str, *, password: Optional[str] = None):
        super().__init__(device_url, password=password)
        self.switch = AsyncSwitch(self._rpc, 0)


class AsyncShelly2PM(AsyncShellyClient):
    def __init__(self, device_url: str, *, password: Optional[str] = None):
        super().__init__(device_url, password=password)
        self.switch = [AsyncSwitch(self._rpc, i) for i in range(2)]


class AsyncShellyPro4PM(AsyncShellyClient):
    def __init__(self, device_url: str, *, password: Optional[str] = None):
        super().__init__(device_url, password=password)
        self.switch = [AsyncSwitch(self._rpc, i) for i in range(4)]


class AsyncShellyRGBWPM(AsyncShellyClient):
    def __init__(self, device_url: str, *, password: Optional[str] = None):
        super().__init__(device_url, password=password)
        self.rgbw = AsyncRGBW(self._rpc, 0)
