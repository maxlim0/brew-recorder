# Related projects

Other open-source work around BOOKOO scales, found on GitHub on 2026-12-19.
Only READMEs were read, not the code. To revisit when working on the analyzer
and live guidance.

## Closest to this project

| Project | What it is | Why it matters here |
|---|---|---|
| [lakshyabatman/bookoo-self-mcp](https://github.com/lakshyabatman/bookoo-self-mcp) ("brewd") | Raspberry Pi service: keeps a BLE connection, records every brew into SQLite, detects phases (bloom / pours / drawdown, preinfusion, steep/press), scores brews against recipes, serves it to Claude over MCP | Same idea with auto-recording. Read its phase detection before writing our analyzer |
| [graphefruit/Beanconqueror](https://github.com/graphefruit/Beanconqueror) | Most mature open brew journal (iOS/Android): beans, brews, grinders, ratings, scale graphs. Supports BOOKOO (`src/classes/devices/bokooScale.ts`) and Timemore | Reference for journal UX and brew charts; data stays on the phone |
| [NikolaiAndreadi/pourover-wizard](https://github.com/NikolaiAndreadi/pourover-wizard) | Guided V60 timer in the browser: pick a recipe, see the pour against the target live with a BOOKOO scale ([demo](https://nikolaiandreadi.github.io/pourover-wizard/)), GPLv3 | Reference for live pour guidance |
| [replaceman/Ttara-Pour](https://github.com/replaceman/Ttara-Pour) | Platform to share and fork pour-over recipes with scale curves | Concept, early stage |
| [chuthree/brew-guide](https://github.com/chuthree/brew-guide) | Bean inventory, tasting notes, assisted brewing (Chinese, GPLv3) | Mentions BOOKOO; not checked |

## Libraries and integrations

- [BooKooCode/OpenSource](https://github.com/BooKooCode/OpenSource): the vendor's protocol docs.
- [makerwolf/bookoo](https://github.com/makerwolf/bookoo), [makerwolf/aiobookoo](https://github.com/makerwolf/aiobookoo): Home Assistant integration and async Python library; [Esojma-Silverbullet/aiobookoo-Ultra](https://github.com/Esojma-Silverbullet/aiobookoo-Ultra) adapts it to Themis Ultra.
- [yaringal/barista-assist](https://github.com/yaringal/barista-assist): Home Assistant espresso workflow with Themis Ultra.
- [ScottLangridge/BooKooThermisUltra](https://github.com/ScottLangridge/BooKooThermisUltra): Python interface.
- [michidk/brewscale-rs](https://github.com/michidk/brewscale-rs): Rust BLE scale library (desktop + ESP32), browser twin brewscale-web (TypeScript).
- [Sofronio/bookoo-scale-tools](https://github.com/Sofronio/bookoo-scale-tools), [Mi-Lan/bookoo-link-test](https://github.com/Mi-Lan/bookoo-link-test): Web Bluetooth test pages.
- [aadrangi/ble-bookoo-micropython](https://github.com/aadrangi/ble-bookoo-micropython): MicroPython, scale and espresso monitor.
- ESP32 / Arduino: [tatemazer/AcaiaArduinoBLE](https://github.com/tatemazer/AcaiaArduinoBLE), [kstam/esp-arduino-ble-scales](https://github.com/kstam/esp-arduino-ble-scales), [isPointless/ESP32Arduino-BLEScale](https://github.com/isPointless/ESP32Arduino-BLEScale).

## Not relevant for a manual setup

Espresso machine controllers and bridges that use the scale for brew-by-weight:
Decent (decaid, Decenza, crema), La Marzocco (kaspizzo/lamarzocco, Apollo2, micra-pro,
linea-mini-controller), Wendougee firmware patches, Mahlkönig E64 WS grind-by-sync.
