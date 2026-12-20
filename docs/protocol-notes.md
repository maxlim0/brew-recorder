# Protocol notes (observed on hardware)

Additions to the [official protocol](https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md),
verified on a Themis Ultra (BLE name `BOOKOO_SC_U xxxxxx`) with firmware V3.1.0
and, after the OTA update, V4.0.5.

- **Write with response.** Commands written to `0xFF12` *without* response are silently
  ignored. Use ATT Write Request (`response=True` in bleak).
- **Replies arrive on `0xFF12`.** The firmware-version packet (type `0C`) and other replies
  are notifications on the command characteristic, not on the weight characteristic
  `0xFF11`. Subscribe to both.
- **Firmware packet** (`03 0C`): bytes 3–4 are the version (`0x0136` = V3.1.0); bytes 5–18
  carry an undocumented ASCII serial such as `SN25…`.
- **Sign bytes** in the weight packet are ASCII: `0x2B` = `+`, `0x2D` = `-`.
- **Weight rate:** about 10 packets per second.
- **Mode switch** (`0C`, V3 format) works; the scale sends no confirmation. Effect checked
  through the timer: in weight mode tare-and-start does not start the timer; in timing,
  ratio and auto it does.
- **Auto-mode event** (type `0D`) was received on V3.1.0 (spec says V3.2.4+), with all
  data fields zero.
- **Undocumented commands** sent by the official app on connect: `03 0A 0F 00 00`,
  `03 0A 23 00 00`, `03 0A 24 00 00`. Purpose unknown.
- The scale also exposes Nordic buttonless DFU service `0xFE59` (used for OTA).

## Firmware V4.0.5

Checked 2026-12-19 on the same scale after updating V3.1.0 → V4.0.5 from the official app.

- **Firmware packet:** `03 0c 01 95 …` → `0x0195` = V4.0.5. Serial unchanged.
- **Mode switch, submode format** (`0C <mode> <submode>`) works: `00 00` weight,
  `01 01` timing manual, `01 02` timing auto, `02 01` ratio manual, `02 02` ratio auto.
  Timer behaviour is as before: tare-and-start does nothing in weight mode and starts the
  timer in timing and ratio (manual).
- **New undocumented mode packet, type `0E`** (on `0xFF12`), sent after every mode switch:

  ```
  03 0E <mode> <enabled> <timing-sub> <ratio-sub> 00 … <xor>
  03 0e 01 07 02 01 …   timing, auto; ratio is manual; mask 07 = weight|timing|ratio enabled
  ```

  `<mode>` uses the same codes as the command, submodes are `01` manual / `02` auto,
  and each mode keeps its own submode.
- **Powder packet `0F` arrives on `0xFF11`** (the weight characteristic), not `0xFF12`.
  Sent after `0D` (set dose) and on switching into ratio mode. Example:
  `03 0f 2b 00 05 dc …` = +15.00 g. Command `0D` takes grams × 10 (`00 96` = 15.0 g).
- **Ready control `18`** works in timing-auto: `18 00` → event `03 0d 02 …` (ready),
  `18 01` → event `03 0d 03 …` (exit ready). Events arrive on `0xFF12`.
- **Keep-awake `25`** is accepted (no reply). The standby field in the weight packet
  shows the configured auto-off (15.0 min), not the countdown, so the reset can't be seen.
- Not tested on purpose: `09` calibrate, `15` shutdown, `0B` auto-stop condition
  (would change settings the user had picked in the app).

## Audible signal (V4.0.5, verified 2026-12-20 by ear)

There is no "beep now" command, but some commands beep as a side effect. Tested one command at a
time, 15 s apart, the owner listening and watching the display:

| Command | Beep | Display / state |
|---|---|---|
| `0x02` beep volume set to the **current** value | yes | nothing changes |
| `0x02` beep volume changed (1 → 3, 3 → 1, 0 → 3) | yes | nothing visible |
| `0x04` timer start, timer at 0 | yes | timer runs |
| `0x04` timer start after a stop (not reset) | no | timer stays stopped: start does not resume |
| `0x05` timer stop | no | timer stops |
| `0x06` timer reset, timer at 0 | no | nothing |
| `0x06` timer reset, timer running | no | **ignored**, timer keeps running |
| `0x06` timer reset, timer stopped | yes | timer back to 0 |

So the clean signal is the beep volume command with the volume the scale already reports
(`Weight.beep`, byte 16): one beep, no state change. It is silent when the volume is 0.

- **Volume levels:** 0–3 (0 = mute, 3 = loudest; firmware config `sound_gear`). The owner keeps 3.
- **Patterns work:** every command gives its own beep. Heard distinctly (2026-12-20, volume 3):
  2 beeps 0.4 s apart, 3 beeps 0.2 s apart, 5 beeps back to back (writes with response take
  ≈60 ms each, so ≈16 beeps/s at most), 3 beeps 1 s apart. Rhythm only: one pitch, so no melodies.
- Changing the preset dose (powder, `0x0D`, or on the scale) also beeps, but changes a setting.
- The volume is a stored setting (config in the external SPI flash). Not known whether the `0x02`
  handler rewrites flash every time or skips an unchanged value. If it rewrites, each beep is one
  erase/write of the same config sector, and NOR flash survives roughly 10k–100k of those per sector.
  Worst case at 100 beeps a day (10k cycles) is about 3 months; at 100k, about 3 years. A worn sector
  would lose or corrupt saved settings. To check before beeping a lot: the handler at 0x2c622
  (docs/firmware-re.md). Until then keep signals short (a few beeps per step).
Only one BLE client can hold the scale, so during a recording the signal must be sent by the
process that records.

## Other settings seen in the BOOKOO app (2026-12-20)

- Modes can be hidden in the app: weight, flow rate, ratio, espresso auto.
- **Flow smoothing** (`0x08`, config `smooth_enable`, `Weight.smoothing` byte 17) is applied by the
  scale to the flow value it sends, so it changes the `flow` field in recordings, not only the app's
  drawing. Off on our scale; keep it off so recorded flow stays raw.
- **Anti-miss-touch** (prevent shutdown when liquid hits the buttons) is most likely firmware
  command `0x10` `touch_guard` (docs/firmware-re.md); not tried. Off.
- **No brew memory:** the scale only streams live packets; no command reads stored weights back.
  Recording needs a live connection for the whole brew.
