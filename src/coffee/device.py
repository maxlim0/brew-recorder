"""What a device has to provide to plug into the hub (`coffee`).

A new device (another scale, a kettle, a grinder) is a package in `coffee/devices/` that exports one
`Device`, plus its line in `coffee/devices/__init__.py`. The hub then gives it:

  coffee <kind> <action>          its own commands (`add_commands`, `run`)
  coffee record --<kind> ...      a place in the common recording (`add_record_args`, `record_opts`, `follow`)
  coffee scan                     its name in the list of devices nearby (`matches`)
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Any, Awaitable, Callable


@dataclass(frozen=True)
class Device:
    kind: str   # role and command name: "scale", "machine", later "kettle"
    model: str  # written to the recording's meta line: "bookoo", "k2"
    title: str  # for people, in help and scan
    help: str   # long help of `coffee <kind>`

    matches: Callable[[Any, Any], bool]  # (BLEDevice, AdvertisementData) -> is it this device

    # `coffee <kind> <action>`: subcommands go to dest="action"; `run` may call error(text) for bad arguments.
    add_commands: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace, Callable[[str], None]], None]

    # `coffee record --<kind>`: every option is named --<kind>-<option> and defaults to None, so the hub
    # can tell that it was given. `record_opts` turns them into keyword arguments of `follow`
    # (ValueError = bad arguments) and must demand --yes for anything that changes the device.
    add_record_args: Callable[[Any], None]
    record_opts: Callable[[argparse.Namespace], dict]

    # follow(session, **opts): write JSONL lines through session.write with session.t() until cancelled.
    # It reconnects by itself. Returning means "the brew is over" (the scale does it when switched off).
    follow: Callable[..., Awaitable[None]]
