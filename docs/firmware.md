# Firmware and OTA server

How the official BOOKOO app (Android `com.bookootech.bookoocoffee`, v3.8.4) finds and
downloads firmware for the Themis Ultra, as observed on 2026-12-19 from the app's
bundled config (`assets/flutter_assets/.env`), its logcat output during an OTA attempt,
and the server's own validation messages. Not an official API: it may change at any time.

Firmware binaries are BOOKOO's property and are **not** stored in this repository.
Use [`tools/fetch_firmware.py`](../tools/fetch_firmware.py) to keep a private backup.

## Why back up

The CDN keeps files, but the version list only shows what BOOKOO still publishes.
V3.x builds (e.g. V3.1.0, which shipped on scales in late 2026) are **not** listed
any more and could not be found under any guessed path. After an update to V4 there is
no official way back. Back up new builds when they appear.

## Hosts

| Purpose | Host |
|---|---|
| Firmware API (Alibaba/DCloud uniCloud function) | `https://fc-mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.next.bspapp.com` |
| Firmware files (CDN) | `https://mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.cdn.bspapp.com` |
| App account API (not needed for firmware) | `https://api.bookoocoffee.net`, `https://app-api.bookoocoffee.cn` |

No login, token or device serial is needed for anything below.

## API

All endpoints take `POST` with a JSON body; on a bad request the server says which
field is wrong.

### `POST /firmware/list`

```json
{"devmodel": "sc-ultra", "usertype": 1}
```

- `devmodel`: `sc-ultra` (Themis Ultra), `sc-mini` (Themis Mini).
- `usertype`: `0`, `1` or `2`. Observed: `0` = stable releases, `1` = beta (superset,
  includes intermediate builds), `2` = internal/test.

Response: `url_list` maps a version code to a download URL.

```json
{"result": "SUCCESS", "url_count": 3, "url_list": {
  "400051215": "https://mp-…cdn.bspapp.com/scale_ultra_device_version/UltraScale_v4.0.5.1215_20261216_095142_dfu.zip"
}}
```

### `POST /firmware/detail`

```json
{"devmodel": "sc-ultra", "usertype": 1, "version": 400051215}
```

Returns `url`, `size`, `artifact_sha256`, `md5`, `components` (target `NRF52`) and
release notes in several languages (`note_en`, `note_cn`, `note_de`, `note_ja`, …).
The app verifies the downloaded zip against `artifact_sha256`.

### `GET /getDeviceVersionData?device=weight_ultra_scale`

Older endpoint (`device=weight` for the Mini): newest version and release notes only.

### Fixed "latest" links (from the app config)

```
/scale_ultra_device_version/latest/bk_scale_ultra_dfu_application.zip
/scale_ultra_device_version/beta/bk_scale_ultra_dfu_application.zip
/scale_device_version/latest/bk_scale_dfu_application.zip        (Mini)
/scale_device_version/beta/bk_scale_dfu_application.zip          (Mini)
```

These are overwritten on every release.

## Version codes

`400051215` → `4` `00` `05` `1215` → V4.0.5, build 1215 (MMDD of the build).
The scale itself reports a short code over BLE (command `0A`): `0x0136` = 310 = V3.1.0.

## Builds listed for `sc-ultra` (2026-12-19)

| Code | Version | Channels (usertype) | File | Size | sha256 |
|---|---|---|---|---|---|
| 400010907 | 4.0.1 (internal) | 0, 1, 2 | `UltraScale_INTERNAL_v4.0.1_20260907_160510_dfu.zip` | 131800 | `e75f9c6de65fc32c87854789e38c4aa2716a51017fa18e28d71c680fba9abe4c` |
| 400031031 | 4.0.3 | 1 | `UltraScale_v4.0.3_20261031_094302_dfu.zip` | 137952 | `b0f75650583f6fc5b27f1b8800582a69cd1826b17bddd90b569a94a4854e7b6f` |
| 400031130 | 4.0.3 | 0, 1, 2 | `UltraScale_v4.0.3.1130_20261201_102757_dfu.zip` | 135692 | `5a55c4e0f6f03d74d111135e4742c479805d4d86fe16a89e66edac5b761d14e6` |
| 400041119 | 4.0.4 | 1 | `UltraScale_v4.0.4.1119_20261119_141902_dfu.zip` | 139804 | `7d6af945cdb4b0721646173a2788f67bbc20a616ee8481bf820bf05920082fd0` |
| 400041130 | 4.0.4 | 1, 2 | `UltraScale_v4.0.4.1130_20261201_102855_dfu.zip` | 137528 | `ce2265cfbcf591c3a5b381a3a7393b71c545632037bbc0afe2d8f66ff22d9c41` |
| 400051215 | 4.0.5 | 0, 1, 2 | `UltraScale_v4.0.5.1215_20261216_095142_dfu.zip` | 138432 | `46afea0a63c513efb40e24713a4cbeaea35daa44d40d0eebfa364a3551028d98` |

Release notes and MD5 are saved by `fetch_firmware.py` as `*.detail.json`.

## Package format

Each zip is a signed Nordic Secure DFU package for nRF52832: `manifest.json`,
`application.dat` (init packet), `application.bin`. The scale advertises the Nordic
buttonless DFU service `0xFE59`. Reading firmware back from the scale over BLE is
not possible.

## Verifying what was flashed

Enable *Bluetooth HCI snoop log* in Android developer options, update from the app,
pull the log with `adb bugreport` (on Samsung it is `FS/data/log/bt/btsnoop_hci.log`
inside the zip) and run:

```sh
python tools/btsnoop_dfu_extract.py btsnoop_hci.log out/ UltraScale_v4.0.5….zip
```

It reports whether the package's `.dat` and `.bin` appear byte-for-byte in the capture.
