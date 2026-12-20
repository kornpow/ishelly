from unittest.mock import patch

import pytest
import requests

from ishelly import KVS, RGBW, Scheduler, Script, ShellyRPCError, Webhook

URL = "http://plug.local/rpc"


@pytest.fixture
def post():
    with patch("ishelly.rpc.requests.post") as mock:
        yield mock


@pytest.mark.parametrize("enabled", [False, True])
def test_schedule_changes_only_enabled(post, enabled):
    post.return_value.json.return_value = {"id": 1, "result": {"rev": 8}}
    assert Scheduler(URL).set_enabled(7, enabled).rev == 8
    post.assert_called_once_with(
        URL,
        json={
            "id": 1,
            "jsonrpc": "2.0",
            "method": "Schedule.Update",
            "params": {"id": 7, "enable": enabled},
        },
        timeout=5,
    )


@pytest.mark.parametrize(
    "operation, method",
    [
        (lambda: Script(URL).delete(1), "Script.Delete"),
        (lambda: Webhook(URL).delete(1), "Webhook.Delete"),
        (lambda: RGBW(URL).toggle(), "RGBW.Toggle"),
        (lambda: KVS(URL).get("missing"), "KVS.Get"),
        (lambda: Scheduler(URL).list(), "Schedule.List"),
    ],
)
def test_rejected_command(post, operation, method):
    post.return_value.json.return_value = {
        "id": 1,
        "error": {"code": -103, "message": "Invalid argument"},
    }
    with pytest.raises(ShellyRPCError) as error:
        operation()
    assert error.value.method == method
    assert error.value.code == -103
    assert error.value.message == "Invalid argument"
    assert post.call_args.kwargs["timeout"] == 5


def test_null_result_is_method_specific(post):
    post.return_value.json.return_value = {"id": 1, "result": None}
    assert Script(URL).delete(1) is None
    assert RGBW(URL).toggle().was_on is False
    with pytest.raises(ShellyRPCError):
        Scheduler(URL).list()


@pytest.mark.parametrize("body", [{}, [], {"id": 2, "result": {}}, {"result": False}])
def test_invalid_reply_is_not_success(post, body):
    post.return_value.json.return_value = body
    with pytest.raises(ShellyRPCError):
        Webhook(URL).delete(1)


def test_invalid_json(post):
    post.return_value.json.side_effect = ValueError()
    with pytest.raises(ShellyRPCError, match="invalid JSON"):
        Scheduler(URL).list()


def test_http_failure_before_decoding(post):
    post.return_value.raise_for_status.side_effect = requests.HTTPError()
    with pytest.raises(requests.HTTPError):
        Script(URL).delete(1)
    post.return_value.json.assert_not_called()


def test_utf8_script_chunks(post, tmp_path):
    path = tmp_path / "example.js"
    path.write_bytes("//é🌱\r\n".encode())
    post.return_value.json.return_value = {"id": 1, "result": {"len": 10}}
    assert Script(URL).put_code_from_file(1, str(path), chunk_size=4) == 10
    params = [call.kwargs["json"]["params"] for call in post.call_args_list]
    assert [p["code"] for p in params] == ["//é", "🌱", "\r\n"]
    assert [bool(p.get("append")) for p in params] == [False, True, True]


@pytest.mark.parametrize("size", [0, -1, 3])
def test_invalid_chunk_size_does_not_overwrite_script(post, tmp_path, size):
    path = tmp_path / "example.js"
    path.write_text("// test 🌱", encoding="utf-8")
    with pytest.raises(ValueError):
        Script(URL).put_code_from_file(1, str(path), chunk_size=size)
    post.assert_not_called()
