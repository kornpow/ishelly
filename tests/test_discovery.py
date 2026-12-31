import asyncio
import json
from ipaddress import IPv4Address, IPv4Interface
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from ishelly import ShellyDiscovery, discovery
from ishelly.cli import main

INFO = dict(
    id="shellyplugus-example",
    model="test",
    app="PlugUS",
    gen=2,
    ver="1.7",
    auth_en=True,
    key="private",
)


@pytest.fixture
def lan(monkeypatch):
    monkeypatch.setattr(
        discovery, "_interfaces", lambda: [IPv4Interface("192.168.1.1/30")]
    )

    async def post(self, url, json):
        assert json == {"id": 1, "method": "Shelly.GetDeviceInfo"}
        if url == "http://192.168.1.1/rpc":
            raise httpx.ConnectTimeout("offline")
        assert url == "http://192.168.1.2/rpc"
        return httpx.Response(
            200, json={"id": 1, "result": INFO}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)


def test_scan(lan, capsys):
    assert main(["discover", "--scan", "--json"]) == 0
    devices = json.loads(capsys.readouterr().out)
    assert len(devices) == 1 and devices[0]["ip"] == "192.168.1.2"
    assert devices[0]["auth_en"] and "key" not in devices[0]
    assert ShellyDiscovery("192.168.1.0/30").discover_devices() == [
        IPv4Address("192.168.1.2")
    ]


def test_mdns(lan, monkeypatch):
    info = Mock()
    info.parsed_addresses.return_value = ["192.168.1.2", "192.168.1.2", "10.0.0.1"]
    zc = Mock(
        async_get_service_info=AsyncMock(return_value=info), async_close=AsyncMock()
    )
    browser = Mock(async_cancel=AsyncMock())

    def browse(z, service, handlers):
        assert service == "_shelly._tcp.local."
        handlers[0](z, service, "plug", discovery.ServiceStateChange.Added)
        return browser

    monkeypatch.setattr(discovery, "AsyncZeroconf", Mock(return_value=zc))
    monkeypatch.setattr(discovery, "AsyncServiceBrowser", browse)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    devices = asyncio.run(ShellyDiscovery().discover_async())
    assert [d.app for d in devices] == ["PlugUS"]
    zc.async_close.assert_awaited_once()
    browser.async_cancel.assert_awaited_once()


def test_ambiguous_scan(monkeypatch):
    monkeypatch.setattr(
        discovery,
        "_interfaces",
        lambda: [IPv4Interface("10.0.0.1/24"), IPv4Interface("192.168.1.1/24")],
    )
    with pytest.raises(ValueError, match="single LAN"):
        ShellyDiscovery(scan=True).discover()
    with pytest.raises(ValueError, match="smaller"):
        ShellyDiscovery("10.0.0.0/8").discover()


@pytest.mark.parametrize(
    "body", [{}, {"id": 1, "result": {"id": "other"}}, {"id": 2, "result": INFO}]
)
def test_ignore_non_shelly(body):
    client = AsyncMock()
    client.post.return_value = httpx.Response(
        200, json=body, request=httpx.Request("POST", "http://test/rpc")
    )
    assert asyncio.run(discovery._identify(client, IPv4Address("192.168.1.1"))) is None


def test_empty(monkeypatch, capsys):
    monkeypatch.setattr(discovery, "_mdns", AsyncMock(return_value=set()))
    assert main(["--json", "discover"]) == 0
    assert json.loads(capsys.readouterr().out) == []
