"""Shared transport for Shelly JSON-RPC commands."""

import requests

from ishelly.components.base import JSONRPCRequest


def rpc_url(device_url: str) -> str:
    device_url = device_url.rstrip("/")
    if "://" not in device_url:
        device_url = f"http://{device_url}"
    return f"{device_url}/rpc"


class ShellyRPCError(RuntimeError):
    """The device rejected a command or returned an invalid RPC envelope."""

    def __init__(self, method, message, code=None):
        self.method = method
        self.code = code
        self.message = message
        detail = f" ({code})" if code is not None else ""
        super().__init__(f"{method} failed{detail}: {message}")


def call_rpc(
    url: str,
    request: JSONRPCRequest,
    *,
    allow_null: bool = False,
    exclude_none: bool = False,
    timeout: float = 5,
    auth=None,
) -> dict:
    options = {"auth": auth, "allow_redirects": False} if auth is not None else {}
    response = requests.post(
        url,
        json=request.model_dump(exclude_none=exclude_none),
        timeout=timeout,
        **options,
    )
    return parse_response(response, request, allow_null)


def parse_response(response, request: JSONRPCRequest, allow_null: bool) -> dict:
    """Validate the same RPC envelope for both HTTP clients."""
    response.raise_for_status()
    try:
        body = response.json()
    except ValueError as exc:
        raise ShellyRPCError(request.method, "invalid JSON response") from exc

    if isinstance(body, dict) and body.get("id", request.id) == request.id:
        error = body.get("error")
        if isinstance(error, dict):
            raise ShellyRPCError(
                request.method, error.get("message", "device error"), error.get("code")
            )
        if error is None and "result" in body:
            result = body["result"]
            if isinstance(result, dict):
                return result
            if result is None and allow_null:
                return {}
    raise ShellyRPCError(request.method, "invalid RPC response")


class RPCTransport:
    """Per-device credentials and endpoint shared by component clients."""

    def __init__(self, url: str, password=None):
        self.url = url
        self.auth = (
            requests.auth.HTTPDigestAuth("admin", password)
            if password is not None
            else None
        )

    def __call__(self, request: JSONRPCRequest, **kwargs) -> dict:
        return call_rpc(self.url, request, auth=self.auth, **kwargs)


class RPCComponent:
    def __init__(self, device_rpc_url):
        self._rpc = (
            device_rpc_url
            if isinstance(device_rpc_url, RPCTransport)
            else RPCTransport(device_rpc_url)
        )
        self.device_rpc_url = self._rpc.url
