"""Command-line access to a Shelly plug."""

import argparse
import json
import math
import os
import sys
from typing import Optional, Sequence

from pydantic import BaseModel, ValidationError
from requests.exceptions import RequestException
from websockets.exceptions import WebSocketException

from ishelly import ShellyPlug, ShellyRPCError, Schedule, ShellyDiscovery
from ishelly.components.switch import SwitchSetParams


def seconds(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("expected positive finite seconds")
    return number


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="ishelly",
        description="Control switch 0 on a Shelly plug",
        epilog="Find devices with ishelly discover --help",
    )
    root.add_argument(
        "--json", action="store_true", help="compact JSON, one record per line"
    )
    root.add_argument("host", help="device IP address or hostname")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("on").add_argument("--duration", type=seconds)
    commands.add_parser("off")
    commands.add_parser("power").add_argument("--watch", action="store_true")
    jobs = commands.add_parser("schedule").add_subparsers(dest="action", required=True)
    jobs.add_parser("list")
    daily = jobs.add_parser("daily", help="turn on daily at device local time")
    daily.add_argument("at", metavar="HH:MM")
    daily.add_argument("--duration", type=seconds)
    for name in ("pause", "resume", "duration", "move", "delete"):
        job = jobs.add_parser(name)
        job.add_argument("id", type=int)
        if name == "duration":
            job.add_argument("seconds", type=seconds)
        if name == "move":
            job.add_argument("at", metavar="HH:MM")
    return root


def describe(job: Schedule) -> str:
    timing = job.timespec
    fields = timing.split()
    if (
        len(fields) == 6
        and fields[0] == "0"
        and fields[3:] == ["*"] * 3
        and all(x.isdecimal() and len(x) <= 2 for x in fields[1:3])
    ):
        timing = f"daily {int(fields[2]):02}:{int(fields[1]):02}"
    actions = []
    for call in job.calls:
        params = call.params if isinstance(call.params, dict) else {}
        if call.method == "Switch.Set" and isinstance(params.get("on"), bool):
            label = f"switch {params.get('id', '?')} {'on' if params['on'] else 'off'}"
            if params.get("toggle_after") is not None:
                label += f" for {params['toggle_after']}s"
            actions.append(label)
        else:
            actions.append(call.method)
    return f"{job.id}  {'enabled' if job.enable else 'paused'}  {timing}  {', '.join(actions)}"


def run(args: argparse.Namespace) -> None:
    plug = ShellyPlug(args.host, password=os.getenv("ISHELLY_PASSWORD"))

    def emit(result: BaseModel) -> None:
        print(
            result.model_dump_json(exclude_none=True, indent=None if args.json else 2),
            flush=True,
        )

    if args.command == "status":
        emit(plug.get_status())
    elif args.command in ("on", "off"):
        emit(
            plug.switch.set(
                SwitchSetParams(
                    id=0,
                    on=args.command == "on",
                    toggle_after=getattr(args, "duration", None),
                )
            )
        )
    elif args.command == "power":
        if args.watch:
            for reading in plug.switch.watch_power():
                emit(reading)
        else:
            emit(plug.switch.get_status())
    else:
        jobs = plug.schedule
        if args.action == "list":
            result = jobs.list()
            if args.json:
                emit(result)
            else:
                print("\n".join(map(describe, result.jobs)) or "No schedules")
        elif args.action == "daily":
            emit(jobs.daily(args.at, duration=args.duration))
        elif args.action == "move":
            emit(jobs.reschedule_daily(args.id, args.at))
        elif args.action == "duration":
            emit(jobs.set_duration(args.id, args.seconds))
        elif args.action == "delete":
            emit(jobs.delete(args.id))
        else:
            emit(jobs.set_enabled(args.id, args.action == "resume"))


def discover(argv: Sequence[str]) -> None:
    cli = argparse.ArgumentParser(
        prog="ishelly discover",
        description="Find local Shellys via mDNS or a direct scan",
    )
    cli.add_argument("--json", action="store_true")
    options = cli.add_mutually_exclusive_group()
    options.add_argument(
        "--scan",
        action="store_true",
        help="scan the automatically detected private IPv4 LAN",
    )
    options.add_argument(
        "--network",
        metavar="CIDR",
        help="scan a specific IPv4 subnet (/22 or narrower)",
    )
    args = cli.parse_args(argv)
    devices = ShellyDiscovery(args.network, scan=args.scan).discover()
    if args.json:
        print(json.dumps([d.model_dump(mode="json") for d in devices]))
    elif devices:
        for d in devices:
            print(
                f"{d.ip}  {d.app}  {d.model}  Gen {d.gen}  firmware {d.ver}  auth {'on' if d.auth_en else 'off'}"
            )
    else:
        print(
            "No Shellys found."
            if args.scan or args.network
            else "No Shellys found via mDNS. Try ishelly discover --scan."
        )


def main(argv: Optional[Sequence[str]] = None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    try:
        if tokens[:1] == ["discover"]:
            discover(tokens[1:])
        elif tokens[:2] == ["--json", "discover"]:
            discover(["--json", *tokens[2:]])
        else:
            run(parser().parse_args(tokens))
    except KeyboardInterrupt:
        return 130
    except (
        OSError,
        RequestException,
        WebSocketException,
        ShellyRPCError,
        ValueError,
    ) as exc:
        message = (
            "Invalid device response" if isinstance(exc, ValidationError) else str(exc)
        )
        print(f"ishelly: {message}", file=sys.stderr)
        return 1
    return 0
