"""V60 next-step voice guide (experiment): predicts the owner's next action from labeled brews,
confirms it when the scale shows it, otherwise says its best guess of what happened.

Rules: docs/voice.md. No dependencies beyond the standard library.

  python3 experiments/predictor/predict.py flow                  # build v60-flow.json from labels
  python3 experiments/predictor/predict.py eval                  # replay every labeled V60, leave-one-out
  python3 experiments/predictor/predict.py replay <jsonl> [--water bottled|tap]
  python3 experiments/predictor/predict.py live (<jsonl> | --dir <folder>) --water bottled|tap
        [--targets 40,100,150,200] [--dripper-off 185]

live speaks with macOS `say` (system voice); lines already in the file only set the state.
--dir waits for the next new .jsonl in that folder (start it before `coffee record`).
"""
import argparse, json, math, os, queue, subprocess, sys, threading, time
from collections import Counter, defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLOW = Path(__file__).with_name("v60-flow.json")

NOISE = {"bump", "brush", "prep", "scale_off", "tare", "pour"}  # not steps of the flow
KETTLE = {"kettle_on", "kettle_lid_off", "kettle_fill", "kettle_off"}
RAMP = {"dose", "kettle_fill", "grounds_in"}  # done in portions: later portions merge
STABLE_S, SPREAD, STEP = 0.6, 0.4, 0.6  # stable level: window, max spread, min step (g)
HOLD = {"dose": 12.0}  # a portioned step is spoken once the weight has not moved this long (s)
HOLD_DEFAULT = 2.5
DOSE_NEAR = 0.3  # or at once when the beans are this close to the recipe dose (g)
EPS = 0.02  # prior of an unexpected event
KETTLE_EXTRA = 10  # the kettle gets ~10 g more than the brew water, for evaporation
Z_MAX = 4.0  # farther from every example than this (in bandwidths): not this event

SAY = {  # what happened (confirmation / guess)
    "container_on": "Контейнер для зерна",
    "dose": "Зерно, {g}",
    "container_off": "Зерно взвешено, {dose}",
    "kettle_on": "Чайник",
    "kettle_lid_off": "Крышку сняли",
    "kettle_fill": "",
    "kettle_off": "В чайнике {water}",
    "cup_on": "Чашка",
    "dripper_on": "Воронка",
    "filter_on": "Фильтр",
    "grounds_in": "Кофе в воронке, {g}",
    "level_bed": "Выравниваем",
    "dripper_off": "Воронку сняли, {time}",
    "cup_off": "Чашку сняли",
}
OFF_SCALE = {  # steps the scale cannot see, said right after the step they follow
    "container_off": "Смолите зерно.",
    "kettle_off": "Чайник греть{temp}.",
}
NEXT = {  # what to do next
    "container_on": "контейнер для зерна",
    "dose": "взвесить зерно",
    "container_off": "убрать зерно",
    "kettle_on": "чайник, налить {w} грамм воды",
    "kettle_lid_off": "снять крышку",
    "kettle_fill": "налить {w} грамм воды",
    "kettle_off": "снять чайник",
    "cup_on": "чашка",
    "dripper_on": "воронка",
    "filter_on": "фильтр",
    "grounds_in": "засыпать кофе",
    "level_bed": "выровнять",
    "timer_start": "таймер, блум до {t0}",
    "dripper_off": "снять воронку",
    "cup_off": "снять чашку",
}


# ---------- data ----------

def read(path):
    out = []
    for line in open(path):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def water_of(lines):
    brew = next((d for d in lines if d.get("type") == "brew"), {})
    w = str(brew.get("water", "")).lower()
    return "tap" if not w or w.startswith("tap") else "bottled"


def v60_files(method="v60"):
    return sorted(p for p in (ROOT / "recordings").rglob("*.jsonl")
                  if p.parent.name == method and any(d.get("type") == "label" for d in read(p)))


