import hashlib
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch

import pytest
import requests

from ishelly import Scheduler, ShellyPlug, ShellyRPCError, Switch
from ishelly.rpc import RPCTransport

URL = "http://plug.local/rpc"


def test_http_digest_challenge():
    headers = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            auth = self.headers.get("Authorization")
            headers.append(auth)
            if not auth:
                self.send_response(401)
                self.send_header(
                    "WWW-Authenticate",
                    'Digest realm="plug", nonce="12345", algorithm=SHA-256, qop="auth"',
                )
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"id":1,"result":{"rev":3,"jobs":[]}}')

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(ShellyPlug, "get_device_info"):
                plug = ShellyPlug(
                    f"127.0.0.1:{server.server_port}", password="example-secret"
                )
            assert plug.schedule.list().rev == 3
        finally:
            server.shutdown()
            thread.join()
    assert len(headers) == 2 and headers[0] is None
    assert 'username="admin"' in headers[1]
    assert "SHA-256" in headers[1]
    assert "example-secret" not in headers[1]


def test_credentials_are_scoped_to_device():
    with patch.object(ShellyPlug, "get_device_info"):
        plug = ShellyPlug("plug.local", password="secret")
        other = ShellyPlug("other.local")
    for component in (
        plug.switch,
        plug.sys,
        plug.schedule,
        plug.kvs,
        plug.script,
        plug.webhook,
        plug.wifi,
    ):
        assert component._rpc is plug._rpc
    assert isinstance(plug._rpc.auth, requests.auth.HTTPDigestAuth)
    assert other._rpc.auth is None


@pytest.fixture
def ws():
    with patch("ishelly.power.connect") as connect:
        yield connect.return_value.__enter__.return_value


def test_power_stream(ws):
    ws.recv.side_effect = [
        '{"id":1,"result":{"id":1,"output":true,"apower":5,"voltage":120}}',
        '{"method":"NotifyStatus","params":{"switch:0":{"apower":9}}}',
        '{"method":"NotifyStatus","params":{"switch:1":{"temperature":{}}}}',
        '{"method":"NotifyStatus","params":{"switch:1":{"apower":0,"output":false}}}',
        '{"method":"NotifyFullStatus","params":{"switch:1":{"voltage":121}}}',
    ]
    stream = Switch(URL, 1).watch_power(timeout=3)
    assert next(stream).apower == 5
    second = next(stream)
    assert not second.output and second.apower == 0 and second.voltage == 120
    assert next(stream).voltage == 121
    assert json.loads(ws.send.call_args.args[0])["src"]
    ws.recv.assert_called_with(timeout=3)
    stream.close()


@pytest.mark.parametrize("nonce", [12345, "abcdef=="])
def test_socket_auth(ws, nonce):
    challenge = {"nonce": nonce, "realm": "plug", "algorithm": "SHA-256"}
    ws.recv.side_effect = [
        json.dumps({"id": 1, "error": {"code": 401, "message": json.dumps(challenge)}}),
        '{"id":2,"result":{"id":0,"output":false,"apower":0}}',
    ]
    stream = Switch(RPCTransport(URL, "example-secret"), 0).watch_power()
    assert next(stream).apower == 0
    raw = ws.send.call_args.args[0]
    assert "example-secret" not in raw
    auth = json.loads(raw)["auth"]

    def sha(value):
        return hashlib.sha256(value.encode()).hexdigest()

    a = sha("admin:plug:example-secret")
    b = sha("dummy_method:dummy_uri")
    assert auth["response"] == sha(f"{a}:{nonce}:00000001:{auth['cnonce']}:auth:{b}")
    stream.close()


def test_bad_password_does_not_loop(ws):
    ws.recv.side_effect = [
        json.dumps(
            {"id": i, "error": {"code": 401, "message": {"realm": "plug", "nonce": 12}}}
        )
        for i in (1, 2)
    ]
    with pytest.raises(ShellyRPCError) as exc:
        next(Switch(RPCTransport(URL, "bad"), 0).watch_power())
    assert exc.value.code == 401 and ws.send.call_count == 2


@pytest.mark.parametrize(
    "at,spec",
    [("08:00", "0 0 8 * * *"), ("23:39", "0 39 23 * * *"), ("00:00", "0 0 0 * * *")],
)
def test_daily(at, spec):
    with patch("ishelly.rpc.requests.post") as post:
        post.return_value.json.return_value = {"id": 1, "result": {"id": 3, "rev": 10}}
        assert Scheduler(URL).daily(at, duration=5).id == 3
        body = post.call_args.kwargs["json"]
        assert body["method"] == "Schedule.Create"
        assert body["params"]["timespec"] == spec
        assert body["params"]["calls"][0]["params"] == {
            "id": 0,
            "on": True,
            "toggle_after": 5,
        }


def test_daily_off_and_move():
    with patch("ishelly.rpc.requests.post") as post:
        post.return_value.json.return_value = {"id": 1, "result": {"id": 3, "rev": 10}}
        scheduler = Scheduler(URL)
        scheduler.daily("20:00", on=False, switch_id=2, enabled=False)
        params = post.call_args.kwargs["json"]["params"]
        assert params["enable"] is False
        assert params["calls"][0]["params"] == {"id": 2, "on": False}
        scheduler.reschedule_daily(3, "23:39")
        assert post.call_args.kwargs["json"]["params"] == {
            "id": 3,
            "timespec": "0 39 23 * * *",
        }
        assert post.call_count == 2


@pytest.mark.parametrize(
    "args",
    [
        {"at": "24:00"},
        {"at": "12:60"},
        {"at": "8am"},
        {"at": "08:00", "duration": 0},
        {"at": "08:00", "duration": float("nan")},
        {"at": "08:00", "on": False, "duration": 5},
        {"at": "08:00", "switch_id": -1},
    ],
)
def test_invalid_daily(args):
    with patch("ishelly.rpc.requests.post") as post, pytest.raises(ValueError):
        Scheduler(URL).daily(**args)
    post.assert_not_called()
