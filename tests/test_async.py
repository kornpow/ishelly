import asyncio
import inspect
import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from ishelly import (
    connect,
    connect_2pm,
    connect_pro4pm,
    connect_rgbwpm,
    Shelly2PM,
    ShellyPro4PM,
    ShellyRGBWPM,
    AsyncShelly2PM,
    AsyncShellyPlug,
    AsyncShellyPro4PM,
    AsyncShellyRGBWPM,
    ShellyPlug,
    ShellyRPCError,
)
from tests.smoke_test import DEVICE_INFO_RESPONSE, SWITCH_STATUS_RESPONSE

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def mock_http(monkeypatch):
    original = httpx.AsyncClient

    def install(handler):
        def client(**kwargs):
            return original(transport=httpx.MockTransport(handler), **kwargs)

        monkeypatch.setattr("ishelly.async_rpc.httpx.AsyncClient", client)

    return install


def response(data):
    return httpx.Response(200, json={"id": 1, "result": data})


async def test_concurrent_device_calls(mock_http):
    pending = set()
    both_started = asyncio.Event()

    async def handle(request):
        assert str(request.url) == "http://plug.local:8080/rpc"
        method = json.loads(request.content)["method"]
        if method == "Shelly.GetDeviceInfo":
            return response(DEVICE_INFO_RESPONSE)
        pending.add(method)
        if len(pending) == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), 2)
        return response(
            {
                "Switch.GetStatus": SWITCH_STATUS_RESPONSE,
                "Schedule.List": {"jobs": [], "rev": 7},
            }[method]
        )

    mock_http(handle)
    async with AsyncShellyPlug("plug.local:8080/") as plug:
        assert plug.shelly_app == "PlugUS" and plug.shelly_gen == 2
        status, jobs = await asyncio.gather(
            plug.switch.get_status(), plug.schedule.list()
        )
        assert status.apower == 5.4 and jobs.rev == 7
    assert plug._rpc._http.is_closed
    with pytest.raises(RuntimeError, match="closed"):
        await plug.get_status()


async def test_digest(mock_http):
    headers = []

    def handle(request):
        headers.append(request.headers.get("authorization"))
        if len(headers) == 1:
            return httpx.Response(
                401,
                headers={
                    "WWW-Authenticate": 'Digest realm="plug", nonce="12345", algorithm=SHA-256, qop="auth"'
                },
            )
        return response(SWITCH_STATUS_RESPONSE)

    mock_http(handle)
    plug = AsyncShellyPlug("test", password="example-secret")
    try:
        assert (await plug.switch.get_status()).output
        assert headers[0] is None and "SHA-256" in headers[1]
        assert "example-secret" not in headers[1]
    finally:
        await plug.aclose()


async def test_failed_entry_closes_http(mock_http):
    mock_http(lambda request: httpx.Response(401))
    plug = AsyncShellyPlug("test")
    with pytest.raises(httpx.HTTPStatusError):
        async with plug:
            pytest.fail("should not enter")
    assert plug._rpc._http.is_closed


async def test_component_helpers(mock_http, tmp_path):
    calls = []

    def handle(request):
        body = json.loads(request.content)
        calls.append(body)
        return response(
            {
                "Schedule.Create": {"id": 4, "rev": 8},
                "Script.PutCode": {"len": 4},
                "Sys.SetTime": None,
                "Shelly.Reboot": None,
                "RGBW.Set": None,
            }[body["method"]]
        )

    mock_http(handle)
    plug = AsyncShellyPro4PM("test")
    rgb = AsyncShellyRGBWPM("test")
    try:
        assert [switch.switch_id for switch in plug.switch] == list(range(4))
        job = await plug.schedule.daily("23:39", duration=5, switch_id=2)
        assert job.id == 4
        assert calls[-1]["params"]["calls"][0]["params"]["id"] == 2
        script = tmp_path / "script.js"
        script.write_text("aaaa", encoding="utf-8")
        assert await plug.script.put_code_from_file(1, str(script), chunk_size=2) == 4
        assert calls[-1]["params"]["append"]
        await plug.sys.sync_time()
        await plug.reboot()
        await rgb.rgbw.turn_on()
        assert [c["method"] for c in calls[-3:]] == [
            "Sys.SetTime",
            "Shelly.Reboot",
            "RGBW.Set",
        ]
    finally:
        await asyncio.gather(plug.aclose(), rgb.aclose())