def steps_of(lines, noise=NOISE):
    """Labeled flow: [(event, signed grams or None)], noise dropped, a repeated event merged."""
    out = []
    for d in lines:
        if d.get("type") != "label" or d["event"] in noise:
            continue
        if out and out[-1][0] == d["event"] and d.get("g") is not None and out[-1][1] is not None:
            out[-1] = (d["event"], out[-1][1] + d["g"])
        else:
            out.append((d["event"], d.get("g")))
    return out


def build_flow(files, noise=NOISE):
    trans = {"bottled": defaultdict(Counter), "tap": defaultdict(Counter)}
    grams = defaultdict(list)
    for f in files:
        lines = read(f)
        seq = steps_of(lines, noise)
        w = water_of(lines)
        prev = "start"
        for ev, g in seq:
            trans[w][prev][ev] += 1
            prev = ev
            if g is not None and ev not in ("level_bed",):
                grams[ev].append(round(g, 1))
            if ev == "level_bed":  # lifted off and put back: weight of dripper+filter+grounds
                grams[ev].append(-abs(g) if g else None)
    grams = {k: [x for x in v if x is not None] for k, v in grams.items()}
    if not grams.get("level_bed"):
        grams["level_bed"] = [-89.7]
    return {"files": [str(f.relative_to(ROOT)) for f in files],
            "trans": {w: {a: dict(c) for a, c in t.items()} for w, t in trans.items()},
            "grams": grams}


# ---------- model ----------

class Model:
    RAMP = RAMP

    def __init__(self, flow, water, dose=None, brew_water=None, ramp=None):
        self.f, self.water = flow, water
        if ramp:
            self.RAMP = ramp
        # the recipe is the stable point: beans (and grounds) = dose, kettle = brew water + ~10 g
        self.recipe = {}
        if dose:
            self.recipe["dose"] = self.recipe["grounds_in"] = ([dose], 0.4)
        if brew_water:
            self.recipe["kettle_fill"] = ([brew_water + KETTLE_EXTRA], 6.0)
        self.events = sorted({e for t in flow["trans"].values() for c in t.values() for e in c} - {"timer_start"})

    def succ(self, cur):
        """P(next | cur): same-water counts, other water at 1/4, one skipped step at 0.3, small floor."""
        p = Counter()
        other = "tap" if self.water == "bottled" else "bottled"
        for w, k in ((self.water, 1.0), (other, 0.25)):
            t = self.f["trans"][w]
            for e, n in t.get(cur, {}).items():
                p[e] += k * n
                for e2, n2 in t.get(e, {}).items():  # the detector may miss a step
                    p[e2] += 0.3 * k * n * n2 / max(1, sum(t.get(e, {}).values()))
        for e in self.events + ["timer_start"]:
            p[e] += 0
        if self.water == "tap":
            for e in KETTLE:
                p.pop(e, None)
        p.pop(cur, None) if cur not in self.RAMP else None
        tot = sum(p.values())
        out = {e: (v / tot if tot else 0) for e, v in p.items()}
        for e in out:
            out[e] = (1 - EPS) * out[e] + EPS / len(out)
        return out

    def lik(self, ev, d):
        xs = self.f["grams"].get(ev)
        h_fixed = None
        if ev in self.recipe:
            xs, h_fixed = self.recipe[ev]
        if not xs:
            return 0.0, 99
        best, z_min = 0.0, 99
        top = max(xs, key=abs)
        if ev in self.RAMP and d * top > 0 and abs(d) <= abs(top) * 1.1:  # a first portion of it
            best, z_min = 0.5 / abs(top) * len(xs), 0.0
        for x in xs:
            h = h_fixed or 1.0 + 0.03 * abs(x)
            z = (d - x) / h
            z_min = min(z_min, abs(z))
            best += math.exp(-0.5 * z * z) / h
        return best / len(xs), z_min

    def classify(self, cur, d):
        prior = self.succ(cur)
        scored = []
        for ev in self.events:
            if ev not in prior:
                continue
            l, z = self.lik(ev, d)
            if z <= Z_MAX:
                scored.append((prior[ev] * l, ev, z))
        scored.sort(reverse=True)
        return scored

    def predict(self, cur):
        p = self.succ(cur)
        top = sorted(((v, e) for e, v in p.items()), reverse=True)
        return [top[0][1]] + [e for v, e in top[1:2] if v >= 0.25]


