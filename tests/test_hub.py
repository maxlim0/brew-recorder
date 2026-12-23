"""Hub checks without hardware: uv run python -m unittest discover tests"""
import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coffee.cli import build_parser, main, selected
from coffee.device import Device
from coffee.devices import DEVICES
from coffee.devices.bookoo import follow as scale_follow
from coffee.devices.bookoo import protocol as p
from coffee.devices.k2 import follow as machine_follow
from coffee.devices.k2 import protocol as k2
from coffee.record import record


def pick(*argv):
    return [(d.kind, opts) for d, opts in selected(build_parser().parse_args(["record", *argv]))]


def fake(kind, follow):
    return Device(kind, kind, kind, "", None, None, None, None, None, follow)


def run_record(devices):
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
        asyncio.run(asyncio.wait_for(record("x", Path(tmp), devices, show_plot=False), 10))
        f, = Path(tmp).glob("*.jsonl")
        return [json.loads(x) for x in f.read_text().splitlines()], out.getvalue()


class Options(unittest.TestCase):
    def test_selection(self):
        self.assertEqual([k for k, _ in pick("v60")], ["scale"])
        self.assertEqual([k for k, _ in pick("v60", "--machine")], ["machine"])
        self.assertEqual([k for k, _ in pick("v60", "--machine", "--scale")], ["scale", "machine"])

    def test_values(self):
        (_, scale), (_, machine) = pick("e", "--scale", "--machine", "--scale-beeps", "55,25,1:30",
                                        "--machine-set", "temp=92,flow=3", "--yes")
        self.assertEqual(scale["beeps"], [25.0, 55.0, 90.0])
        self.assertEqual(machine["want"], {"temp": 92, "flow": 3})

    def test_refused(self):
        for argv, why in ((["--machine-set", "flow=3", "--yes"], "needs --machine"),
                          (["--machine", "--scale-beeps", "25"], "needs --scale"),
                          (["--machine", "--machine-set", "flow=3"], "add --yes"),
                          (["--machine", "--machine-stop-at", "18", "--yes"], "needs --scale"),
                          (["--scale", "--machine", "--machine-stop-at", "18"], "add --yes"),
                          (["--machine", "--machine-set", "speed=3", "--yes"], "bad setting")):
            with self.assertRaisesRegex(ValueError, why):
                pick("e", *argv)

    def test_machine_changes_need_yes(self):
        for argv in (["machine", "set", "--flow", "3"], ["machine", "start", "brew"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
                main(argv)
            self.assertIn("add --yes", err.getvalue())

    def test_kinds_unique(self):
        self.assertEqual(len({d.kind for d in DEVICES}), len(DEVICES))


class Recording(unittest.TestCase):
    def test_main_ends_it_and_others_only_join(self):
        async def main_device(s):
            await asyncio.sleep(0.1)
            s.write({"type": "w", "t": s.t()})

        async def forever(s):
            s.write({"type": "other", "t": s.t()})
            await asyncio.Event().wait()

        async def broken(s):
            raise RuntimeError("no radio")

        lines, out = run_record([(fake("scale", main_device), {}), (fake("machine", forever), {}),
                                 (fake("kettle", broken), {})])
        self.assertEqual([x["type"] for x in lines], ["meta", "other", "w"])
        self.assertEqual(lines[0]["devices"], {"scale": "scale", "machine": "machine", "kettle": "kettle"})
        self.assertIn("kettle failed: no radio", out)

    def test_scale_session(self):
        """Fake BLE scale: weight packets, one beep, no unit id in the file, switched off = stop."""
        sent = []

        def weight(ms):  # layout: see protocol.parse
            b = bytearray(20)
            b[0], b[1] = p.PRODUCT, p.TYPE_WEIGHT
            b[2:5] = ms.to_bytes(3, "big")
            b[-1] = p.checksum(b[:-1])
            return b

        class Client:
            def __init__(self, dev, disconnected_callback):
                self.gone = disconnected_callback

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                pass

            async def start_notify(self, uuid, cb):
                if uuid == p.WEIGHT_CHAR_UUID:
                    async def feed():
                        for ms in (900, 1100):
                            cb(None, weight(ms))
                            await asyncio.sleep(0.05)
                        self.gone(self)
                    self.task = asyncio.create_task(feed())

            async def write_gatt_char(self, uuid, data, response):
                sent.append(bytes(data))

        dev = mock.Mock()
        dev.name = "BOOKOO_SC_U 123456"
        find = mock.AsyncMock(side_effect=[None, dev, None])
        scale = next(d for d in DEVICES if d.kind == "scale")
        real = p.parse

        def parse(pkt):
            msg = real(pkt)
            self.assertIsInstance(msg, p.Weight)
            msg = mock.Mock(spec=p.Weight, ms=msg.ms, grams=msg.grams, flow=msg.flow, battery=80, beep=2)
            msg.__class__ = p.Weight
            return msg

        with mock.patch.object(scale_follow, "find", find), mock.patch.object(scale_follow, "BleakClient", Client), \
                mock.patch.object(p, "parse", parse):
            lines, _ = run_record([(scale, {"beeps": [1.0], "target": None, "autooff": 30, "grace": 1.0})])
        self.assertEqual([x["type"] for x in lines], ["meta", "conn", "w", "w", "beep", "conn", "conn"])
        self.assertEqual(lines[0]["beeps"], [1.0])
        self.assertEqual([x["state"] for x in lines if x["type"] == "conn"], ["connected", "disconnected", "gone"])
        self.assertIn(p.command(p.CMD_BEEP, 0, 2), sent)
        self.assertNotIn("123456", json.dumps(lines))


class StopByWeight(unittest.TestCase):
    def fired(self, readings):
        s = machine_follow.StopAt(18)
        return next((t for t, g in readings if s.reached(t, g)), None)

    def test_when(self):
        shot = [(i / 10, i * 0.1) for i in range(300)]  # 1 g/s
        self.assertAlmostEqual(self.fired(shot), 18.4, delta=0.11)
        self.assertIsNone(self.fired([(i / 10, 197.0) for i in range(100)]))  # untared cup
        spike = [(0, 0), (0.1, 20), (0.2, 25), (0.3, 20), (0.4, 0.1)]  # button press
        self.assertIsNone(self.fired(spike))
        self.assertIsNone(self.fired([(0, 0)] + [(i / 10, 60) for i in range(1, 50)]))  # hand on the cup

    def run_shot(self, stops_after):
        """Fake machine that obeys the Nth stop command."""
        sent, m = [], mock.Mock(last={})

        def state(st):
            m.on_reply(k2.Reply(k2.GET_STATE, b"", 0, {"state": st, "error": "ok", "temp_c": 92}))

        async def write(uuid, data, response):
            if data[4] == k2.SET_WORK_STATE:
                sent.append(bytes(data))
                if len(sent) == stops_after:
                    state("standby")
        m.c.write_gatt_char = write

        async def scale(s):
            await asyncio.sleep(0.05)
            s.weight(0, 0); s.weight(1, 20); s.weight(2, 20)  # not brewing: nothing may be sent
            state("brewing")
            for t, g in ((3, 0), (4, 18.5), (4.5, 19), (5, 20), (6, 21)):
                s.weight(t, g)
            await asyncio.sleep(0.5)

        async def machine(s):
            await machine_follow.watch_state(m, s, asyncio.Event(), 18.0)

        with mock.patch.object(machine_follow, "STOP_WAIT_S", 0.06), mock.patch.object(machine_follow, "STOP_TRIES", 3):
            lines, out = run_record([(fake("scale", scale), {}), (fake("machine", machine), {})])
        return sent, [x for x in lines if x["type"] == "k2_stop"], out

    def test_sent_until_it_stops(self):
        sent, (line,), out = self.run_shot(2)
        self.assertEqual(sent, [k2.work_state(k2.HEAT_EXTRACT, False)] * 2)
        self.assertEqual((line["ok"], line["g"], line["sent"]), (True, 19, 2))
        self.assertIn("stopped by weight", out)

    def test_failure_is_loud(self):
        _, (line,), out = self.run_shot(99)
        self.assertEqual((line["ok"], line["sent"]), (False, 3))
        self.assertIn("STOP FAILED", out)


if __name__ == "__main__":
    unittest.main()