async def test_rpc_error(mock_http):
    mock_http(
        lambda r: httpx.Response(
            200, json={"id": 1, "error": {"code": -103, "message": "invalid"}}
        )
    )
    device = AsyncShelly2PM("test")
    try:
        with pytest.raises(ShellyRPCError) as caught:
            await device.switch[1].get_status()
        assert caught.value.code == -103
    finally:
        await device.aclose()


async def test_stream_auth_delta_and_exit():
    plug = AsyncShellyPlug("https://test", password="secret")
    with patch("ishelly.async_rpc.connect") as connect:
        ws = connect.return_value.__aenter__.return_value
        ws.recv = AsyncMock(
            side_effect=[
                json.dumps(
                    {
                        "id": 1,
                        "error": {
                            "code": 401,
                            "message": {"nonce": 123, "realm": "plug"},
                        },
                    }
                ),
                json.dumps({"id": 2, "result": SWITCH_STATUS_RESPONSE}),
                json.dumps(
                    {"method": "NotifyStatus", "params": {"switch:0": {"apower": 9}}}
                ),
            ]
        )
        readings = plug.switch.watch_power(timeout=2)
        assert (await readings.__anext__()).apower == 5.4
        assert connect.call_args.args[0] == "wss://test/rpc"
        assert "auth" in json.loads(ws.send.call_args.args[0])
        assert (await readings.__anext__()).apower == 9
        await plug.aclose()
        ws.close.assert_awaited_once()
        await readings.aclose()
        connect.return_value.__aexit__.assert_awaited_once()


async def test_cancel_stream():
    started = asyncio.Event()

    async def receive():
        started.set()
        await asyncio.Event().wait()

    plug = AsyncShellyPlug("test")
    with patch("ishelly.async_rpc.connect") as connect:
        ws = connect.return_value.__aenter__.return_value
        ws.recv = receive
        stream = plug.switch.watch_power()
        task = asyncio.create_task(stream.__anext__())
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        connect.return_value.__aexit__.assert_awaited_once()
        await plug.aclose()


async def test_public_methods_match_sync():
    with patch.object(ShellyPlug, "get_device_info"):
        sync = ShellyPlug("test")
    client = AsyncShellyPlug("test")
    try:
        for name in [
            "",
            "switch",
            "script",
            "kvs",
            "schedule",
            "webhook",
            "sys",
            "wifi",
            "ble",
            "cloud",
            "mqtt",
            "ws",
        ]:
            original = getattr(sync, name, sync)
            target = getattr(client, name, client)
            for method, func in inspect.getmembers(original, inspect.ismethod):
                if method.startswith("_"):
                    continue
                other = getattr(target, method)
                assert (
                    inspect.signature(func).parameters.keys()
                    == inspect.signature(other).parameters.keys()
                )
                if method != "watch_power":
                    assert inspect.iscoroutinefunction(other)
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "factory,sync_type,async_type",
    [
        (connect, ShellyPlug, AsyncShellyPlug),
        (connect_2pm, Shelly2PM, AsyncShelly2PM),
        (connect_pro4pm, ShellyPro4PM, AsyncShellyPro4PM),
        (connect_rgbwpm, ShellyRGBWPM, AsyncShellyRGBWPM),
    ],
)
async def test_shared_connection(factory, sync_type, async_type, mock_http):
    calls = []

    def handle(request):
        calls.append(json.loads(request.content))
        return response(
            DEVICE_INFO_RESPONSE if len(calls) == 1 else {"jobs": [], "rev": 2}
        )

    mock_http(handle)
    with patch("ishelly.rpc.requests.post") as post:
        post.return_value.json.side_effect = [
            {"result": DEVICE_INFO_RESPONSE},
            {"result": {"jobs": [], "rev": 2}},
        ]
        context = factory("plug.local/", password="example")
        post.assert_not_called()
        assert not calls
        with context as sync:
            assert isinstance(sync, sync_type)
            jobs = sync.schedule.list()
            with pytest.raises(RuntimeError, match="already active"):
                async with context:
                    pass
        async with context as client:
            assert isinstance(client, async_type)
            assert (
                client.device_api_url == sync.device_api_url == "http://plug.local/rpc"
            )
            assert await client.schedule.list() == jobs
            assert calls == [c.kwargs["json"] for c in post.call_args_list]
        assert client._rpc._http.is_closed


async def test_connection_cleanup_and_reuse(mock_http):
    mock_http(lambda request: response(DEVICE_INFO_RESPONSE))
    context = connect("plug.local")
    with pytest.raises(ValueError, match="body"):
        async with context as client:
            raise ValueError("body")
    assert client._rpc._http.is_closed
    async with context as second:
        assert second is not client
