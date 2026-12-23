# Labeling brew recordings

Every recording in `recordings/` gets labels right after the brew. This is part of
every brew, without being asked. The aim is a consistent training set: later a small model
should produce these labels from the raw weight stream by itself.

## Where

- Append to the end of the same JSONL file, one `{"type": "label", ...}` object per line,
  sorted by `t0`. Raw lines are never changed or removed. No separate label files.
- Commit the labels in the same commit as the recording, or right after it
  (`recording: labels for <lot> <method> <date> (appended, raw lines unchanged)`).
- Before labeling, check that the file has no `label` lines yet; relabeling means
  replacing only the `label` lines.

## Fields

| Field | Meaning |
|---|---|
| `event` | one name from the vocabulary below (snake_case, English) |
| `t0`, `t1` | recording seconds (`t` of the raw lines), 1–2 decimals. Point events: `t0 = t1`. Spans: from the first sample that changes to the sample where the reading settles |
| `g` | weight change of the event (`+` put on, `-` taken off), or the reading for point events (`dose`, `first_drop`, `target`, `pump_stop`) |
| `g_to` | scale reading at `t1` for flow spans (`pour`, `preinfusion_drip`, `pump_main`, `drip_tail`) |
| `n` | pour number (1 = bloom) |
| `timer` | scale timer seconds at `t0` (or `[t0, t1]`), only when the scale timer runs |
| `s_from_drop` | espresso: seconds from `first_drop` (number or `[start, end]`) |
| `item` | named object from the owner's set: cups `cup-main-white-200`, `cup-thick-190`, `cup-espresso-acf`, `cup-espresso-illy`; drippers `v60-01-clear`, `v60-01-tritan`, `v60-02`; filter `paper-filter-01`. New object = new id, add it here. Only when known |
| `note` | free text in English: what happened, uncertainties, settings that explain the event |

