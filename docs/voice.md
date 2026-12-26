# Voice guide for V60 (experiment)

A spoken guide in headphones while brewing: it says the next step, confirms it when the scale
shows it, and when something else happened it says its best guess of what that was. Code:
`experiments/predictor/predict.py`. It is an experiment: not part of `coffee`, no dependencies.

## Goal

See how well the owner's next action can be predicted from labeled brews (`docs/labeling.md`)
and the weight stream alone. No machine learning: the flow is short and almost linear.

## How it works

1. **Reference flow, built from labels** (`predict.py flow` → `experiments/predictor/v60-flow.json`).
   It is rebuilt from every labeled V60 recording, so each new labeled brew refines it:
   - transitions: which step followed which and how often, counted separately per water;
   - grams: the weight change of each step in each brew (e.g. cup +192, kettle lid −70).
   Noise is left out (`bump`, `brush`, `prep`, `tare`, `pour`, `scale_off`).
2. **Water decides the kettle.** Bottled water (Mama i Ja) is limited, so it is measured into the
   kettle on the scale: kettle on, lid off, fill, kettle off. Filtered tap water is not weighed:
   no kettle steps. `--water bottled|tap` is given at start; with tap the kettle steps are removed.
   Filter separately or already in the dripper, brush or not: just how that brew went, both allowed.
3. **Steps from the weight.** A stable level is 0.6 s of samples within 0.4 g; a change of 0.6 g or
   more between stable levels is a step.
   - Exact zero after a jump: a tare (silent).
   - The reverse of the previous step within 30 s: put back (silent). Leveling the bed is a lift
     and a put-back by itself; a dripper put back on the cup after it was taken off expects
     "off again" or "off with the cup".
   - Steps done in portions (`dose`, `kettle_fill`, `grounds_in`) are summed and spoken once the
     weight has not moved for 2.5 s (beans: 12 s, or at once when within 0.3 g of the recipe dose).
4. **The recipe is the stable point.** Beans and the grounds in the dripper are expected at the recipe dose (`--dose`, bandwidth 0.4 g: a tenth under or over is normal); the kettle gets the brew water (last target) plus ~10 g for evaporation (bandwidth 6 g). Less water in the kettle than the brew needs is said: "Мало, на заварку нужно 200".
5. **Choice.** For each possible step: prior (how often it follows the current step, plus one
   skipped step at 0.3, plus a small floor for the unexpected) times how close the weight change is
   to that step's examples (kernel with bandwidth 1 g + 3 %). Farther than 4 bandwidths from every
   example: not that step. The best one wins.
6. **Pours** (scale timer running) are spoken by target: grams and time, next target, its signal
   time from `--scale-beeps`; then marks at 2:30, 2:45, 3:00, 3:30, 4:00 until the dripper is off.
   "Overflow" only before the dripper is taken off.

## What it says

- **Next step**, after every spoken step: "Дальше: воронка." Two options only when the second is
  at least 25 % likely: "Дальше: фильтр или засыпать кофе."
- **Confirmation**, when the step that happened was predicted: "Чашка." / "Зерно, 13 грамм."
- **Guess**, when another step happened: "Похоже, чайник сняли." Never "не по плану".
- **Steps the scale cannot see**, right after the step they follow: after the beans come off "Смолоть на 21" (`--grind`), after the kettle comes off "Чайник греть на 93" (`--temp`).
- **Silence**: tares, put-backs, portions, bumps, and any step it cannot place. A weak guess is
  worse than silence.
- Short phrases, no stories, nothing repeated. Russian, built-in `say` with the system voice.

## Run

```
python3 experiments/predictor/predict.py flow    # after labeling a new brew
python3 experiments/predictor/predict.py eval    # replay every labeled V60, leave-one-out
python3 experiments/predictor/predict.py live --dir "recordings/<lot>/v60" --water bottled \
    --targets 40,100,150,200 --dripper-off 185 --dose 13 --grind 21 --temp 93
```

Start `live --dir` before `coffee record`: it waits for the new file and follows it. Signal times
come from the recording's `meta.beeps`. `PREDICT_MUTE=1` prints without speaking.

## First result (2026-12-24, 6 labeled V60, each replayed against a flow built from the other 5)

65 labeled steps: 54 confirmed, 4 guessed right, 0 wrong, 1 extra (a 2.5 g bump taken for a
filter), 7 missed; 19 of 19 tares found. The missed ones are hardly visible on the scale: steps
before the scale connected, a kettle lid taken off in the same second the kettle was put down,
a container taken off in two moves, a dripper taken off, put back and taken off again.

## First live run (2026-12-24 18:37, Bule Hora, bottled water)

15 spoken steps, all right, nothing wrong or extra; the owner: "very good". The kettle lid was not spoken because the kettle came already without it. Steps the scale cannot see (grinding, heating the kettle) were missing: added as `--grind` / `--temp`. With this brew in the flow: 76 labeled steps, 64 confirmed, 5 guessed right, 0 wrong, 1 extra, 7 missed. Still an experiment: rules stay here, no skill for now.

## Stage 1: confirmation (2026-12-25)

