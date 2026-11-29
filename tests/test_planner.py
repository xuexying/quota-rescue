#!/usr/bin/env python3
"""Tests for quota-rescue/scripts/planner.py.  Run:  python3 tests/test_planner.py"""
import importlib.util, json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLANNER = os.path.join(ROOT, "quota-rescue", "scripts", "planner.py")
spec = importlib.util.spec_from_file_location("planner", PLANNER)
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)

TZ, T = "Asia/Singapore", "+08:00"
WEEK_END = "2026-11-30T09:00:00" + T
failed = []


def plan(now, five_used, five_reset, weekly_used, weekly_reset=WEEK_END, config=None, **extra):
    return P.plan({"now": now + T, "five_hour": {"used_pct": five_used, "resets_at": five_reset + T},
                   "weekly": {"used_pct": weekly_used, "resets_at": weekly_reset},
                   "config": {"tz": TZ, **(config or {})}, **extra})


def check(name, cond, detail=""):
    print("PASS" if cond else "FAIL", "|", name, detail)
    if not cond:
        failed.append(name)


def expect(name, d, action, mode=None):
    check(name, d["action"] == action and d["mode"] == mode, f"-> {d['action']} {d.get('mode')} {d.get('budget_five_pct')}")


# ---- when to act ----
expect("last hour of the window, light week", plan("2026-11-26T15:10:00", 30, "2026-11-26T16:00:00", 20), "burn", "window-tail")
expect("window still early", plan("2026-11-26T12:10:00", 30, "2026-11-26T16:00:00", 20), "wait")
expect("heavy week, user on pace", plan("2026-11-26T15:10:00", 30, "2026-11-26T16:00:00", 62), "skip")
expect("window nearly full", plan("2026-11-26T15:10:00", 93, "2026-11-26T16:00:00", 20), "skip")
expect("week just started", plan("2026-11-23T15:10:00", 10, "2026-11-23T16:00:00", 2), "skip")
expect("user asleep, light week", plan("2026-11-27T02:30:00", 0, "2026-11-27T07:30:00", 25), "burn", "quiet-hours")
expect("week ends in 6 hours", plan("2026-11-30T03:00:00", 10, "2026-11-30T07:30:00", 70, config={"quiet_hours": [23, 2]}), "burn", "weekly-tail")
expect("3 minutes to reset", plan("2026-11-26T15:57:00", 30, "2026-11-26T16:00:00", 20), "wait")
expect("nothing readable", P.plan({"now": "2026-11-26T15:10:00" + T, "config": {"tz": TZ}}), "skip")

# ---- user settings ----
expect("window-tail switched off", plan("2026-11-26T15:10:00", 30, "2026-11-26T16:00:00", 20, config={"enabled_modes": ["quiet-hours", "weekly-tail"]}), "wait")
expect("quiet-hours switched off", plan("2026-11-27T02:30:00", 0, "2026-11-27T07:30:00", 25, config={"enabled_modes": ["window-tail"]}), "wait")
expect("90 min before reset, standard", plan("2026-11-26T14:30:00", 30, "2026-11-26T16:00:00", 20), "wait")
expect("90 min before reset, lead_min=120", plan("2026-11-26T14:30:00", 30, "2026-11-26T16:00:00", 20, config={"lead_min": 120}), "burn", "window-tail")
expect("90 min before reset, aggressive", plan("2026-11-26T14:30:00", 30, "2026-11-26T16:00:00", 20, config={"preset": "aggressive"}), "burn", "window-tail")
expect("needs 50% of the week unused, 40% left", plan("2026-11-26T15:10:00", 30, "2026-11-26T16:00:00", 60, "2026-11-27T09:00:00" + T, config={"min_weekly_unused_pct": 50}), "skip")
expect("week ends in 20h, standard waits", plan("2026-11-29T13:00:00", 10, "2026-11-29T17:00:00", 40), "wait")
expect("week ends in 20h, weekly_tail_hours=24", plan("2026-11-29T13:00:00", 10, "2026-11-29T17:00:00", 40, config={"weekly_tail_hours": 24}), "burn", "weekly-tail")
a = plan("2026-11-26T15:30:00", 30, "2026-11-26T16:00:00", 20, config={"preset": "conservative"})
b = plan("2026-11-26T15:30:00", 30, "2026-11-26T16:00:00", 20, config={"preset": "aggressive"})
check("conservative spends less than aggressive", a["budget_five_pct"] < b["budget_five_pct"], f"{a['budget_five_pct']} < {b['budget_five_pct']}")

# ---- the budget never exceeds the window's room or the weekly surplus ----
d = plan("2026-11-28T15:10:00", 10, "2026-11-28T16:00:00", 55)
n = d["numbers"]
check("budget bound by weekly surplus", n.get("bound_by") == "weekly" and d["budget_five_pct"] * n["k"] <= n["weekly_surplus"] + 0.06)
d = plan("2026-11-26T15:10:00", 30, "2026-11-26T16:00:00", 20)
check("budget within the window's spare room", d["budget_five_pct"] <= d["numbers"]["spare_five"] + 1e-6)

