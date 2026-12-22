"""BOOKOO Themis Ultra scale."""
from ...device import Device
from . import cli, follow

DEVICE = Device(
    kind="scale", model="bookoo", title="BOOKOO Themis Ultra scale", help=cli.__doc__,
    matches=cli.is_scale, add_commands=cli.add_commands, run=cli.run,
    add_record_args=follow.add_record_args, record_opts=follow.record_opts, follow=follow.follow,
)
