"""Devices the hub knows. The order matters: the first one selected in a recording is the main one."""
from .bookoo import DEVICE as BOOKOO
from .k2 import DEVICE as K2

DEVICES = (BOOKOO, K2)
