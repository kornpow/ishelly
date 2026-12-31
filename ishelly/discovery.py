"""Local Shelly discovery via mDNS or an explicit IPv4 scan."""

import asyncio
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from typing import Optional

import httpx
import ifaddr
from pydantic import BaseModel
from zeroconf import IPVersion, ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf

_SERVICE = "_shelly._tcp.local."
_PRIVATE = tuple(
    IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


class DiscoveredDevice(BaseModel):
    ip: IPv4Address
    id: str
    model: str
    app: str
    gen: int
    ver: str
    auth_en: bool


def _interfaces() -> list[IPv4Interface]:
    return [
        IPv4Interface(f"{ip.ip}/{ip.network_prefix}")
        for adapter in ifaddr.get_adapters()
        for ip in adapter.ips
        if ip.is_IPv4 and any(IPv4Address(ip.ip) in net for net in _PRIVATE)
    ]


def _network(prefix: Optional[str]) -> IPv4Network:
    if prefix is None:
        networks = {i.network for i in _interfaces() if i.network.prefixlen < 32}
        if len(networks) != 1:
            raise ValueError(
                "Cannot select a single LAN. Specify --network with an IPv4 CIDR"
            )
        network = networks.pop()
    else:
        network = IPv4Network(prefix)
    if network.num_addresses > 1024:
        raise ValueError("Select a smaller network (/22 or narrower)")
    return network


async def _mdns() -> set[IPv4Address]:
    interfaces = _interfaces()
    if not interfaces:
        raise ValueError("No private IPv4 interface found. Specify --network")
    names: set[str] = set()

    def changed(zeroconf, service_type, name, state_change):
        if state_change is ServiceStateChange.Removed:
            names.discard(name)
        else:
            names.add(name)

    zc = AsyncZeroconf(
        interfaces=[str(i.ip) for i in interfaces], ip_version=IPVersion.V4Only
    )
    try:
        browser = AsyncServiceBrowser(zc.zeroconf, _SERVICE, handlers=[changed])
        try:
            await asyncio.sleep(2)
        finally:
            await browser.async_cancel()
        infos = await asyncio.gather(
            *(zc.async_get_service_info(_SERVICE, name, timeout=1500) for name in names)
        )
        return {
            IPv4Address(addr)
            for info in infos
            if info
            for addr in info.parsed_addresses(IPVersion.V4Only)
            if any(IPv4Address(addr) in i.network for i in interfaces)
        }
    finally:
        await zc.async_close()


async def _identify(
    client: httpx.AsyncClient, ip: IPv4Address
) -> Optional[DiscoveredDevice]:
    try:
        response = await client.post(
            f"http://{ip}/rpc", json={"id": 1, "method": "Shelly.GetDeviceInfo"}
        )
        response.raise_for_status()
        body = response.json()
        if (
            isinstance(body, dict)
            and body.get("id") == 1
            and isinstance(body.get("result"), dict)
        ):
            return DiscoveredDevice.model_validate({**body["result"], "ip": ip})
    except (httpx.HTTPError, ValueError):
        pass
    return None


class ShellyDiscovery:
    """Browse mDNS by default. Pass a CIDR or scan=True for direct RPC discovery."""

    def __init__(self, network_prefix: Optional[str] = None, *, scan: bool = False):
        self.network_prefix = network_prefix
        self.scan = scan or network_prefix is not None

    async def discover_async(self) -> list[DiscoveredDevice]:
        addresses = sorted(
            _network(self.network_prefix).hosts() if self.scan else await _mdns()
        )
        limit = asyncio.Semaphore(32)
        async with httpx.AsyncClient(timeout=2, trust_env=False) as client:

            async def probe(ip: IPv4Address) -> Optional[DiscoveredDevice]:
                async with limit:
                    return await _identify(client, ip)

            results = await asyncio.gather(*(probe(ip) for ip in addresses))
        return [device for device in results if device is not None]

    def discover(self) -> list[DiscoveredDevice]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.discover_async())
        raise RuntimeError("Use await discovery.discover_async() inside an event loop")

    def discover_devices(self) -> list[IPv4Address]:
        """Return addresses only, preserving the original discovery API."""
        return [device.ip for device in self.discover()]
