# ishelly
A shelly api wrapper library which uses pydantic models to use the api and as much of the shelly v2 features as possible. No shelly v1 support planned.

This library was built with the support of the LightningSpore open-source mushroom growing project: 
- https://lightningspore.com
- https://github.com/lightningspore/mushroom-monorepo

## Supported Devices

**Available Devices**
- Shelly Plug US
- Shelly 2PM
- Shelly Pro 4PM

## Install
```bash
pip install ishelly
```


## Command line

From a checkout, use `uv run ishelly`. Set `ISHELLY_PASSWORD` in the environment for a password-protected device. Commands use switch 0 on a plug. Times use the device's local clock.

```sh
uv run ishelly plug.local status
uv run ishelly --json plug.local schedule list
uv run ishelly plug.local power --watch
```

Use Ctrl-C to stop watching. With `--json`, each reading is a separate JSON line. Errors go to stderr with a nonzero exit code.

These examples change device state. Replace 2 with an ID from `schedule list`. Each `daily` command creates a new job.

```sh
uv run ishelly plug.local on --duration 10
uv run ishelly plug.local off
uv run ishelly plug.local schedule daily 08:00 --duration 10
uv run ishelly plug.local schedule duration 2 15
uv run ishelly plug.local schedule move 2 09:30
uv run ishelly plug.local schedule pause 2
uv run ishelly plug.local schedule resume 2
```

The equivalent Python methods are `plug.schedule.set_duration(2, seconds=15)`, `plug.schedule.pause(2)` and `plug.schedule.resume(2)`. Use `await` with the async client. Duration edits read the job and replace only its action list. They require a single Switch.Set action that turns a switch on. Avoid concurrent edits to that action.

## Usage

### One connection API for sync and async

Use `with` for blocking code and `async with` inside a coroutine. Both paths
use the same commands and response models. Creating the context makes no
network requests. Entering it reads device information.

```python
from ishelly import connect

with connect("plug.local") as plug:
    print(plug.schedule.list())


async def read_jobs():
    async with connect("plug.local") as plug:
        return await plug.schedule.list()
```

Use `connect_2pm`, `connect_pro4pm`, or `connect_rgbwpm` for other models.
All four accept `password=`. Async exit closes streams and the HTTP pool,
including when an exception occurs. Create separate contexts for concurrent
sessions. Existing direct client constructors remain available.

### Read a Shelly Plug US

Replace the example address with your plug's IP address or hostname. This reads
the relay state and power without changing the output.

```python
from ishelly.client import ShellyPlug

plug = ShellyPlug("192.168.1.56")
status = plug.switch.get_status()
print(f"{plug.shelly_app} is {'on' if status.output else 'off'}, {status.apower} W")
```

Device information and component calls use a five-second connect and read
timeout. Sync HTTP and connection failures raise Requests exceptions. Device errors
and invalid RPC responses raise `ishelly.ShellyRPCError`. Its `method`, `code`
and `message` attributes expose the details without parsing the exception text.

### Async device clients

Use one client per device and reuse it across calls. Entering the context
loads device information. Exiting closes the HTTP connection pool and any
active WebSockets, including when you break out of the loop.

```python
import asyncio
from ishelly import AsyncShellyPlug

async def main():
    async with AsyncShellyPlug("192.168.1.56") as plug:
        switch, schedules = await asyncio.gather(
            plug.switch.get_status(), plug.schedule.list()
        )
        print(switch.apower, len(schedules.jobs))
        async for reading in plug.switch.watch_power(timeout=60):
            print(reading.apower, reading.voltage)
            break

asyncio.run(main())
```

`AsyncShellyClient`, `AsyncShellyPlug`, `AsyncShelly2PM`, `AsyncShellyPro4PM`,
and `AsyncShellyRGBWPM` accept the same host and optional `password=` as the
sync clients. Await device and component methods. Use `async for` directly
on `watch_power()`. To end a stream early while keeping the client open,
call `await stream.aclose()` in a `finally` block. If you manage a client
outside a context, call `await client.aclose()` when done. The constructor
does no network I/O. Only context entry initializes `shelly_app` and `shelly_gen`.