The owner split the guide into two stages: first it confirms what was done (the flow is fully known), the
next-step prediction comes later. V60 `--confirm-only`:

- start "Система на связи"; "Весы подключены. Взвесь зерно, 13 грамм" (once);
- beans are confirmed when the container comes off, with the real grams: "Зерно взвешено, 13,1 грамма.
  Смолите зерно, мельница на 21, не менять" (or "мельницу с 20 на 21, на 1 щелчок крупнее": `--grind`
  is the recipe, `--grind-now` where the grinder is; Comandante: more clicks = coarser); with bottled water
  "В чайник 210 грамм воды";
- "Чайник. Можно тарировать" (25-12 the owner poured 125 g before taring and had to start over);
- water is confirmed when the kettle comes off: "В чайнике 215 грамм. Чайник греть на 93" (the owner likes
  the temperature reminder there); no "too little" remarks;
- owner's fixes after the first confirm-only run (25-12): the grinder goes into the scale phrase ("Весы
  подключены. Мельница на 21, не менять. Взвесь зерно, 13 грамм": the grinder is set before the beans);
  the kettle is two words, "Чайник, тара", also when the model is not sure; "Налей 210 грамм воды" after
  the tare on the kettle; with the guide the scale does not beep (beeps and speech clash): `--pours
  33,77,123` makes the guide say "Лей до 100" at those times and "Следующий до 100, время 33 секунды";
- tare is silent; a tare is a finger press (the reading jumps up, then exact 0.0); everything taken off
  also lands on zero but only goes down;
- a "container" followed by more weight without a tare was the first portion of beans (the scale is often
  switched on with the empty container on it).

## Espresso (experiment, 2026-12-25)

`experiments/predictor/espresso.py live --dir "recordings/<lot>/espresso" --dose 12 --grind 113 --stop-at 14 --yield 24 --sugar 5 --juice 125`
(or `--file` to follow a recording already running). Step prediction does not work for espresso prep:
the scale on the machine's stand moves and swings (replay: 78 extra phrases on 65 labeled steps). The
espresso guide follows fixed phases: beans → cup → sugar → ready → shot → juice.

Owner's rules after the first live run (it confused steps, said wrong ones and missed important points):

- **Recipe amounts are the checkpoints.** Beans and sugar are spoken when they reach the recipe within
  0.1 g ("Зерно, 12 грамм. По рецепту."), juice within 5 g of the recipe (120–130). Never intermediate
  values (2, 3 g of sugar). A value off the recipe only after 20 s with no change (the owner changed the
  target on the fly), or when the beans container comes off without the recipe reached.
- **Tare is its own event**: "Тара." with the next step. A tare never reads as "cup taken off".
- The beans container lifted to scoop from the jar and put back is not "beans off": that waits 8 s.
- After the sugar the cup is not reported moving: the scale is carried to the machine with the cup on it.
- Start: "Система готова. Жду запись"; once caught up: "Система готова", what is connected, the machine's
  settings, the next step. Machine: "Машина на связи"; settings "изменил под рецепт" / "уже стояли под
  рецепт" with the values, or "не приняты"; every espresso. Scale connection said once.
- Shot: "Машина пошла" (`k2` brewing), "Таймер пошёл", first drop (0.5 g above the reading at the timer
  start), 10 g with the time, "Насос стоп" (`k2_stop`), the yield "снимай чашку".

A hung `say` (headphones switching) is skipped after 30 s instead of blocking the queue.

### Espresso, stage 1 (2026-12-26)

Same confirm-only rules as V60, for every espresso (not only the bumble):

| when | phrase |
|---|---|
| guide catches up with the recording | "Система на связи." (+ machine and scale lines if already there) |
| machine settings set / not accepted | "Машина настроена под рецепт: 92 градуса, поток 3, предсмачивание 8, пауза 10, экстракция 80." / "Машина не приняла настройки, проверь." (once; the owner wants the values, 26-12) |
| scale connects | "Весы подключены. Мельница на 113, не менять. Взвесь зерно, 12 грамм." |
| container with beans off for 8 s | "Зерно взвешено, 12,1 грамма. Смолите зерно." |
| cup on the scale | "Чашка." |
| sugar step over (tare, cup lifted or scale carried) | "Сахар, 5,0 грамма." ("Добавка" without sugar in the recipe): the final weight, never while still adding |
| tare | silent |
| machine brewing | "Машина пошла." |
| scale timer | "Таймер." |
| pump stopped by weight | "Насос стоп." |
| target yield | "24, снимай чашку." |
| juice: full cup lifted or 10 s standing | "Сок, 125 грамм." (only a pour counts: the cup with the shot put back after stirring is not juice) |
| scale off | "Запись закончилась." |

No first drop, no 10 g, no "next" hints.

Scale autopilot (`coffee record ... --machine-auto-scale`): the recorder tares 2 s after the machine starts
brewing and starts the scale timer at the expected main pump (heat-up 4.6 s + 1.6 s per degree, then soak and
pause, minus 1.5 s so the scale takes the command in time), so the owner presses nothing; not yet tried live:
before the next espresso the owner wants a test run; the guide's "Таймер." follows the scale timer as before.

