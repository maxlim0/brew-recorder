"""iKape K2 / K2 Pro (CERA+ PCM03S) espresso machine over BLE."""
from ...device import Device
from . import cli, follow

DEVICE = Device(
    kind="machine", model="k2", title="iKape K2 espresso machine", help=cli.__doc__,
    matches=cli.is_machine, add_commands=cli.add_commands, run=cli.run,
    add_record_args=follow.add_record_args, record_opts=follow.record_opts, follow=follow.follow,
)