# ---- weekly quota that is low with days to go is kept for the user ----
d = plan("2026-11-27T15:10:00", 10, "2026-11-27T16:00:00", 85, "2026-12-01T15:00:00" + T)
expect("window 10% used, weekly 85% used, 4 days to reset", d, "skip")
check("...and the reason says it is kept for later", "留给你后面用" in d["reason"])
expect("same balance, 5 hours to the weekly reset", plan("2026-12-01T10:00:00", 10, "2026-12-01T10:50:00", 85, "2026-12-01T15:00:00" + T), "burn", "window-tail")
expect("82% used (70 by us), 3 days to go", plan("2026-11-28T15:10:00", 10, "2026-11-28T16:00:00", 82, "2026-12-01T15:00:00" + T, burned_weekly_pct=70), "skip")
d = plan("2026-11-28T15:10:00", 10, "2026-11-28T16:00:00", 60, "2026-12-01T15:00:00" + T, burned_weekly_pct=50)
check("60% used (50 by us), 3 days: spends but keeps the hold", d["action"] == "burn" and d["numbers"]["weekly_surplus"] <= 40 - d["numbers"]["held_for_later"] + 1e-6)
for preset, want in (("conservative", "skip"), ("standard", "burn"), ("aggressive", "burn")):
    d = plan("2026-11-28T15:10:00", 10, "2026-11-28T16:00:00", 70, "2026-12-01T15:00:00" + T, burned_weekly_pct=60, config={"preset": preset})
    check(f"70% used (60 by us), 3 days, {preset}", d["action"] == want, f"-> {d['action']}")

# ---- the user's own work goes first ----
base = dict(now="2026-11-28T15:10:00", five_used=28, five_reset="2026-11-28T16:00:00", weekly_used=41, weekly_reset="2026-12-01T09:00:00" + T)
idle = plan(**base)
busy = plan(**base, user_active=True)
both = plan(**base, user_active=True, user_choice="now")
check("user busy -> only suggest", idle["action"] == "burn" and busy["action"] == "suggest" and busy.get("recheck_min") == 3)
check("user says run alongside -> half the budget", both["action"] == "burn" and abs(both["budget_five_pct"] - idle["budget_five_pct"] / 2) < 0.2)

# ---- state file: config -> check -> commit -> calibration ----
st = os.path.join(tempfile.mkdtemp(), "state.json")
run = lambda *args: json.loads(subprocess.run([sys.executable, PLANNER, *args], capture_output=True, text=True, check=True).stdout)
c = run("config", st, json.dumps({"preset": "standard", "tz": TZ, "quiet_hours": [1, 7]}))
check("config saved and resolved", c["effective"]["lead_min"] == 60 and c["effective"]["weekly_hold_per_day"] == 5)
reading = lambda now, f_used, f_reset, w_used, **kw: json.dumps({"now": now + T, "five_hour": {"used_pct": f_used, "resets_at": f_reset + T},
                                                                  "weekly": {"used_pct": w_used, "resets_at": WEEK_END}, **kw})
d1 = run("check", st, reading("2026-11-26T12:10:00", 30, "2026-11-26T16:00:00", 20))
d2 = run("check", st, reading("2026-11-26T15:10:00", 30, "2026-11-26T16:00:00", 20))
d3 = run("check", st, reading("2026-11-26T15:10:00", 30, "2026-11-26T16:00:00", 20, user_active=True))
d4 = run("check", st, reading("2026-11-26T15:55:00", 30, "2026-11-26T16:00:00", 20, user_active=True, gave_up=True))
state = json.load(open(st))
check("wait is logged, burn and suggest are not, giving way is", [d1["action"], d2["action"], d3["action"], d4["action"]] == ["wait", "burn", "suggest", "skip"] and len(state["skips"]) == 2)
runfile = os.path.join(os.path.dirname(st), "run.json")
json.dump({"id": "T-1", "date": "2026-11-26", "started_at": "2026-11-26T15:10:00" + T, "trial": True, "five": {"before": 30, "after": 90},
           "weekly": {"before": 20, "after": 29}, "tokens": 540000, "tokens_measured": True, "questions": []}, open(runfile, "w"))
check("a trial run teaches nothing", run("commit", st, runfile)["calibration"] == {})
json.dump({"id": "R-1", "date": "2026-11-26", "started_at": "2026-11-26T15:10:00" + T, "five": {"before": 30, "after": 90},
           "weekly": {"before": 20, "after": 29}, "tokens": 540000, "tokens_measured": True, "questions": []}, open(runfile, "w"))
c2 = run("commit", st, runfile)
state = json.load(open(st))
check("a real run replaces the trial and calibrates", len(state["runs"]) == 1 and c2["calibration"] == {"k_weekly_per_five": 0.15, "tokens_per_five_pct": 9000})
d5 = run("check", st, reading("2026-11-27T15:10:00", 30, "2026-11-27T16:00:00", 35))
check("the calibrated ratio is used next time", d5["numbers"].get("k") == 0.15)

print()
print("ALL PASS" if not failed else f"{len(failed)} FAILED: {failed}")
sys.exit(1 if failed else 0)
