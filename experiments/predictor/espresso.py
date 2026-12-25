"""Espresso voice guide (experiment): the V60 guide's step prediction on espresso recordings, plus the
shot itself from the machine and the scale, and the drink after it (bumble: sugar, shot, juice).

  python3 experiments/predictor/espresso.py eval                  # replay labeled espresso, leave-one-out
  python3 experiments/predictor/espresso.py live --dir <folder> [--dose 12] [--grind 113]
        [--stop-at 14] [--yield 24] [--sugar 5] [--juice 125]

Rules: docs/voice.md. Lines already in the file only set the state.
"""
import argparse, json, os, queue, subprocess, threading, time
from collections import Counter
from pathlib import Path

import predict as P

NOISE = P.NOISE | {"scale_moved", "first_drop", "flow_ramp", "pump_main", "pump_stop", "drip_tail",
                   "target", "catch_cup_on", "preinfusion_drip"}
RAMP = {"dose", "add_in"}
FLOW = Path(__file__).with_name("espresso-flow.json")


class EspressoGuide(P.Guide):
    RAMP = RAMP
    SAY = {
        "container_on": "Контейнер для зерна",
        "dose": "Зерно, {g}",
        "container_off": "Зерно сняли",
        "cup_on": "Чашка",
        "cup_off": "Чашку сняли",
    }
    OFF_SCALE = {"container_off": "Смолоть{grind}."}
    NEXT = {
        "container_on": "контейнер для зерна",
        "dose": "взвесить зерно",
        "container_off": "убрать зерно",
        "cup_on": "чашка",
        "add_in": "",
        "timer_start": "",
        "cup_off": "снять чашку",
    }

    def __init__(self, model, dose=12.0, grind=None, stop_at=None, yield_g=24.0, sugar=5.0, juice=125.0, out=print):
        super().__init__(model, [yield_g], [], None, dose, grind, None, out)
        self.stop_at, self.yield_g, self.sugar, self.juice = stop_at, yield_g, sugar, juice
        self.shot_done = False
        self.drop = False
        self.dose_said = self.juice_said = False
        self.pending_juice = None
        self.k2_said, self.k2_before, self.k2_text = False, None, ""
        self.beans_off = self.cup = self.sugar_said = self.got_beans = self.brewing = False
        self.cup_level = self.fine = self.m_amount = self.juice_base = None
        self.m_since, self.amount_before = 0.0, 0.0
        self.off_pending, self.scale_said = None, False

    def next_phrase(self, e):
        if e == "add_in":
            return f"сок, {int(self.juice)} грамм" if self.shot_done else f"сахар, {g_short(self.sugar)}"
        if e == "timer_start":
            return "чашку под машину, тара, старт машины, таймер на основном проливе"
        return self.NEXT[e]

    def event_text(self, ev, d):
        if ev == "add_in":
            return f"Сок, {P.g_(d)}" if d > 30 else f"Сахар, {P.g_(d)}"
        return super().event_text(ev, d)

    def speak_event(self, t, ev, d, kind, before):
        if ev == "add_in" and d > 30:  # juice: the drink is ready
            text = self.event_text(ev, d)
            if kind == "guess":
                text = "Похоже, " + text[0].lower() + text[1:]
            self.last = (ev, d, t, before)
            self.say(t, kind, ev, d, text + ". Готово, перемешать.")
            return
        super().speak_event(t, ev, d, kind, before)

    # Espresso prep on the machine's stand is too noisy for step guesses (eval: 78 extra phrases on 65
    # labeled steps), so the guide follows fixed phases and speaks only:
    #  - weighed amounts (beans, sugar, juice) when they reach the recipe (beans and sugar within 0.1 g,
    #    juice within 5 g); a value off the recipe only after 20 s with no change (the owner changed the
    #    target on the fly), never intermediate values;
    #  - tare (exact zero), the cup, the beans taken off;
    #  - after the sugar, cup moves and the scale carried to the machine are silent (only tare speaks).
    def phase(self):
        if self.shot_done:
            return "juice"
        if self.timer:
            return "shot"
        if not self.beans_off:
            return "beans"
        if not self.cup:
            return "cup"
        if not self.sugar_said:
            return "sugar"
        return "ready"

    def step(self, t, old, new):
        d = new - old
        ph = self.phase()
        if ph == "shot":
            return
        if abs(new) <= 0.15 and abs(old) >= 1.0:  # a tare lands on exact zero
            self.measure_reset(t)
            nxt = {"beans": f" Дальше: зерно, {P.g_(self.dose)}.", "sugar": f" Дальше: сахар, {P.g_(self.sugar)}.",
                   "ready": "" if self.brewing else " Дальше: старт машины.",
                   "juice": f" Дальше: сок, {P.g_(self.juice)}."}.get(ph, "")
            if ph == "sugar":
                self.cup_level = 0.0
            if ph == "juice":
                self.juice_base = 0.0
            self.say(t, "tare", "tare", d, "Тара." + nxt)
            return
        if abs(d) > 300:  # the scale lifted or carried
            return
        grind = f" на {self.grind}" if self.grind else ""
        if ph == "beans" and -45 <= d <= -15 and self.got_beans:
            self.off_pending = (t, self.amount_before)  # spoken if the container does not come back
        elif ph == "beans" and 15 <= d <= 45 and self.off_pending:
            self.off_pending = None  # lifted to scoop from the jar and put back
        elif ph == "juice" and d < -150 and not self.juice_said and self.m_amount and self.m_amount >= 20:
            self.juice_said = True  # cup lifted with the juice in it
            self.say(t, "confirm", "add_in", self.m_amount, f"Сок, {P.g_(self.m_amount)}. Готово, перемешать.")
        elif ph == "juice" and 170 <= d <= 260:
            self.juice_base = new  # the cup with the shot is back on the scale: juice counts from here
        elif ph in ("beans", "cup") and 170 <= d <= 245:
            if self.off_pending:
                self.check_off(t + 99)
            self.beans_off = self.beans_off or self.got_beans
            self.cup, self.cup_level = True, new
            self.measure_reset(t)
            self.say(t, "confirm", "cup_on", d, f"Чашка. Дальше: сахар, {P.g_(self.sugar)}.")

    def check_off(self, t):
        if self.off_pending and t - self.off_pending[0] >= 8:
            _, amt = self.off_pending
            self.off_pending, self.beans_off = None, True
            grind = f" на {self.grind}" if self.grind else ""
            val = "" if self.dose_said else f", {fmt(amt)} грамма"
            self.say(t, "confirm", "container_off", -amt, f"Зерно сняли{val}. Смолоть{grind}. Дальше: чашка, сахар {P.g_(self.sugar)}.")

    def measure_reset(self, t):
        self.m_since = t
        self.m_amount = None

    def measure(self, t, med):
        """Called with every stable fine reading: beans, sugar and juice against the recipe."""
        ph = self.phase()
        if ph == "beans":
            amt, target, tol, name = med, self.dose, 0.1, "Зерно"
            if amt >= 0.5:
                self.got_beans = True
                self.amount_before = amt
        elif ph == "sugar":
            amt, target, tol, name = med - (self.cup_level or 0.0), self.sugar, 0.1, "Сахар"
        elif ph == "juice" and not self.juice_said:
            if self.juice_base is None or med - self.juice_base < 20:
                self.juice_base = med  # level before the juice (cup with the shot, after a tare or not)
            amt, target, tol, name = med - self.juice_base, self.juice, 5.0, "Сок"
            if amt < 20:
                return
        else:
            return
        if amt < 0.5:
            return
        step_g, hold = (1.0, 1.0) if ph == "juice" else (0.1, 1.5)
        if self.m_amount is None or abs(amt - self.m_amount) >= step_g:
            self.m_amount, self.m_since = amt, t
        said = {"beans": self.dose_said, "sugar": self.sugar_said, "juice": self.juice_said}[ph]
        if said:
            return
        hit = abs(amt - target) <= tol and t - self.m_since >= hold
        idle = t - self.m_since >= 20 and amt >= 0.5 * target
        if not (hit or idle):
            return
        val = f"{fmt(amt)} грамма" if name != "Сок" else P.g_(amt)
        if ph == "beans":
            self.dose_said = True
            self.say(t, "confirm", "dose", amt, f"{name}, {val}." + (" По рецепту." if hit else "") + " Дальше: убрать зерно.")
        elif ph == "sugar":
            self.sugar_said = True
            self.say(t, "confirm", "add_in", amt, f"{name}, {val}." + (" По рецепту." if hit else "") +
                     " Дальше: тара, чашку под машину, старт машины.")
        else:
            self.juice_said = True
            self.say(t, "confirm", "add_in", amt, f"{name}, {val}. Готово, перемешать.")

    def feed(self, d):
        kind = d.get("type")
        if kind == "conn" and d.get("state") == "connected":
            if self.scale_said:
                return
            self.scale_said = True
            self.say(d["t"], "conn", None, 0, "Весы на связи. Дальше: взвесить зерно, " + P.g_(self.dose) + ".")
            return
        if kind == "k2_conn" and d.get("state") == "connected" and not self.k2_said:
            self.k2_said = True
            self.say(d["t"], "machine", None, 0, "Машина на связи.")
            return
        if kind == "k2_settings" and self.k2_before is None:
            self.k2_before = d
            return
        if kind == "k2_set":
            want, before = d.get("want", {}), self.k2_before or {}
            names = {"temp": "temp_c"}
            same = all(before.get(names.get(k, k)) == v for k, v in want.items())
            what = settings_text(want)
            if not d.get("accepted"):
                text = f"Настройки машины не приняты: {', '.join(d.get('bad', [])) or 'нет ответа'}. Проверь на машине."
            elif same:
                text = f"Настройки уже стояли под рецепт: {what}."
            else:
                text = f"Настройки машины изменил под рецепт: {what}."
            self.k2_text = text
            self.say(d["t"], "machine", None, 0, text)
            return
        if kind == "k2" and d.get("state") == "brewing" and not self.timer and not self.shot_done:
            self.brewing = True
            self.say(d["t"], "machine", None, 0, "Машина пошла: нагрев, потом предсмачивание и пауза. "
                     "Таймер весов на основном проливе.")
            return
        if kind == "k2_stop":
            self.say(d["t"], "machine", None, d.get("g", 0),
                     f"Насос стоп, {P.g_(d.get('g', 0))}. Чашку снять на {int(self.yield_g)}.")
            return
        if kind == "w" and d["ms"] > 0 and not self.timer and not self.shot_done:
            self.timer = True
            self.base = d["g"]
            stop = f"Насос встанет на {int(self.stop_at)}, " if self.stop_at else ""
            self.say(d["t"], "event", "timer_start", 0, f"Таймер пошёл. {stop}чашку снять на {int(self.yield_g)}.")
            self.last_ms = d["ms"]
            return
        super().feed(d)
        if kind == "w":
            self.check_off(d["t"])
        if kind == "w":  # fine reading: small additions below the step threshold count too
            vals = [x for _, x in self.win]
            if len(vals) >= 5 and max(vals) - min(vals) <= (0.6 if self.shot_done else 0.2):
                med = sorted(vals)[len(vals) // 2]
                self.fine = med
                self.measure(d["t"], med)

    def brew(self, t, g):
        if self.shot_done:
            return
        if not self.drop and g >= getattr(self, "base", 0) + 0.5:
            self.drop = True
            self.say(t, "pour", None, g, f"Первая капля, {P.t_(self.tsec)}.")
        if g >= 10 and "10" not in self.hit:
            self.hit.add("10")
            self.say(t, "pour", None, g, f"10, {P.t_(self.tsec)}.")
        if g >= self.yield_g - 0.5:
            self.shot_done = self.doff_seen = True
            self.advance("target")
            self.expect = ["cup_off"]
            self.say(t, "pour", None, g, f"{int(self.yield_g)}, {P.t_(self.tsec)}. Снимай чашку. "
                     f"Дальше: сок, {P.g_(self.juice)}.")


def fmt(x):
    return str(round(x, 1)).replace(".", ",")


def settings_text(w):
    parts = []
    if "temp" in w: parts.append(f"{w['temp']} градуса" if w['temp'] % 10 in (2, 3, 4) and w['temp'] % 100 not in (12, 13, 14) else f"{w['temp']} градусов")
    if "flow" in w: parts.append(f"поток {w['flow']}")
    if "soak" in w: parts.append(f"предсмачивание {w['soak']}")
    if "pause" in w: parts.append(f"пауза {w['pause']}")
    if "extraction" in w: parts.append(f"экстракция {w['extraction']}")
    return ", ".join(parts)


def g_short(x):
    return P.g_(x)


def files():
    return P.v60_files("espresso")


def build(fs):
    return P.build_flow(fs, NOISE)


def model(flow, dose):
    return P.Model(flow, "tap", dose, None, ramp=RAMP)


def replay(path, flow, out=lambda s: None):
    lines = P.read(path)
    brew = next((d for d in lines if d.get("type") == "brew"), {})
    dose = brew.get("dose_g") or 12.0
    target = next((L["g"] for L in lines if L.get("type") == "label" and L["event"] == "target"), 24.0)
    g = EspressoGuide(model(flow, dose), dose, yield_g=target, out=out)
    for d in lines:
        g.feed(d)
    return g, lines


def evaluate():
    fs = files()
    total = Counter()
    for f in fs:
        g, lines = replay(f, build([x for x in fs if x != f]))
        labels = [d for d in lines if d.get("type") == "label" and d["event"] not in NOISE | {"timer_start"}]
        used, rows, c = set(), [], Counter()
        for t, kind, ev, dg, text in g.log:
            if kind not in ("confirm", "guess"):
                continue
            near = [i for i, L in enumerate(labels) if i not in used and
                    L["t0"] - 1.5 <= t <= L["t1"] + 3 + (P.HOLD.get(L["event"], P.HOLD_DEFAULT) if L["event"] in RAMP else 0)]
            same = [i for i in near if labels[i]["event"] == ev]
            if same:
                used.add(same[0]); c["right_" + kind] += 1; mark = "ok"
            elif near:
                used.add(near[0]); c["wrong"] += 1; mark = f"WRONG (was {labels[near[0]]['event']})"
            else:
                c["extra"] += 1; mark = "EXTRA"
            rows.append(f"   {t:6.1f} {kind:7} {mark:28} {text}")
        missed = [L["event"] for i, L in enumerate(labels) if i not in used]
        c["missed"], c["labels"] = len(missed), len(labels)
        total.update(c)
        print(f"== {f.parent.parent.name} {f.name}: labels {len(labels)}, confirmed {c['right_confirm']}, "
              f"guessed right {c['right_guess']}, wrong {c['wrong']}, extra {c['extra']}, missed {missed}")
        print("\n".join(rows))
        print("   shot:", " | ".join(r[4] for r in g.log if r[1] in ("pour", "machine", "event")))
    print(f"\nTOTAL labels {total['labels']}: confirmed {total['right_confirm']}, guessed right "
          f"{total['right_guess']}, wrong {total['wrong']}, extra {total['extra']}, missed {total['missed']}")


def live(a):
    flow = build(files())
    q, quiet = queue.Queue(), [True]

    def speaker():
        while True:
            text = q.get()
            if not os.environ.get("PREDICT_MUTE"):
                try:
                    subprocess.run(["say", text], timeout=30)  # a hung say (headphones switching) must not block the queue
                except subprocess.TimeoutExpired:
                    pass

    def out(text):
        print(f"[{time.strftime('%H:%M:%S')}] {text}{'  (silent)' if quiet[0] else ''}", flush=True)
        if not quiet[0]:
            q.put(text)

    def out_now(text):  # spoken even while catching up
        print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)
        q.put(text)

    threading.Thread(target=speaker, daemon=True).start()
    start = time.time()
    path = Path(a.file) if a.file else None
    if not path:
        print("waiting for a new recording in", a.dir, flush=True)
        out_now("Система готова. Жду запись.")
    while not path:
        new = [p for p in Path(a.dir).glob("*.jsonl") if p.stat().st_ctime > start - 2]
        if new:
            path = max(new, key=lambda p: p.stat().st_mtime)
            break
        time.sleep(0.3)
    print("following", path, flush=True)
    g = EspressoGuide(model(flow, a.dose), a.dose, a.grind, a.stop_at, a.yield_g, a.sugar, a.juice, out=out)
    with open(path) as f:
        while True:
            pos = f.tell()
            line = f.readline()
            if not line or not line.endswith("\n"):
                if quiet[0]:
                    quiet[0] = False
                    st = []
                    if g.k2_said:
                        st.append("машина на связи")
                    if g.level is not None:
                        st.append("весы на связи")
                    out("Система готова" + (", " + " и ".join(st) if st else "") + "." +
                        (" " + g.k2_text if g.k2_text else "") +
                        (" Сахар в чашке. Дальше: чашку под машину, тара, старт машины." if g.sugar_said else
                         f" Чашка на весах. Дальше: сахар, {P.g_(g.sugar)}." if g.cup else
                         f" Зерно взвешено. Дальше: чашка, сахар {P.g_(g.sugar)}." if g.dose_said else
                         f" Дальше: взвесить зерно, {P.g_(g.dose)}."))
                f.seek(pos)
                time.sleep(0.1)
                continue
            d = json.loads(line)
            g.feed(d)
            if d.get("type") == "conn" and d.get("state") in ("disconnected", "gone") and g.shot_done:
                out("Запись закончилась.")
                time.sleep(4)
                return


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("eval")
    lv = sub.add_parser("live")
    lv.add_argument("--dir")
    lv.add_argument("--file", help="follow a recording already running")
    lv.add_argument("--dose", type=float, default=12.0)
    lv.add_argument("--grind", help="said after the beans come off, e.g. 113")
    lv.add_argument("--stop-at", type=float, help="the pump stop weight given to coffee record")
    lv.add_argument("--yield", dest="yield_g", type=float, default=24.0, help="take the cup off at")
    lv.add_argument("--sugar", type=float, default=5.0)
    lv.add_argument("--juice", type=float, default=125.0)
    a = ap.parse_args()
    if a.cmd == "eval":
        evaluate()
    else:
        live(a)


if __name__ == "__main__":
    main()
