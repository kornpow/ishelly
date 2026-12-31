"""Lazy device connections selected by the context manager protocol."""

from typing import Generic, Optional, Type, TypeVar

from ishelly.async_client import (
    AsyncShellyClient,
    AsyncShellyPlug,
    AsyncShelly2PM,
    AsyncShellyPro4PM,
    AsyncShellyRGBWPM,
)
from ishelly.client import (
    ShellyClient,
    ShellyPlug,
    Shelly2PM,
    ShellyPro4PM,
    ShellyRGBWPM,
)

S = TypeVar("S", bound=ShellyClient)
A = TypeVar("A", bound=AsyncShellyClient)


class Connection(Generic[S, A]):
    """A reusable, non-reentrant context for one device."""

    def __init__(
        self, sync: Type[S], asynchronous: Type[A], url: str, password: Optional[str]
    ):
        self._sync = sync
        self._async = asynchronous
        self._url = url
        self._password = password
        self._active = False
        self._client: Optional[A] = None

    def _start(self) -> None:
        if self._active:
            raise RuntimeError("Connection context already active")
        self._active = True

    def __enter__(self) -> S:
        self._start()
        try:
            return self._sync(self._url, password=self._password)
        except BaseException:
            self._active = False
            raise

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        # The synchronous transport holds no pool between calls.
        self._active = False

    async def __aenter__(self) -> A:
        self._start()
        try:
            client = self._async(self._url, password=self._password)
            await client.__aenter__()
            self._client = client
            return client
        except BaseException:
            self._active = False
            raise

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        assert self._client is not None
        try:
            await self._client.__aexit__(exc_type, exc_value, traceback)
        finally:
            self._client = None
            self._active = False


class _Connector(Generic[S, A]):
    def __init__(self, sync: Type[S], asynchronous: Type[A]):
        self._sync = sync
        self._async = asynchronous

    def __call__(
        self, device_url: str, *, password: Optional[str] = None
    ) -> Connection[S, A]:
        """Use with for blocking calls or async with for native asyncio."""
        return Connection(self._sync, self._async, device_url, password)


connect = _Connector(ShellyPlug, AsyncShellyPlug)
connect_2pm = _Connector(Shelly2PM, AsyncShelly2PM)
connect_pro4pm = _Connector(ShellyPro4PM, AsyncShellyPro4PM)
connect_rgbwpm = _Connector(ShellyRGBWPM, AsyncShellyRGBWPM)
