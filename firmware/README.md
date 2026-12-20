# BOOKOO scale firmware backup

Fetched 2026-12-19 by anonymous HTTP GET from the vendor CDN (Aliyun OSS behind DCloud uniCloud `bspapp.com`).
The URLs come from `assets/flutter_assets/.env` in the BOOKOO N Android app 3.8.4 (versionCode 3845, APKPure XAPK).
All zips are kept byte-for-byte as served. Each one is a Nordic Secure DFU package (manifest.json + .dat init packet + .bin application), signed (ECDSA P-256), for nRF52832. The `hw_version` in the init packet is 52.

My scale: Themis Ultra (BLE name `BOOKOO_SC_U ...`) on **V3.1.0** (raw 0x0136 = 310). **V3.1.0 is NOT in this backup.** The vendor serves only the current `latest` and `beta` objects, and I found no older copy anywhere.

## Files

| File | Device | Version | Source URL | Server Last-Modified | Size (bytes) | sha256 |
|---|---|---|---|---|---|---|
| `ultra/bk_scale_ultra_dfu_application_v4.0.5_latest.zip` | Themis Ultra | **V4.0.5** (fw_version 405 = 0x195; bin string `v4.0.5.1215-748ce9d`, built 2026-12-15/16) | https://mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.cdn.bspapp.com/scale_ultra_device_version/latest/bk_scale_ultra_dfu_application.zip | Thu, 17 Dec 2026 02:35:00 GMT | 138432 | `46afea0a63c513efb40e24713a4cbeaea35daa44d40d0eebfa364a3551028d98` |
| `ultra/bk_scale_ultra_dfu_application_v4.0.4_beta.zip` | Themis Ultra | V4.0.4 beta (fw_version 404 = 0x194; `v4.0.4.1130-6f45eea`, built 2026-11-29/12-01) | https://mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.cdn.bspapp.com/scale_ultra_device_version/beta/bk_scale_ultra_dfu_application.zip | Tue, 01 Dec 2026 07:27:31 GMT | 137528 | `ce2265cfbcf591c3a5b381a3a7393b71c545632037bbc0afe2d8f66ff22d9c41` |
| `mini/bk_scale_dfu_application_v1.4.3_latest.zip` | Themis Mini (not my scale, kept as a bonus) | V1.4.3 (fw_version 143; `v1.4.3.1117`) | https://mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.cdn.bspapp.com/scale_device_version/latest/bk_scale_dfu_application.zip | Tue, 17 Nov 2026 08:22:04 GMT | 120520 | `2348db2b80cdf85b78ef3ca054463091c4e9de7cd2cb71356dbac5bc5c520048` |
| `mini/bk_scale_dfu_application_v1.5.0_beta.zip` | Themis Mini | V1.5.0 beta (fw_version 150; `v1.5.0.0806-modified`), older than latest | https://mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.cdn.bspapp.com/scale_device_version/beta/bk_scale_dfu_application.zip | Thu, 06 Aug 2026 08:07:12 GMT | 116588 | `0c48f83ff4efa188082046bb63aa92bdda2de192f2b2ffedf614e51628a8cc36` |

Contents of each zip (sha256 of the inner files):

- Ultra v4.0.5: `application.bin` 137800 B `6f1c85b0657555eea6841acfc5112d5b66a0114d6c30ce8cbf7a16979b72a853`; `application.dat` 142 B `37f6cd013494f01457fcc453b7dc95b011115f74b202fdbb7e3fee74dd4dd699`
- Ultra v4.0.4 beta: `application.bin` 136896 B `82e6ff0c04621c72c755fb5e4148d663552da76605cb8aacb1377a0917cf5e7c`; `application.dat` 142 B `b4aa04ccd9c01bcb8b5fbc3e269447ba363fb40a1d5052eda3f3576334f1eade`
- Mini v1.4.3: `application.bin` 119888 B `8b679fc443f7761d6e867714300afecf54a4216ece51c77f2287e9a368688513`; `application.dat` 142 B `20eaadfa5e1b96a1385488df353a0154edcc2e4475f63f67b9252560f60895c1`
- Mini v1.5.0 beta: `nrf52832_xxaa.bin` 115944 B `31402296e8b36e7cc35fdf404b1bf369d42ef8a9a7cb2ad2283207f2c4f6f5ad`; `nrf52832_xxaa.dat` 142 B `1960082c12e9bbc56614a342a7e9c7621629c86990e29cdab9f8667736d36581`

manifest.json in the Ultra zips and in Mini latest:

```json
{
    "manifest": {
        "application": {
            "bin_file": "application.bin",
            "dat_file": "application.dat"
        }
    }
}
```

The Mini v1.5.0 beta zip has the same manifest, but its files are named `nrf52832_xxaa.bin` / `nrf52832_xxaa.dat`.

The version comes from the protobuf `InitCommand.fw_version` field in the .dat file. The scale reports it as a raw number, so 405 means V4.0.5, the same way 0x0136 = 310 means V3.1.0.

## metadata/

- `getDeviceVersionData_weight_ultra_scale.json`: release notes from the version API (`v4.0.5`, in zh/en/de/ja/ko/th/tw).
- `getDeviceVersionData_weight.json`: the same for the Mini (`v1.4.3`).
- `*.http-headers.txt`: HTTP response headers of each zip download (ETag, Last-Modified, Content-MD5).
- `app_3.8.4_env_firmware_urls.txt`: the OTA lines from the app's `.env`.

## Endpoints (from the app's `.env`)

- `VERSION_API=https://fc-mp-d61a1c4c-17a4-4923-a396-240ec3c1c2b7.next.bspapp.com/getDeviceVersionData`
  - Takes `GET ?device=<id>`. Ids: `weight_ultra_scale` (Ultra), `weight` (Mini), `press` (also the default when no id is given). It returns only the newest entry and ignores `version` and `all` parameters.
- `FIRMWARE_URL_WEIGHT_ULTRA` = `.../scale_ultra_device_version/latest/bk_scale_ultra_dfu_application.zip`, plus `_BETA` = `.../beta/...`
- `FIRMWARE_URL_WEIGHT` = `.../scale_device_version/latest/bk_scale_dfu_application.zip`, plus `/beta/`
- `FIRMWARE_URL_PRESS` = `.../sep_device_version/latest/bk_dfu_application.zip` (Espresso Monitor, not downloaded)
- `OTA_CHANNEL=stable`
- There is a separate `/firmware/list` (POST `{devmodel, usertype}`) service for the Mottor grinder. It returned nothing for scale models.

The app compares the version it gets from the version API with the version the scale reports. It then downloads the fixed `latest` zip, so every new release overwrites the old object on the server.

## Fetching future versions

Run `./fetch_latest.sh`. It uses anonymous GETs only and saves into `new/<date>/` without overwriting anything. Run it regularly, or before each OTA, because the server keeps only the newest build.
