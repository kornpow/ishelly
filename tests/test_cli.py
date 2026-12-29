import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest
import requests

from ishelly.cli import main
from ishelly.async_components import AsyncScheduler
from ishelly.async_rpc import AsyncRPCTransport

INFO = dict(
    id="plug",
    mac="123",
    model="Plug",
    gen=2,
    fw_id="test",
    ver="1",
    app="Plug",
    auth_en=False,
)
ACTION = {"method": "Switch.Set", "params": {"id": 0, "on": True, "toggle_after": 5}}
JOB = dict(id=2, enable=False, timespec="0 0 8 * * *", calls=[ACTION])


@pytest.fixture
def device(monkeypatch):
    monkeypatch.delenv("ISHELLY_PASSWORD", raising=False)
    state = {"jobs": [JOB], "rev": 7}

    def post(url, json, **kwargs):
        assert url == "http://plug.local/rpc"
        method = json["method"]
        if method == "Shelly.GetDeviceInfo":
            result = INFO
        elif method == "Schedule.List":
            result = state
        elif method == "Schedule.Update":
            state["update"] = json["params"]
            result = {"rev": 8}
        elif method == "Switch.Set":
            state["switch"] = json["params"]
            result = {"was_on": False}
        else:
            pytest.fail(method)
        response = requests.Response()
        response.status_code = 200
        response.json = lambda: {"id": 1, "result": result}
        return response

    monkeypatch.setattr(requests, "post", post)
    return state


def test_list(device, capsys):
    assert main(["plug.local", "schedule", "list"]) == 0
    assert "2  paused  daily 08:00  switch 0 on for 5s" in capsys.readouterr().out
    assert main(["--json", "plug.local", "schedule", "list"]) == 0
    assert json.loads(capsys.readouterr().out)["jobs"][0]["id"] == 2


@pytest.mark.parametrize(
    "args,expected",
    [
        (
            ["duration", "2", "10"],
            {
                "calls": [
                    {
                        "method": "Switch.Set",
                        "params": {"id": 0, "on": True, "toggle_after": 10},
                    }
                ]
            },
        ),
        (["pause", "2"], {"enable": False}),
        (["resume", "2"], {"enable": True}),
        (["move", "2", "23:39"], {"timespec": "0 39 23 * * *"}),
    ],
)
def test_edit(device, args, expected):
    assert main(["plug.local", "schedule", *args]) == 0
    assert device["update"] == {"id": 2, **expected}


@pytest.mark.parametrize(
    "jobs",
    [
        [],
        [dict(JOB, calls=[ACTION, ACTION])],
        [dict(JOB, calls=[{"method": "Switch.Set", "params": {"on": False}}])],
    ],
)
def test_refuse_edit(device, jobs, capsys):
    device["jobs"] = jobs
    assert main(["plug.local", "schedule", "duration", "2", "10"]) == 1
    assert "update" not in device
    assert capsys.readouterr().err


def test_timed_on(device):
    assert main(["plug.local", "on", "--duration", "10"]) == 0
    assert device["switch"] == {"id": 0, "on": True, "toggle_after": 10}


def test_offline(capsys):
    with patch("requests.post", side_effect=requests.Timeout("offline")):
        assert main(["plug.local", "status"]) == 1
    assert "offline" in capsys.readouterr().err


def test_async_duration():
    async def check():
        rpc = AsyncMock(
            spec=AsyncRPCTransport, side_effect=[{"jobs": [JOB], "rev": 7}, {"rev": 8}]
        )
        rpc.url = "http://plug.local/rpc"
        scheduler = AsyncScheduler(rpc)
        for invalid in (True, 0, -1, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                await scheduler.set_duration(2, invalid)
        rpc.assert_not_awaited()
        assert (await scheduler.set_duration(2, 10)).rev == 8
        assert rpc.await_args.args[0].params["calls"][0]["params"]["toggle_after"] == 10

    asyncio.run(check())
