from unittest.mock import patch

import pytest

from ishelly import ShellyPlug


@pytest.fixture
def plug():
    with patch.object(ShellyPlug, "get_device_info"):
        return ShellyPlug("plug.local")


@pytest.fixture
def reply():
    with patch("ishelly.rpc.requests.post") as post:

        def respond(result):
            post.return_value.json.return_value = {"id": 1, "result": result}
            return post

        yield respond


@pytest.mark.parametrize("name", ["Sys", "Wifi", "Cloud", "BLE", "Mqtt", "WS"])
def test_component_reads(plug, reply, name):
    component = getattr(plug, name.lower())
    post = reply({"uptime": 42, "connected": True, "status": "got ip", "future": 1})
    assert component.get_status().future == 1
    assert post.call_args.kwargs["json"]["method"] == f"{name}.GetStatus"
    assert component.get_config().future == 1
    assert post.call_args.kwargs["json"]["method"] == f"{name}.GetConfig"


def test_snapshot(plug, reply):
    post = reply({"sys": {"uptime": 0, "time": None}, "switch:0": {"output": False}})
    status = plug.get_status()
    assert status.sys.time is None
    assert status.model_dump()["switch:0"]["output"] is False
    post.assert_called_once()
    assert plug.get_config().model_dump()["switch:0"]["output"] is False


def test_capabilities(plug, reply):
    reply({"methods": ["Switch.Set"]})
    assert plug.list_methods().methods == ["Switch.Set"]
    reply({"types": {"switch.on": {}}})
    assert "switch.on" in plug.webhook.list_supported().types


def test_pages(plug, reply):
    post = reply(
        {"offset": 2, "total": 3, "components": [{"key": "wifi"}], "cfg_rev": 1}
    )
    assert plug.get_components(2).components[0].key == "wifi"
    assert post.call_args.kwargs["json"]["params"] == {"offset": 2}
    reply({"offset": 1, "total": 2, "timezones": ["America/Denver"]})
    assert plug.list_timezones(1).timezones == ["America/Denver"]
    assert post.call_args.kwargs["json"]["params"] == {"offset": 1}
    with pytest.raises(ValueError):
        plug.get_components(-1)
    with pytest.raises(ValueError):
        plug.list_timezones(-1)
    assert post.call_count == 2


def test_ap_clients(plug, reply):
    reply(None)
    assert plug.wifi.list_ap_clients() is None
    reply({"ts": None, "ap_clients": []})
    assert plug.wifi.list_ap_clients().ap_clients == []


def test_firmware_check(plug, reply):
    post = reply({})
    updates = plug.check_for_update()
    assert updates.stable is None and updates.beta is None
    assert post.call_args.kwargs["json"] == {
        "id": 1,
        "jsonrpc": "2.0",
        "method": "Shelly.CheckForUpdate",
    }
    reply(
        {
            "stable": {"version": "2.0"},
            "beta": {"version": "2.1-beta", "build_id": "abc"},
        }
    )
    updates = plug.check_for_update()
    assert updates.stable.version == "2.0"
    assert updates.beta.build_id == "abc"


def test_reboot(plug, reply):
    post = reply(None)
    assert plug.reboot() is None
    assert post.call_args.kwargs["json"]["method"] == "Shelly.Reboot"
    assert post.call_args.kwargs["json"]["params"] == {"delay_ms": 1000}
    plug.reboot(delay_ms=2500)
    assert post.call_args.kwargs["json"]["params"] == {"delay_ms": 2500}


def test_system_time(plug, reply):
    post = reply(None)
    plug.sys.set_time(1737104483.546)
    assert post.call_args.kwargs["json"]["params"] == {"unixtime": 1737104483.546}
    with patch(
        "ishelly.components.diagnostics.time.time", return_value=1737104490.1236
    ):
        plug.sys.sync_time()
    assert post.call_args.kwargs["json"]["method"] == "Sys.SetTime"
    assert post.call_args.kwargs["json"]["params"] == {"unixtime": 1737104490.124}


@pytest.mark.parametrize("value", [-1, True, float("nan"), float("inf"), "1000"])
def test_invalid_management_inputs(plug, reply, value):
    post = reply(None)
    with pytest.raises(ValueError):
        plug.sys.set_time(value)
    with pytest.raises(ValueError):
        plug.reboot(value)
    post.assert_not_called()
