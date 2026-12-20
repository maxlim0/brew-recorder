# Labeling brew recordings

Every recording in `recordings/` gets labels right after the brew. Claude does this as part of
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
| `item` | named object from the owner's set (`cup-main-white-200`, `v60-01-clear`, `paper-filter-01`) |
| `note` | free text in English: what happened, uncertainties, settings that explain the event |

Values come from the data: settled readings, not peaks of spikes. When an event is inferred
(from the owner's words or from the shape of the curve), say so in `note`.

## Vocabulary

Prep (all methods):
- `container_on`, `container_off`: bean containers (the small cups hold ≤12 g, so 14 g takes two)
- `tare`: button press (short spike, then 0)
- `dose`: beans weighed, `g` = final dose; span covers adding in portions
- `scale_moved`: scale lifted or moved (large swings, zero drifts)
- `prep`: one span for long fiddling that is not worth event-by-event labels; list what happened in `note`
- `bump`: weight change that is not the brew (touch, spoon, something put down)
- `timer_start`: scale timer started (by hand)
- `scale_off`: scale switched off or connection lost at the end

Pour-over (V60 and similar):
- `cup_on`, `dripper_on`, `filter_on`, `grounds_in`, `brush` (grinder leftovers), `level_bed`
- `pour` with `n`, `g_to`, `note: "bloom"` for the first one
- `cup_off`: cup (and dripper) lifted = end of the brew

Espresso:
- `cup_on`: espresso cup put on the scale
- `first_drop`: first reading ≥0.1 g after the last tare; `note` with grind, pre-infusion, extraction, temperature
- `preinfusion_drip`: dripping before the main pump (during the pre-infusion pause)
- `pump_main`: main pump span, from the flow jump to the flow drop; `note` with mean flow and evenness
  (CV of 1-s slopes, trend first half vs second half) and what the owner saw (spraying = channeling)
- `target`: recipe yield reached (`g`, `s_from_drop`)
- `pump_stop`: `note` says how: by hand, by extraction time, or the tank ran out of water
- `drip_tail`: drips after the pump stopped, `g_to` = reading before the cup is lifted
- `cup_off`: cup lifted; `note` with the yield in the cup and the ratio
- `drip_cup_on`: light plastic cup for drips under the machine

New events are allowed when nothing fits; add them to this list in the same commit.

## Minimum

Every labeled recording has `dose` (if weighed on the scale), the start of the brew
(`timer_start` or `first_drop`), the flow (`pour` or `pump_main`), `pump_stop` for espresso,
and `cup_off`. Everything between dose and brew may be a single `prep` span.