# ---------- speech helpers ----------

def plural(n, one, few, many):
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def g_(x):
    n = int(round(abs(x)))
    return f"{n} {plural(n, 'грамм', 'грамма', 'грамм')}"


def fmt_g(x):
    """12.1 -> '12,1 грамма' (one decimal, as read on the scale)."""
    return f"{str(round(x, 1)).replace('.', ',')} грамма"


def t_(sec):
    sec = int(round(sec))
    m, s = divmod(sec, 60)
    if m == 0:
        return f"{s} {plural(s, 'секунда', 'секунды', 'секунд')}"
    return f"{m} {plural(m, 'минута', 'минуты', 'минут')}" + (f" {s}" if s else " ровно")


# ---------- guide ----------

class Guide:
    RAMP, SAY, NEXT, OFF_SCALE = RAMP, SAY, NEXT, OFF_SCALE

    def __init__(self, model, targets, beeps, dripper_off=None, dose=13.0, grind=None, temp=None, out=print):
        self.m, self.targets, self.beeps, self.doff, self.dose = model, targets, beeps, dripper_off, dose
        self.grind, self.temp = grind, temp
        self.out = out
        self.cur = "start"
        self.expect = model.predict("start")
        self.win = deque()
        self.recent = deque(maxlen=40)  # ~4 s of raw samples: the shape of a transition
        self.level = None
        self.last = None  # (event, delta, t, state before) of the last classified step
        self.pending = None  # portioned step not spoken yet: [event, delta, t, kind, state before]
        self.timer = False
        self.last_ms = 0
        self.hit, self.marks = set(), set()
        self.peak = 0.0
        self.doff_seen = False
        self.tsec = 0.0
        self.log = []  # (t, kind, event, delta, text) for eval
        self.fine, self.base, self.dose_g, self.kettle_g = None, {}, None, None

    # --- speech
    def say(self, t, kind, ev, d, text):
        self.log.append((t, kind, ev, d, text))
        if text:
            self.out(text)

    def next_text(self):
        if self.cur in ("cup_off",):
            return ""
        if getattr(self, "confirm_only", False):  # stage 1: confirm what was done, predict nothing
            return ""
        parts = [self.next_phrase(e) for e in self.expect if e in self.NEXT]
        return " Дальше: " + " или ".join(parts) + "." if parts else ""

    def scale_text(self):
        g = self.grind_text()
        return "Весы подключены." + (f" {g[2:].capitalize()}." if g else "") + f" Взвесь зерно, {g_(self.dose)}."

    def grind_text(self):
        """Comandante: more clicks = coarser. Said with "grind the beans": keep it or how far to turn it."""
        if not self.grind:
            return ""
        now = getattr(self, "grind_now", None)
        if now is None or str(now) == str(self.grind):
            return f", мельница на {self.grind}, не менять"
        n = int(self.grind) - int(now)
        clicks = plural(abs(n), "щелчок", "щелчка", "щелчков")
        return f", мельницу с {now} на {self.grind}, на {abs(n)} {clicks} {'крупнее' if n > 0 else 'мельче'}"

    def next_phrase(self, e):
        return self.NEXT[e].format(t0=int(self.targets[0]), w=int(self.targets[-1] + KETTLE_EXTRA))

    def advance(self, ev):
        self.cur = ev
        self.expect = self.m.predict(ev)

    # --- input
    def feed(self, d):
        kind = d.get("type")
        if kind == "conn" and d.get("state") == "connected":
            if getattr(self, "scale_said", False):
                return
            self.scale_said = True
            self.say(d["t"], "conn", None, 0, self.scale_text())
            return
        if kind != "w":
            return
        t, g, ms = d["t"], d["g"], d["ms"]
        self.recent.append((t, g))
        if ms > 0 and not self.timer:
            self.flush(t)
            self.timer = True
            matched = "timer_start" in self.expect
            self.advance("timer_start")
            self.say(t, "event", "timer_start", 0,
                     f"Таймер. Блум до {int(self.targets[0])}.")
        if ms == 0 and self.timer and self.last_ms > 5000:
            self.timer = False
        if ms > 0:
            self.last_ms = ms
            self.tsec = ms / 1000
            self.brew(t, g)
        self.win.append((t, g))
        while self.win and t - self.win[0][0] > STABLE_S:
            self.win.popleft()
        vals = [x for _, x in self.win]
        if len(vals) < 5 or max(vals) - min(vals) > SPREAD:
            return
        if self.pending and (t - self.pending[2] >= HOLD.get(self.pending[0], HOLD_DEFAULT) or
                             self.pending[0] == "dose" and abs(self.pending[1] - self.dose) <= DOSE_NEAR):
            self.flush(t)
        lvl = sorted(vals)[len(vals) // 2]
        if self.level is not None and abs(lvl - self.level) < STEP and max(vals) - min(vals) <= 0.2:
            self.fine = lvl  # follows additions below the step threshold (a few beans, a last splash)
        if self.level is None:
            self.level = lvl
            return
        if abs(lvl - self.level) >= STEP:
            old, self.level = self.level, lvl
            self.step(t, old, lvl)

    def brew(self, t, g):
        if self.doff_seen:
            return
        tg = self.targets
        for i, x in enumerate(tg):
            if x not in self.hit and g >= x - 1:
                self.hit.add(x)
                if i + 1 < len(tg):
                    word = "время" if getattr(self, "voice_pours", False) else "сигнал"
                    nxt = f" Следующий до {int(tg[i + 1])}" + (f", {word} {t_(self.beeps[i])}." if i < len(self.beeps) else ".")
                    self.say(t, "pour", None, g, f"{int(x)}, {t_(self.tsec)}.{nxt}")
                else:
                    when = f", ориентир {t_(self.doff)}" if self.doff else ""
                    self.say(t, "pour", None, g, f"{int(x)}, {t_(self.tsec)}. Всё налито. Дальше: снять воронку{when}.")
                    self.advance("pours_done")
                    self.expect = ["dripper_off"]
        for i, at in enumerate(self.beeps if getattr(self, "voice_pours", False) else []):
            if i + 1 < len(tg) and ("pour", i) not in self.hit and self.tsec >= at and tg[i + 1] not in self.hit:
                self.hit.add(("pour", i))
                self.say(t, "pour", None, g, f"Лей до {int(tg[i + 1])}.")
        if g > tg[-1] + 6 and "over" not in self.hit:
            self.hit.add("over")
            self.say(t, "pour", None, g, f"Перелив, уже {int(g)}.")
        if tg[-1] in self.hit:
            for mk in (150, 165, 180, 210, 240):
                if mk not in self.marks and self.tsec >= mk:
                    self.marks.add(mk)
                    self.say(t, "mark", None, 0, t_(mk) + ".")

    def step(self, t, old, new):
        d = new - old
        # one more portion of what is being portioned now (or was just spoken)
        p = self.pending or (self.last if self.last and self.last[0] in self.RAMP else None)
        if p and t - p[2] < 25 and d * p[1] > 0:
            if self.pending:
                self.pending[1] += d
                self.pending[2] = t
            else:
                self.last = (p[0], p[1] + d, t, p[3])
            self.say(t, "merge", p[0], p[1] + (0 if self.pending else d), "")
            return
        if self.last and self.last[0] == "container_on" and d > 0 and t - self.last[2] < 20:
            ev0, d0, t0, before = self.last  # no tare after the "container": it was the first portion of beans
            self.cur, self.expect = before
            self.base["dose"] = old - d0
            self.advance("dose")
            self.pending = ["dose", d0 + d, t, "confirm" if "dose" in before[1] else "guess", before]
            self.last = None
            self.say(t, "merge", "dose", d0 + d, "")
            return
        self.flush(t)
        # tare: exact zero after a finger press on the button (the reading jumps up by 20 g or more first);
        # taking everything off lands on zero too, but the reading only goes down (a few grams of hand press)
        if abs(new) <= 0.15 and abs(old) >= 1.0:
            trans = [g for tt, g in self.recent if t - STABLE_S - 2.0 <= tt <= t - STABLE_S + 0.05]
            first0 = next((i for i, g in enumerate(trans) if abs(g) <= 0.15), None)
            jump = first0 is not None and first0 > 0 and trans[first0 - 1] >= max(old, new) + 10  # spike, then 0.0
            pressed = bool(trans) and (max(trans) >= max(old, new) + 20 or jump)
            sc = self.m.classify(self.cur, d)
            if pressed or d > 0 or not sc:
                # tare is silent, except on the kettle: that is when the water goes in
                text = f"Налей {int(self.targets[-1] + KETTLE_EXTRA)} грамм воды." \
                    if self.cur in ("kettle_on", "kettle_lid_off") else ""
                self.say(t, "tare", "tare", d, text)
                self.last = None
                return
        # pours while the timer runs are spoken by brew()
        if self.timer and d > 0 and not self.doff_seen:
            return
        # put back what was just taken off (or the reverse): silent, the step is undone
        if self.last and t - self.last[2] < 30 and abs(d + self.last[1]) <= 1.5 + 0.02 * abs(d):
            ev, _, _, before = self.last
            self.say(t, "undo", "undo", d, "")
            if ev == "dripper_off":  # dripper back on the cup: off again, or off with the cup
                self.cur, self.expect = "pours_done", ["dripper_off", "cup_off"]
            elif ev != "level_bed":  # leveling is a lift and a put-back by itself
                self.cur, self.expect = before
            self.last = None
            return
        sc = self.m.classify(self.cur, d)
        if not sc:
            self.say(t, "unknown", None, d, "")
            return
        ev = sc[0][1]
        if ev in ("dose", "kettle_fill"):
            self.base[ev] = old  # the amount is read against this level when it is taken off
        if ev in ("container_off", "kettle_off"):  # final amount: the fine level before the take-off
            src = "dose" if ev == "container_off" else "kettle_fill"
            if src in self.base and self.fine is not None:
                setattr(self, "dose_g" if src == "dose" else "kettle_g", self.fine - self.base[src])
        kind = "confirm" if ev in self.expect else "guess"
        before = (self.cur, self.expect)
        self.advance(ev)
        if ev in self.RAMP:
            self.pending = [ev, d, t, kind, before]
            return
        self.speak_event(t, ev, d, kind, before)

    def flush(self, t):
        if self.pending:
            ev, d, _, kind, before = self.pending
            self.pending = None
            self.speak_event(t, ev, d, kind, before)

    def event_text(self, ev, d):
        return self.SAY.get(ev, ev).format(g=g_(d), time=t_(self.tsec),
                                           dose=fmt_g(getattr(self, "dose_g", None) or self.dose),
                                           water=g_(getattr(self, "kettle_g", None) or 0))

    def speak_event(self, t, ev, d, kind, before):
        if ev == "container_on" or ev in ("dose", "kettle_fill"):  # container: may turn out to be beans; beans and
            # water are confirmed when taken off (with the container, with the kettle)
            self.last = (ev, d, t, before)
            self.say(t, kind, ev, d, "")
            return
        text = self.event_text(ev, d)
        if ev == "kettle_on":
            text, kind = "Чайник, тара", "confirm"  # unmistakable by weight; the owner tares it next
        if ev == "dripper_on" and d > 76.2:
            text += " с фильтром"
        if kind == "guess":
            text = "Похоже, " + text[0].lower() + text[1:]
        if ev == "dripper_off":
            self.doff_seen = True
        self.last = (ev, d, t, before)
        tail = " Можно выключать весы." if ev == "cup_off" else self.next_text()
        if ev == "kettle_off" and (self.kettle_g or 0) < self.targets[-1]:
            tail = ""  # not the brew water (poured back, refilled): no heating yet
        elif ev in self.OFF_SCALE:
            tail = " " + self.OFF_SCALE[ev].format(grind=self.grind_text(),
                                            temp=f" на {self.temp}" if self.temp else "") + tail
        self.say(t, kind, ev, d, text + "." + tail)


# ---------- runs ----------

def targets_of(a):
    return [float(x) for x in a.targets.split(",")]


def replay(path, flow, water, targets, beeps=None, out=print):
    lines = read(path)
    meta = next((d for d in lines if d.get("type") == "meta"), {})
    brew = next((d for d in lines if d.get("type") == "brew"), {})
    dose = brew.get("dose_g") or 13.0
    g = Guide(Model(flow, water, dose, targets[-1]), targets, beeps if beeps is not None else meta.get("beeps", []),
              dose=dose, out=out)
    for d in lines:
        g.feed(d)
    return g, lines


def evaluate():
    files = v60_files()
    total = Counter()
    for f in files:
        flow = build_flow([x for x in files if x != f])
        lines = read(f)
        g, _ = replay(f, flow, water_of(lines), [40, 100, 150, 200], out=lambda s: None)
        labels = [d for d in lines if d.get("type") == "label" and d["event"] not in NOISE | {"timer_start"}]
        used, rows, c = set(), [], Counter()
        for t, kind, ev, dg, text in g.log:
            if kind not in ("confirm", "guess"):
                continue
            near = [i for i, L in enumerate(labels) if i not in used and
                    L["t0"] - 1.5 <= t <= L["t1"] + 3 + (HOLD.get(L["event"], HOLD_DEFAULT) if L["event"] in RAMP else 0)]
            same = [i for i in near if labels[i]["event"] == ev]
            if same:
                used.add(same[0])
                c["right_" + kind] += 1
                mark = "ok"
            elif near:
                used.add(near[0])
                c["wrong_" + kind] += 1
                mark = f"WRONG (was {labels[near[0]]['event']})"
            else:
                c["extra_" + kind] += 1
                mark = "EXTRA"
            rows.append(f"   {t:6.1f} {kind:7} {mark:28} {text}")
        missed = [L["event"] for i, L in enumerate(labels) if i not in used]
        c["missed"] = len(missed)
        c["labels"] = len(labels)
        lt = sum(1 for d in lines if d.get("type") == "label" and d["event"] == "tare")
        c["tare_labels"], c["tare_found"] = lt, sum(1 for r in g.log if r[1] == "tare")
        total.update(c)
        print(f"== {f.name} ({water_of(lines)})  labels {len(labels)}: "
              f"confirmed {c['right_confirm']}, guessed right {c['right_guess']}, "
              f"wrong {c['wrong_confirm'] + c['wrong_guess']}, extra {c['extra_confirm'] + c['extra_guess']}, "
              f"missed {len(missed)} {missed}; tare {c['tare_found']}/{c['tare_labels']}")
        print("\n".join(rows))
    print(f"\nTOTAL labels {total['labels']}: confirmed {total['right_confirm']}, "
          f"guessed right {total['right_guess']}, wrong {total['wrong_confirm'] + total['wrong_guess']}, "
          f"extra {total['extra_confirm'] + total['extra_guess']}, missed {total['missed']}; "
          f"tare {total['tare_found']}/{total['tare_labels']}")


def live(a):
    flow = json.loads(FLOW.read_text()) if FLOW.exists() else build_flow(v60_files())
    q = queue.Queue()
    quiet = [True]

    def speaker():
        while True:
            text = q.get()
            if not os.environ.get("PREDICT_MUTE"):  # for tests: print only
                try:
                    subprocess.run(["say", text], timeout=30)  # a hung say (headphones switching) must not block the queue
                except subprocess.TimeoutExpired:
                    pass

    def out(text):
        print(f"[{time.strftime('%H:%M:%S')}] {text}{'  (silent)' if quiet[0] else ''}", flush=True)
        if not quiet[0]:
            q.put(text)

    threading.Thread(target=speaker, daemon=True).start()
    path = a.file
    if a.dir:
        start = time.time()
        print("waiting for a new recording in", a.dir, flush=True)
        while True:
            new = [p for p in Path(a.dir).glob("*.jsonl") if p.stat().st_mtime > start - 2 and p.stat().st_ctime > start - 2]
            if new:
                path = max(new, key=lambda p: p.stat().st_mtime)
                break
            time.sleep(0.3)
    print("following", path, flush=True)
    guide = None
    with open(path) as f:
        while True:
            pos = f.tell()
            line = f.readline()
            if not line or not line.endswith("\n"):
                if quiet[0]:
                    quiet[0] = False
                    if guide:
                        out("Система на связи." + (" " + guide.scale_text()
                                                   if getattr(guide, "scale_said", False) and guide.cur == "start" else ""))
                f.seek(pos)
                time.sleep(0.1)
                continue
            d = json.loads(line)
            if d.get("type") == "meta":
                guide = Guide(Model(flow, a.water, a.dose, targets_of(a)[-1]), targets_of(a), d.get("beeps", []), a.dripper_off, a.dose, a.grind, a.temp, out=out)
                continue
            if guide is not None:
                guide.confirm_only = a.confirm_only
                guide.grind_now = a.grind_now
                if a.pours and not guide.beeps:
                    guide.beeps, guide.voice_pours = [float(x) for x in a.pours.split(",")], True
            if guide is None:
                guide = Guide(Model(flow, a.water, a.dose, targets_of(a)[-1]), targets_of(a), [], a.dripper_off, a.dose, a.grind, a.temp, out=out)
            guide.feed(d)
            if d.get("type") == "conn" and d.get("state") in ("disconnected", "gone") and guide.doff_seen:
                out("Запись закончилась.")
                time.sleep(4)
                return


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("flow")
    sub.add_parser("eval")
    r = sub.add_parser("replay")
    r.add_argument("file")
    r.add_argument("--water", choices=["bottled", "tap"])
    r.add_argument("--targets", default="40,100,150,200")
    lv = sub.add_parser("live")
    lv.add_argument("file", nargs="?")
    lv.add_argument("--dir")
    lv.add_argument("--water", choices=["bottled", "tap"], required=True)
    lv.add_argument("--targets", default="40,100,150,200")
    lv.add_argument("--dripper-off", type=float)
    lv.add_argument("--dose", type=float, default=13.0)
    lv.add_argument("--grind", help="said after the beans come off, e.g. 21")
    lv.add_argument("--temp", help="said after the kettle comes off, e.g. 93")
    lv.add_argument("--confirm-only", action="store_true", help="stage 1: confirm steps, no next-step predictions")
    lv.add_argument("--pours", help="pour start times in s, e.g. 33,77,123: the guide says 'Лей до 100' then (no scale beeps)")
    lv.add_argument("--grind-now", help="where the grinder is set now; with --grind the guide says keep it or turn it")
    a = ap.parse_args()
    if a.cmd == "flow":
        flow = build_flow(v60_files())
        FLOW.write_text(json.dumps(flow, ensure_ascii=False, indent=1) + "\n")
        print(f"{FLOW.relative_to(ROOT)}: {len(flow['files'])} brews")
    elif a.cmd == "eval":
        evaluate()
    elif a.cmd == "replay":
        lines = read(a.file)
        flow = build_flow([x for x in v60_files() if x.resolve() != Path(a.file).resolve()])
        g, _ = replay(a.file, flow, a.water or water_of(lines), targets_of(a),
                      out=lambda s: None)
        for t, kind, ev, dg, text in g.log:
            print(f"{t:7.1f} {kind:8} {str(ev):15} {dg:8.1f}  {text}")
    elif a.cmd == "live":
        if not (a.file or a.dir):
            ap.error("live needs a file or --dir")
        live(a)


if __name__ == "__main__":
    main()
