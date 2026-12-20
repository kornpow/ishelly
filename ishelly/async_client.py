"""Async device clients. Constructing a client performs no network I/O."""

from typing import Optional

from ishelly.async_components import (
    AsyncDeviceMethods,
    AsyncKVS,
    AsyncReadOnlyComponent,
    AsyncRGBW,
    AsyncScheduler,
    AsyncScript,
    AsyncSwitch,
    AsyncSystem,
    AsyncWebhook,
    AsyncWifi,
)
from ishelly.async_rpc import AsyncRPCTransport
from ishelly.components.diagnostics import ComponentData, ConnectionStatus


class AsyncShellyClient(AsyncDeviceMethods):
    def __init__(self, device_url: str, *, password: Optional[str] = None):
        device_url = device_url.rstrip("/")
        if "://" not in device_url:
            device_url = f"http://{device_url}"
        self.device_api_url = f"{device_url}/rpc"
        self.shelly_gen = None
        self.shelly_app = None
        self._rpc = AsyncRPCTransport(self.device_api_url, password)
        self.sys = AsyncSystem(self._rpc)
        self.wifi = AsyncWifi(self._rpc)
        self.ble = AsyncReadOnlyComponent(self._rpc, "BLE", ComponentData)
        self.cloud = AsyncReadOnlyComponent(self._rpc, "Cloud", ConnectionStatus)
        self.mqtt = AsyncReadOnlyComponent(self._rpc, "Mqtt", ConnectionStatus)
        self.ws = AsyncReadOnlyComponent(self._rpc, "WS", ConnectionStatus)
        self.schedule = AsyncScheduler(self._rpc)
        self.kvs = AsyncKVS(self._rpc)
        self.script = AsyncScript(self._rpc)
        self.webhook = AsyncWebhook(self._rpc)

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
