"""Read device status and optionally follow power updates. No device writes."""

import argparse
import asyncio
from getpass import getpass
from typing import Optional

from ishelly import AsyncShellyPlug


async def main(host: str, password: Optional[str], watch: bool) -> None:
    async with AsyncShellyPlug(host, password=password) as plug:
        switch, schedules = await asyncio.gather(
            plug.switch.get_status(), plug.schedule.list()
        )
        print(
            f"{plug.shelly_app}: {'on' if switch.output else 'off'}, {switch.apower} W"
        )
        print(f"{sum(job.enable for job in schedules.jobs)} enabled schedules")
        if watch:
            async for reading in plug.switch.watch_power():
                print(f"{reading.apower} W, {reading.voltage} V, {reading.current} A")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="Device IP address or hostname")
    parser.add_argument("--auth", action="store_true", help="Prompt for a password")
    parser.add_argument("--watch", action="store_true", help="Stream power readings")
    args = parser.parse_args()
    password = getpass("Shelly password: ") if args.auth else None
    try:
        asyncio.run(main(args.host, password, args.watch))
    except KeyboardInterrupt:
        pass