Async HTTP failures raise `httpx.HTTPError` subclasses. Device RPC failures
raise the same `ShellyRPCError` as the sync client. Stream timeouts raise
`asyncio.TimeoutError`. Streams do not automatically reconnect.

Try a read-only example from the repo. Add `--auth` to prompt for a password.

```bash
uv run examples/async_status.py 192.168.1.56 --watch
```

### Connect to a password-protected plug

Supply the existing device password to any device client. Omit it when
authentication is disabled. Creating a client does not set or change the
device password. The device information endpoint can succeed before a
protected command checks the password.

```python
from getpass import getpass
from ishelly import ShellyPlug

plug = ShellyPlug("192.168.1.56", password=getpass("Shelly password: "))
print(plug.switch.get_status().output)
```

The client uses [Shelly digest authentication](https://shelly-api-docs.shelly.cloud/gen2/General/Authentication/)
for HTTP and WebSocket calls. Digest authentication does not encrypt traffic.
Use a trusted network. A rejected HTTP password raises `requests.HTTPError` (sync) or `httpx.HTTPStatusError` (async)
with status 401. A rejected WebSocket password raises `ShellyRPCError`
with code 401.

### Watch live power

```python
from contextlib import closing

with closing(plug.switch.watch_power()) as readings:
    for reading in readings:
        print(reading.apower, "W", reading.voltage, "V", reading.current, "A")
```

The first reading is a snapshot. Later readings arrive when the device
publishes switch updates over [WebSocket RPC](https://shelly-api-docs.shelly.cloud/gen2/General/RPCChannels/#websocket).
Each reading includes the last known values for unchanged fields. Unsupported
measurements are `None`. For a multi-channel device use
`device.switch[0].watch_power()`. Pass `timeout=60` to raise `TimeoutError`
after 60 seconds without an incoming frame. The default waits indefinitely.
Close the stream when done. If disconnected, start a new stream to reconnect.

### Daily schedules

These examples write to the device. Each `daily()` call creates a new job,
even when a matching job already exists. Times use the device's configured
time zone and 24-hour `HH:MM` format.

```python
# Turn on at 8 AM for five seconds.
job = plug.schedule.daily("08:00", duration=5)

# Move that same job to 11:39 PM, preserving its actions and enabled state.
plug.schedule.reschedule_daily(job.id, "23:39")

# Create a separate daily off command, initially disabled.
off_job = plug.schedule.daily("20:00", on=False, enabled=False)
```

Omit `duration` for an on command without a timer. Use `switch_id=1` for
the second channel on a multi-channel device. To move an existing job, use
its ID from `plug.schedule.list().jobs` directly with `reschedule_daily()`.

### Inspect device capabilities and health

```python
from ishelly import ShellyPlug

plug = ShellyPlug("192.168.1.56")
methods = set(plug.list_methods().methods)
status = plug.get_status()  # One request for all components
print(status.sys.uptime, status.sys.time)
print(status.model_dump()["switch:0"]["output"])
if "Wifi.GetStatus" in methods:
    print(plug.wifi.get_status().rssi)
if "Webhook.ListSupported" in methods:
    print(list(plug.webhook.list_supported().types))
```

Use `plug.get_config()` for a configuration snapshot. For individual reads,
`plug.sys`, `plug.wifi`, `plug.ble`, `plug.cloud`, `plug.mqtt`, and `plug.ws`
each expose `get_status()` and `get_config()`. Use `model_dump()` to access
firmware-specific fields. Configuration can contain sensitive network and
location details, so avoid logging full responses.

`plug.get_components(offset=0)` and `plug.list_timezones(offset=0)` return
one page each. Advance the offset by the number of entries received until
you reach `total` or receive an empty page. `plug.wifi.list_ap_clients()`
returns `None` when unavailable. An empty `ap_clients` list means no clients
are connected.

### Device management

Check installed and available firmware without installing anything.
An empty response leaves both release channels set to `None`.

```python
print(plug.get_device_info().ver)
updates = plug.check_for_update()
if updates.stable:
    print(updates.stable.version)
if updates.beta:
    print(updates.beta.version)
```

The following commands change device state. Use `plug.sys.sync_time()` to
copy the computer's clock once, or `plug.sys.set_time(1737104483.546)` to
set explicit UTC Unix seconds. Neither changes the time zone. The device's
[NTP synchronization](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Sys/#syssettime)
can override a manual setting.

`plug.reboot()` requests a restart after one second. Use
`plug.reboot(delay_ms=5000)` for a five-second delay. The
[device](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Shelly/#shellyreboot)
enforces a minimum of 500 ms. The call returns on acknowledgement.
Rebooting interrupts connections and may affect output state.

#### Plug US firmware 1.7.6 coverage

The tested plug advertised 83 RPC methods. The library wraps 54, counting
each method once. Switch, Schedule, Script and KVS have wrappers for every
method advertised by this plug. The following 29 methods lack public wrappers.

| Component | Missing methods |
| --- | --- |
| Shelly | DetectLocation, FactoryReset, Identify, PutTLSClientCert, PutTLSClientKey, PutUserCA, ResetWiFiConfig, SetAuth, Update |
| OTA | Abort, Commit, Data, Revert, Start, Update, Write |
| Sys | SetConfig |
| Wifi | Scan, SetConfig |
| BLE | CloudRelay.List, CloudRelay.ListInfos, SetConfig |
| Cloud, Mqtt, WS | SetConfig on each |
| HTTP | GET, POST, Request |
| Webhook | DeleteAll |

This firmware does not advertise `Webhook.GetStatus`. Check `list_methods()`
before relying on it. Method availability can vary by firmware and settings.

### Pause or resume a schedule

Use the job ID from `plug.schedule.list().jobs`. This example pauses job 1.
Pass `True` to resume it. Only the enabled flag changes, so the timing and
actions are preserved. Pausing a job leaves the current outlet state alone.

```python
plug.schedule.set_enabled(1, False)
```

### Switch Control
```python
from ishelly.components.switch import *
from ishelly.components.schedule import *
from ishelly.components.shelly import *
from ishelly.client import ShellyPlug, Shelly2PM, ShellyPro4PM

# Initialize a Shelly Pro 4PM device object
plug_pro = ShellyPro4PM("http://192.168.1.125")

# Switch IDs for the high power outlets
switch_id_high_power_1 = 0
switch_id_high_power_2 = 3

# Step 1: Create a schedule to turn on the high power outlet 1 every 5 minutes
timespec_on = "0 */5 * * * *"
turn_on = SwitchSetRequest(
    id=1,
    params=SwitchSetParams(id=switch_id_high_power_1, toggle_after=90, on=True),
)

# Step 2: Add the scheduled task to the device
plug_pro.schedule.create(enable=True, timespec=timespec_on, calls=[turn_on])


# Step 3: Print the current schedules on the device
current_schedule = plug_pro.schedule.list()
for task in current_schedule.jobs:
    print(task)


# Step 4: Update an existing schedule (ID 4) to turn on the high power outlet 1 every 5 minutes
plug_pro.schedule.update(4, False, "0 */5 * * * *", calls=[turn_on])

# Step 5: Delete the schedule with ID 4
plug_pro.schedule.delete(4)
```

### JavaScript Scripts

Shelly Gen2 devices can run JavaScript scripts on-device. Scripts can toggle outputs,
respond to events, run timers, and more. Up to 3 scripts can run simultaneously.

> **Upload limit**: The device accepts at most ~8 KB per `PutCode` call. For larger
> scripts use `put_code_from_file`, which automatically splits the file into 1024-byte
> chunks using the `append` flag — matching Shelly's own recommended tooling.

#### Inline script (small scripts)

```python
from ishelly.client import ShellyPlug
from ishelly.components.script import ScriptConfig

plug = ShellyPlug("192.168.1.38")

# 1. Create a script slot
s = plug.script.create("1min-cycle")

# 2. Upload JavaScript code
CODE = """
var on = true;
function cycle() {
  Shelly.call("Switch.Set", {id: 0, on: on}, null, null);
  on = !on;
  Timer.set(60000, false, cycle, null);
}
cycle();
"""
plug.script.put_code(s.id, CODE)

# 3. Enable auto-start on boot
cfg = ScriptConfig(id=s.id, name="1min-cycle", enable=True)
plug.script.set_config(s.id, cfg)

# 4. Start it now
plug.script.start(s.id)
```

#### Upload from a file (large scripts)

```python
from ishelly.client import ShellyPlug
from ishelly.components.script import ScriptConfig

plug = ShellyPlug("192.168.1.38")

s = plug.script.create("my-script")

# Uploads in 1024-byte chunks automatically
total_bytes = plug.script.put_code_from_file(s.id, "my_script.js")
print(f"Uploaded {total_bytes} bytes")

cfg = ScriptConfig(id=s.id, name="my-script", enable=True)
plug.script.set_config(s.id, cfg)
plug.script.start(s.id)
```

#### Managing scripts

```python
# List all scripts
for script in plug.script.list().scripts:
    print(script.id, script.name, "running:", script.running)

# Check status (memory usage, errors)
status = plug.script.get_status(1)
print(f"running={status.running} mem_used={status.mem_used} mem_free={status.mem_free}")

# Stop and delete
plug.script.stop(1)
plug.script.delete(1)
```

### Device discovery

```sh
uv run ishelly discover
uv run ishelly discover --json
uv run ishelly discover --scan
uv run ishelly discover --network 192.168.1.0/24
```

Default discovery listens for `_shelly._tcp.local.` for two seconds on private
IPv4 interfaces. It checks each local candidate with `Shelly.GetDeviceInfo`
over HTTP on port 80. Only devices returning valid metadata appear. No
password is sent. JSON output is an array including the address, ID, app,
model, generation, firmware version and authentication flag.

If multicast is unavailable or a device does not advertise, use `--scan`
to query the hosts on your private LAN directly. Select `--network` when
multiple networks are present. Direct scans allow up to 1,024 addresses
and run up to 32 requests concurrently. If both modes return nothing,
check local network permissions for your Python interpreter.

```python
from ishelly import ShellyDiscovery

discovery = ShellyDiscovery()
for device in discovery.discover():
    print(device.ip, device.app, device.ver)

# For a direct scan returning IPv4Address objects
addresses = ShellyDiscovery("192.168.1.0/24").discover_devices()


async def find_devices():
    return await discovery.discover_async()
```

The no-argument constructor now browses mDNS. Pass an explicit CIDR to
retain the old direct scan behavior, or use `ShellyDiscovery(scan=True)`
to detect the subnet.

## Example
The above example code, and more is located at: [examples](examples)

---

## Alternatives

| Library | PyPI | Style | Gen2 | Notes |
|---|---|---|---|---|
| **aioshelly** | [`aioshelly`](https://pypi.org/project/aioshelly/) | async (`asyncio`) | ✅ | Official Home Assistant library. Actively maintained. Requires Python ≥ 3.11. No Pydantic models — designed for HA integration, not general scripting. |
| **pyShelly** | [`pyShelly`](https://pypi.org/project/pyShelly/) | sync | ⚠️ partial | Gen1-focused. Last release Dec 2024. Less comprehensive Gen2 support. |

**ishelly** is the right choice if you want:
- Synchronous, script-friendly API (no `async/await` boilerplate)
- Typed Pydantic models for all requests and responses
- Full Gen2 component coverage: Switch, Schedule, KVS, Script, Webhook
- Python 3.9+



### Maintaining async support

Edit common component registration in `ShellyClient._init_components` and RPC methods in the synchronous client and components, then regenerate
`ishelly/async_components.py` and run the tests. The generator uses Python's
syntax tree at development time. The installed library has no build step.

```bash
uv run --locked --extra dev python tools/generate_async.py
uv run --locked --extra dev pytest tests
```

### Continuous integration and releases

GitHub Actions runs Ruff, checks that generated async methods are current,
and tests Python 3.9 through 3.14. The Python 3.13 job writes coverage to
the run summary and uploads XML. The build job checks the wheel and source
distribution with Twine and imports each in an isolated environment.

To release, update the project version in `pyproject.toml`, refresh `uv.lock`,
and commit both. Push a tag matching the package version exactly, such as
`v0.2.0` for version `0.2.0`. This triggers a public PyPI release after all
checks pass. Ordinary branch pushes and pull requests skip publishing.

PyPI trusts the GitHub Actions workflow `.github/workflows/tests.yml` in
`kornpow/ishelly` through the `pypi` environment. If you rename the workflow,
update the trusted publisher configuration in PyPI.
