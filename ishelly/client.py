from typing import Optional

from ishelly.discovery import ShellyDiscovery as ShellyDiscovery
from ishelly.rpc import RPCTransport, rpc_url

from ishelly.components.base import JSONRPCRequest
from ishelly.components.diagnostics import (
    ComponentData,
    ComponentPage,
    ConnectionStatus,
    DeviceStatus,
    ReadOnlyComponent,
    System,
    FirmwareUpdates,
    TimezonePage,
    Wifi,
)
from ishelly.components.switch import Switch
from ishelly.components.schedule import Scheduler
from ishelly.components.shelly import (
    ShellyGetDeviceInfoParams,
    ShellyGetDeviceInfoRequest,
    ShellyGetDeviceInfoResponse,
    ShellyListMethodsRequest,
    ShellyListMethodsResponse,
)
from ishelly.components.kvs import KVS
from ishelly.components.script import Script
from ishelly.components.webhook import Webhook
from ishelly.components.rgbw import RGBW


class ShellyClient(object):
    def __init__(self, device_url, *, password: Optional[str] = None):
        self.device_api_url = rpc_url(device_url)
        self._rpc = RPCTransport(self.device_api_url, password)
        self.shelly_gen = None
        self.shelly_app = None
        device_info = self.get_device_info()
        self.shelly_gen = device_info.gen
        self.shelly_app = device_info.app
        self._init_components()

    def _init_components(self) -> None:
        url = self._rpc
        self.sys = System(url)
        self.wifi = Wifi(url)
        self.ble = ReadOnlyComponent(url, "BLE", ComponentData)
        self.cloud = ReadOnlyComponent(url, "Cloud", ConnectionStatus)
        self.mqtt = ReadOnlyComponent(url, "Mqtt", ConnectionStatus)
        self.ws = ReadOnlyComponent(url, "WS", ConnectionStatus)
        self.schedule = Scheduler(self._rpc)
        self.kvs = KVS(self._rpc)
        self.script = Script(self._rpc)
        self.webhook = Webhook(self._rpc)

    def check_for_update(self) -> FirmwareUpdates:
        """Query available releases without installing firmware."""
        req = JSONRPCRequest(id=1, method="Shelly.CheckForUpdate")
        return FirmwareUpdates.model_validate(self._rpc(req, exclude_none=True))

    def reboot(self, delay_ms: int = 1000) -> None:
        """Request a reboot. Acknowledgement does not mean the device is back online."""
        if type(delay_ms) is not int or delay_ms < 0:
            raise ValueError("delay_ms must be a non-negative integer")
        req = JSONRPCRequest(
            id=1, method="Shelly.Reboot", params={"delay_ms": delay_ms}
        )
        self._rpc(req, allow_null=True)

    def list_methods(self) -> ShellyListMethodsResponse:
        return ShellyListMethodsResponse(**self._rpc(ShellyListMethodsRequest(id=1)))

    def get_status(self) -> DeviceStatus:
        req = JSONRPCRequest(id=1, method="Shelly.GetStatus")
        return DeviceStatus.model_validate(self._rpc(req))

    def get_config(self) -> ComponentData:
        req = JSONRPCRequest(id=1, method="Shelly.GetConfig")
        return ComponentData.model_validate(self._rpc(req))

    def list_timezones(self, offset: int = 0) -> TimezonePage:
        """Read one page of time zone names supported by the device."""
        if offset < 0:
            raise ValueError("offset must be non-negative")
        req = JSONRPCRequest(
            id=1, method="Shelly.ListTimezones", params={"offset": offset}
        )
        return TimezonePage.model_validate(self._rpc(req))

    def get_components(self, offset: int = 0) -> ComponentPage:
        """Read one page, starting at the given component offset."""
        if offset < 0:
            raise ValueError("offset must be non-negative")
        req = JSONRPCRequest(
            id=1, method="Shelly.GetComponents", params={"offset": offset}
        )
        return ComponentPage.model_validate(self._rpc(req))

    def get_device_info(self) -> ShellyGetDeviceInfoResponse:
        req = ShellyGetDeviceInfoRequest(
            id=1, params=ShellyGetDeviceInfoParams(ident=True)
        )
        return ShellyGetDeviceInfoResponse(**self._rpc(req))


class ShellyPlug(ShellyClient):
    def __init__(self, device_url, *, password: Optional[str] = None):
        super().__init__(device_url, password=password)
        self.switch = Switch(self._rpc, 0)


class Shelly2PM(ShellyClient):
    def __init__(self, device_url, *, password: Optional[str] = None):
        super().__init__(device_url, password=password)
        self.switch = [Switch(self._rpc, 0), Switch(self._rpc, 1)]


class ShellyPro4PM(ShellyClient):
    def __init__(self, device_url, *, password: Optional[str] = None):
        super().__init__(device_url, password=password)
        self.switch = [
            Switch(self._rpc, 0),
            Switch(self._rpc, 1),
            Switch(self._rpc, 2),
            Switch(self._rpc, 3),
        ]


class ShellyRGBWPM(ShellyClient):
    """Shelly RGBW PM LED strip controller (Gen2, 4-channel PWM + power metering)."""

    def __init__(self, device_url, *, password: Optional[str] = None):
        super().__init__(device_url, password=password)
        # The RGBW PM exposes a single RGBW component at id=0
        self.rgbw = RGBW(self._rpc, 0)