Values come from the data: settled readings, not peaks of spikes. When an event is inferred
(from the owner's words or from the shape of the curve), say so in `note`.

## Vocabulary

Prep (all methods):
- `container_on`, `container_off`: bean containers (the small cups hold ≤12 g, so 14 g takes two). After a tare with the containers on, taking them off with the beans reads −(container weight). The owner either spoons beans into the containers on the scale or lifts a container and scoops from a jar; which one depends on the jar, so it is not a reliable feature
- `tare`: button press. The scale sends no tare event: it shows in the weight stream as a short spike (finger on the button) and then exactly 0.0 g
- `dose`: beans weighed, `g` = final dose; span covers adding in portions
- `scale_moved`: scale lifted or moved (large swings, zero drifts). After an espresso shot the owner always pulls the scale out from under the machine. On the machine's stand it may stand unevenly: the reading jumps by several grams until it is straightened (use `prep` with that note)
- `prep`: one span for long fiddling that is not worth event-by-event labels; list what happened in `note`
- `bump`: weight change that is not the brew (touch, spoon, something put down)
- `kettle_on`, `kettle_lid_off`, `kettle_fill`, `kettle_off`: kettle put on the scale, lid removed, water weighed into it, kettle taken off. The empty kettle reads ≈711-713 g without the lid (usual) and ≈780 g with it (lid ≈70 g)
- `add_in`: an ingredient weighed into the cup (sugar, juice, milk); `note` says what
- `timer_start`: scale timer started (by hand)
- Finger presses: tare = spike, then exactly 0.0; a short press on the timer button or a long press (off) = a push for as long as the finger is there, then the old reading. The force is random (seen 40-120 g, may be 50 or 300): never tell a press by its weight, only by the shape (up, back to the old reading or to 0.0) and by its place in the sequence
- `scale_off`: scale switched off or connection lost at the end

Pour-over (V60 and similar):
- The filter may come together with the dripper (one step, ≈1-2 g more) or be put into it afterwards; grounds always come after both. Together: one `dripper_on`, say "with the filter" in `note`, no `filter_on`
- `cup_on`, `dripper_on`, `filter_on`, `grounds_in`, `brush` (grinder leftovers), `level_bed`
- `pour` with `n`, `g_to`, `note: "bloom"` for the first one
- `dripper_off`: dripper with filter and wet grounds lifted alone, before the cup = drawdown finished; `g` minus dripper, filter and dose = water retained in the bed
- `cup_off`: cup (and dripper) lifted = end of the brew. When the dripper came off first, the cup drop minus the cup weight = coffee in the cup

Espresso:
- `cup_on`: espresso cup put on the scale
- `first_drop`: first reading ≥0.1 g after the last tare; `note` with grind, pre-infusion, extraction, temperature
- `preinfusion_drip`: dripping during the pre-infusion pause, only when confirmed (the owner saw it, or a flat part separates it from the main flow)
- `flow_ramp`: slow flow between `first_drop` and the jump to full flow, when it is not known whether it is the pause or the pump building pressure. The owner says nothing should drip during pre-infusion; check this before calling it `preinfusion_drip`
- `pump_main`: full flow span, from the flow jump to the flow drop; `note` with what the owner saw (spraying = channeling). Normally there is one span. A second span happens only when the owner restarts the machine by hand (a mistake, not the method): then `n` = 1, 2 and the brew line keeps span 1 in `pump_main`, span 2 in `pump_main_2`
- `target`: recipe yield reached (`g`, `s_from_drop`)
- `pump_stop`: `note` says how: by hand, by extraction time, or the tank ran out of water
- `drip_tail`: drips after the pump stopped, `g_to` = reading before the cup is lifted
- `cup_off`: cup lifted; `note` with the yield in the cup and the ratio
- `catch_cup_on`: after the espresso cup is lifted, a light plastic technical container (a lid) put under the machine to catch the last drips. The owner uses it after every shot (it is the machine's lid, doubling as a travel cup); label it only when it lands on the scale. Espresso only; nothing to do with pour-over drippers (renamed from `drip_cup_on`, which read like a V60 event)

New events are allowed when nothing fits; add them to this list in the same commit.

## Order of events is a feature

Weight alone does not decide many events (a press, a touch, a filter). The order does: after a given step
only a few next steps are likely. For the future model: feed it the previous events, not a separate window
of the curve; for rules: a state machine over the brew (dose, setup, tare, timer, flow, drips, cup off, additions).
Usual order, steps may be missing:
- espresso: dose → container off → cup on → tare → machine button → tare → timer → first drop → pump stop → drips → cup off → scale pulled out → cup on → tare → addition → cup off → scale off
- pour-over: dose → container off → (kettle on → tare → fill → kettle off) → cup on → dripper on (with or before the filter) → tare → grounds → bed leveled → tare → timer → pours → dripper off → cup off → scale off

## Brew summary: settings, owner observations, flow metrics

The last line of every labeled file is one `{"type": "brew", ...}` object (replaced, not added, on relabeling). The first V60 recording (Ora 2026-12-19) has an older `label_info` line instead:

```json
{"type": "brew", "method": "espresso", "lot": "LaCava Black Art", "dose_g": 14.0, "grind": "J-Ultra 112",
 "pump_flow": 3, "preinfusion_s": [8, 8], "extraction_s": 60, "temp_c": 92, "water": "tap, new filter",
 "tank_ml": 75, "target_g": 28, "yield_g": 44.4,
 "pump_main": {"mean_gps": 1.34, "cv_pct": 11, "first_half_gps": 1.25, "second_half_gps": 1.41, "slopes_1s": [...]},
 "owner": {"stream": "spraying", "channeling": true, "taste": "bitter; fine in a latte"}}
```

- Settings come from the owner's words and the method note in the vault.
- `owner`: only what the owner said about this brew: `stream` (`even`, `spraying`, `one-sided`, ...),
  `channeling`, `puck`, `taste`. `null` when the owner said nothing; never filled from the curve.
- `pump_main` metrics (espresso), computed the same way every time: 1-s weight differences from
  `pump_main.t0 + 1` to `pump_main.t1 - 1`; `cv_pct` = population SD / mean; halves of that list.
  Pour-over: leave out until a metric is agreed.
- Machine (espresso): recordings made with `--machine` carry `k2_settings` and `k2` state lines on the
  recording clock. Then the brew line's `pump_flow`, `preinfusion_s`, `extraction_s`, `temp_c` come
  from the last `k2_settings` before `brewing` (not from memory), `pump_stop` is put at the end of
  `brewing` (`note`: "machine log"), and the cup lag (first_drop minus inferred pump start, pump_stop
  to the end of the flow) goes into the brew line as `cup_lag_s`. `machine_log` in the brew line is
  only for older recordings, where `coffee machine status -s N` ran next to the recording (wall clock aligned to
  `meta.started`, ±1 s): `unplugged`, `heating_from`, `brewing` [start, end], temperatures,
  `pump_inferred` phases and `cup_lag_s`. Phases are inferred from the end of `brewing` and the
  machine settings either way; the machine does not report them.

## Analysis to keep doing

Every time a recording is labeled, look again at all brews that have `owner.stream` or
`owner.channeling` and compare them with the `pump_main` metrics (CV, acceleration second half vs
first, flow_ramp length). No conclusions until there are enough brews on both sides (owner saw
spraying vs saw an even stream); say how many there are. Report a pattern only when it holds across them.
Acceleration in the second half has two candidate causes: a channel breaking through, or the puck
wetting through and flowing faster (the stream also turns lighter). Do not read it as channeling by itself.

## Minimum

Every labeled recording has `dose` (if weighed on the scale), the start of the brew
(`timer_start` or `first_drop`), the flow (`pour` or `pump_main`), `pump_stop` for espresso,
and `cup_off`. Everything between dose and brew may be a single `prep` span.
