"""Switch power readings from Shelly's inbound WebSocket RPC channel."""

import hashlib
import json
import secrets
from typing import Generator, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel
from websockets.sync.client import connect

from ishelly.rpc import RPCTransport, ShellyRPCError


class PowerReading(BaseModel):
    id: int
    output: bool
    apower: Optional[float] = None
    voltage: Optional[float] = None
    current: Optional[float] = None
    pf: Optional[float] = None
    freq: Optional[float] = None


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _digest(message, password):
    # Shelly uses fixed method and URI values for non-HTTP RPC channels.
    try:
        challenge = json.loads(message) if isinstance(message, str) else message
        realm, nonce = challenge["realm"], challenge["nonce"]
        if challenge.get("algorithm", "SHA-256").upper() != "SHA-256":
            raise ValueError
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ShellyRPCError(
            "Switch.GetStatus", "Invalid digest challenge", 401
        ) from exc

    cnonce = secrets.randbits(31)
    nc = "00000001"
    ha1 = _sha256(f"admin:{realm}:{password}")
    ha2 = _sha256("dummy_method:dummy_uri")
    return {
        "realm": realm,
        "username": "admin",
        "nonce": nonce,
        "cnonce": cnonce,
        "nc": nc,
        "algorithm": "SHA-256",
        "response": _sha256(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}"),
    }


class PowerSubscription:
    """Shared WebSocket state for the initial snapshot and subsequent deltas."""

    def __init__(self, url, switch_id, password):
        endpoint = urlsplit(url)
        scheme = {"http": "ws", "https": "wss"}[endpoint.scheme]
        self.url = endpoint._replace(scheme=scheme).geturl()
        self.key = f"switch:{switch_id}"
        self.password = password
        self.reading = None
        self.request = {
            "id": 1,
            "src": f"ishelly-{secrets.token_hex(6)}",
            "method": "Switch.GetStatus",
            "params": {"id": switch_id},
        }

    def receive(self, raw):
        """Return a reading, a serialized challenge response, or None."""
        frame = json.loads(raw)
        req = self.request
        if frame.get("id") == req["id"]:
            if "error" in frame:
                error = frame["error"]
                code = error.get("code")
                if code == 401 and self.password is not None and "auth" not in req:
                    req["auth"] = _digest(error.get("message"), self.password)
                    req["id"] += 1
                    return json.dumps(req)
                raise ShellyRPCError(req["method"], error.get("message"), code)
            self.reading = PowerReading.model_validate(frame["result"])
            return self.reading
        if self.reading is not None and frame.get("method") in (
            "NotifyStatus",
            "NotifyFullStatus",
        ):
            delta = frame["params"].get(self.key)
            if delta and PowerReading.model_fields.keys() & (delta.keys() - {"id"}):
                self.reading = PowerReading.model_validate(
                    {**self.reading.model_dump(), **delta}
                )
                return self.reading
        return None


def stream_power(
    rpc: RPCTransport, switch_id: int, timeout: Optional[float]
) -> Generator[PowerReading, None, None]:
    sub = PowerSubscription(rpc.url, switch_id, rpc.auth.password if rpc.auth else None)
    with connect(sub.url, proxy=None, open_timeout=5, close_timeout=2) as ws:
        ws.send(json.dumps(sub.request))
        while True:
            event = sub.receive(ws.recv(timeout=timeout))
            if isinstance(event, str):
                ws.send(event)
            elif event is not None:
                yield event
