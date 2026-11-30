# -*- coding: utf-8 -*-
"""
make_test23_commands.py  --  command set for YeLink Test 2/3 (latency + output behaviour)

Writes test23_commands.csv with a scheduled start time for every command. The schedule
keeps a minimum gap between command starts and never reuses a pin while it may still be
high, so every edge on the logger can be attributed to one command.

Command categories (defaults, change the constants below):
  timed        p=N,v=1,d=D           D in DURATIONS, REPEATS each   -> rising edge (latency), falling edge (duration)
  latch_on     p=N,v=1,d=0           then after a random hold      -> rising edge (latency)
  latch_off    p=N,v=0                                             -> falling edge (off latency)
  cancel_on    p=N,v=1,d=5           then after CANCEL_AFTER s     -> rising edge
  cancel_off   p=N,v=0                                             -> falling edge; no second fall at 5 s
  batch        p=A,v=1,d=0.5;p=B,... 2-4 parts on different pins   -> rising edges; spread between pins
  malformed    bad or missing pin                                  -> firmware ERR, no edge on any pin
  final_latch  p=N,v=1,d=0 on every pin at the end                 -> all pins high; the runner then asks
                                                                      you to close the adapter window and
                                                                      checks that all four go low

Usage (cmd or Spyder):  python make_test23_commands.py [seed] [out.csv]
"""
import csv
import random
import sys

PINS          = [2, 3, 4, 5]
DURATIONS     = [0.05, 0.1, 0.5, 1.0, 2.0, 5.0]
REPEATS       = 10            # per duration           -> 60 timed commands
N_LATCH       = 15            # latch on/off pairs      -> 30 commands
N_CANCEL      = 10            # cancel pairs            -> 20 commands
CANCEL_D      = 5.0
CANCEL_AFTER  = 1.0
N_BATCH       = 10            # batches of 2-4 parts    -> 10 commands
BATCH_D       = 0.5
MALFORMED     = ["p=0,v=1,d=1", "p=1,v=1,d=1", "p=14,v=1,d=1", "p=99,v=1,d=1", "v=1,d=1", "p=-3,v=1,d=1"]
GAP           = 0.25          # s, minimum spacing between any two command starts
MARGIN        = 0.35          # s, pin idle time required after its expected falling edge
LATCH_HOLD    = (0.3, 3.0)    # s, random hold for latch pairs


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    out = sys.argv[2] if len(sys.argv) > 2 else "test23_commands.csv"
    rng = random.Random(seed)

    tasks = ([("timed", d) for d in DURATIONS for _ in range(REPEATS)]
             + [("latch", None)] * N_LATCH
             + [("cancel", None)] * N_CANCEL
             + [("batch", rng.choice([2, 3, 4])) for _ in range(N_BATCH)]
             + [("malformed", m) for m in MALFORMED])
    rng.shuffle(tasks)

    events = []                      # dicts with t, category, command, pins, group, d
    starts = []                      # all scheduled start times, for spacing
    pin_free = {p: 0.0 for p in PINS}
    cursor = 1.0
    group = 0

    def free_slot(t):
        """Move t forward until it is at least GAP away from every scheduled start."""
        changed = True
        while changed:
            changed = False
            for s in starts:
                if abs(t - s) < GAP - 1e-9:
                    t = s + GAP
                    changed = True
        return t

    def add(t, category, command, pins, grp, d):
        events.append({"t": round(t, 3), "category": category, "command": command,
                       "pins": ";".join(str(p) for p in pins), "group": grp, "d": d})
        starts.append(t)

    def least_busy(k):
        return sorted(PINS, key=lambda p: pin_free[p])[:k]

    for kind, arg in tasks:
        group += 1
        if kind == "timed":
            d = arg
            pin = least_busy(1)[0]
            t = free_slot(max(cursor, pin_free[pin]))
            add(t, "timed", f"p={pin},v=1,d={d:g}", [pin], group, d)
            pin_free[pin] = t + d + MARGIN
            cursor = t + GAP

        elif kind == "latch":
            pin = least_busy(1)[0]
            t_on = free_slot(max(cursor, pin_free[pin]))
            add(t_on, "latch_on", f"p={pin},v=1,d=0", [pin], group, 0.0)
            t_off = free_slot(t_on + rng.uniform(*LATCH_HOLD))
            add(t_off, "latch_off", f"p={pin},v=0", [pin], group, 0.0)
            pin_free[pin] = t_off + MARGIN
            cursor = t_on + GAP

        elif kind == "cancel":
            pin = least_busy(1)[0]
            t_on = free_slot(max(cursor, pin_free[pin]))
            add(t_on, "cancel_on", f"p={pin},v=1,d={CANCEL_D:g}", [pin], group, CANCEL_D)
            t_off = free_slot(t_on + CANCEL_AFTER)
            add(t_off, "cancel_off", f"p={pin},v=0", [pin], group, 0.0)
            # keep the pin idle until after the cancelled timer WOULD have expired,
            # so a wrongly surviving timer produces a clearly unexplained falling edge
            pin_free[pin] = t_on + CANCEL_D + MARGIN
            cursor = t_on + GAP

        elif kind == "batch":
            k = arg
            pins = least_busy(k)
            t = free_slot(max([cursor] + [pin_free[p] for p in pins]))
            cmd = ";".join(f"p={p},v=1,d={BATCH_D:g}" for p in pins)
            add(t, "batch", cmd, pins, group, BATCH_D)
            for p in pins:
                pin_free[p] = t + BATCH_D + MARGIN
            cursor = t + GAP

        elif kind == "malformed":
            t = free_slot(cursor)
            add(t, "malformed", arg, [], group, 0.0)
            cursor = t + GAP

    # final: latch every pin on, for the close-window check
    group += 1
    t = free_slot(max([cursor + 1.0] + list(pin_free.values())))
    for p in PINS:
        add(t, "final_latch", f"p={p},v=1,d=0", [p], group, 0.0)
        t = free_slot(t + GAP)

    events.sort(key=lambda e: e["t"])
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["index", "t_offset_s", "category", "command", "pins", "group", "d"])
        w.writeheader()
        for i, e in enumerate(events):
            w.writerow({"index": i, "t_offset_s": f"{e['t']:.3f}", "category": e["category"],
                        "command": e["command"], "pins": e["pins"], "group": e["group"], "d": e["d"]})

    counts = {}
    for e in events:
        counts[e["category"]] = counts.get(e["category"], 0) + 1
    print(f"Wrote {len(events)} commands to {out} (seed {seed}), run length about {events[-1]['t']:.0f} s")
    for k in sorted(counts):
        print(f"  {k:12s} {counts[k]}")


if __name__ == "__main__":
    main()
