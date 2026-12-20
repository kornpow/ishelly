"""Read-only component data. Preserve fields added by newer firmware."""

import math
import time
from typing import Any, Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict

from ishelly.components.base import JSONRPCRequest
from ishelly.rpc import RPCComponent


class ComponentData(BaseModel):
    model_config = ConfigDict(extra="allow")


class SystemStatus(ComponentData):
    uptime: int
    time: Optional[str] = None
    unixtime: Optional[float] = None
    restart_required: Optional[bool] = None
    ram_free: Optional[int] = None
    fs_free: Optional[int] = None
    available_updates: Optional[dict[str, Any]] = None


class WifiStatus(ComponentData):
    status: str
    sta_ip: Optional[str] = None
    ssid: Optional[str] = None
    rssi: Optional[int] = None


class ConnectionStatus(ComponentData):
    connected: bool


class DeviceStatus(ComponentData):
    sys: SystemStatus
    wifi: Optional[WifiStatus] = None
    cloud: Optional[ConnectionStatus] = None
    mqtt: Optional[ConnectionStatus] = None
    ws: Optional[ConnectionStatus] = None


class ComponentInfo(ComponentData):
    key: str
    status: Optional[dict[str, Any]] = None
    config: Optional[dict[str, Any]] = None


class ComponentPage(ComponentData):
    components: list[ComponentInfo]
    cfg_rev: int
    offset: int
    total: int


Status = TypeVar("Status", bound=ComponentData)


class ReadOnlyComponent(RPCComponent, Generic[Status]):
    def __init__(self, url: str, name: str, status_type: type[Status]):
        super().__init__(url)
        self._name = name
        self._status_type = status_type

    def get_status(self) -> Status:
        req = JSONRPCRequest(id=1, method=f"{self._name}.GetStatus")
        return self._status_type.model_validate(self._rpc(req))

    def get_config(self) -> ComponentData:
        req = JSONRPCRequest(id=1, method=f"{self._name}.GetConfig")
        return ComponentData.model_validate(self._rpc(req))


class TimezonePage(ComponentData):
    timezones: list[str]
    offset: int
    total: int


class APClients(ComponentData):
    ts: Optional[float] = None
    ap_clients: list[dict[str, Any]]


class Wifi(ReadOnlyComponent[WifiStatus]):
    def __init__(self, url: str):
        super().__init__(url, "Wifi", WifiStatus)

    def list_ap_clients(self) -> Optional[APClients]:
        """Return None when the access point client list is unavailable."""
        req = JSONRPCRequest(id=1, method="Wifi.ListAPClients")
        result = self._rpc(req, allow_null=True)
        return APClients.model_validate(result) if result else None


class FirmwareRelease(ComponentData):
    version: str
    build_id: Optional[str] = None


class FirmwareUpdates(ComponentData):
    stable: Optional[FirmwareRelease] = None
    beta: Optional[FirmwareRelease] = None


class System(ReadOnlyComponent[SystemStatus]):
    def __init__(self, url):
        super().__init__(url, "Sys", SystemStatus)

    def set_time(self, unixtime: float) -> None:
        """Set UTC Unix seconds with millisecond precision. NTP may override it."""
        if (
            isinstance(unixtime, bool)
            or not isinstance(unixtime, (int, float))
            or not math.isfinite(unixtime)
            or unixtime < 0
        ):
            raise ValueError("unixtime must be finite, non-negative Unix seconds")
        req = JSONRPCRequest(
            id=1, method="Sys.SetTime", params={"unixtime": round(unixtime, 3)}
        )
        self._rpc(req, allow_null=True)

    def sync_time(self) -> None:
        """Copy the host clock to the device once, leaving its time zone unchanged."""
        self.set_time(time.time())
