#!/usr/bin/env python3
"""quota-rescue planner. All percentages are 0-100 "used" readings from Settings > Usage.

  planner.py config STATE ['{"preset":"aggressive","lead_min":90}']  -> save settings, print the effective ones
  planner.py check  STATE READINGS_JSON   -> decide; records skip / next check in STATE; prints the decision
  planner.py commit STATE RUN_JSON        -> append a finished run, recalibrate, tidy; prints totals
  planner.py plan < input.json            -> pure decision, touches nothing
"""
import json, sys, statistics, pathlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

CFG = {
    "tz": "UTC",
    "enabled_modes": ["window-tail", "quiet-hours", "weekly-tail"],
    "lead_min": 60,               # 5h window counts as "about to expire" this many minutes before its reset
    "weekly_tail_hours": 12,      # weekly limit counts as "about to expire" this many hours before its reset
    "five_safety_pct": 5,         # part of the 5h window never spent
    "weekly_reserve_pct": 10,     # weekly headroom kept for the user (shrinks to 1 in the last 48h)
    "weekly_hold_per_day": 5,     # weekly points left untouched for each day still to go before the weekly reset
    "busier_factor": 1.25,        # assume the rest of the week is this much busier than the week so far
    "min_weekly_unused_pct": 0,   # act only if at least this much of the week is still unused
    "min_budget_pct": 5,          # below this a run is not worth starting
    "quiet_hours": [1, 7],        # local hours the user is asleep
    "quiet_cap_pct": 80,          # in quiet hours, spend at most this much of a window that outlives them
    "stop_before_reset_min": 4,   # stop this early so nothing spills into the next window
    "share_when_active": 0.5,     # if the user says "run alongside me", spend only this share of the budget
    "active_recheck_min": 3,      # while the user is busy, look again this often
    "k_weekly_per_five": 0.25,    # prior: 1 point of the 5h window costs 0.25 weekly points (replaced by calibration)
}
PRESETS = {
    "conservative": {"lead_min": 45, "weekly_tail_hours": 6, "five_safety_pct": 15, "weekly_reserve_pct": 20,
                     "busier_factor": 1.5, "min_budget_pct": 10, "quiet_cap_pct": 60, "weekly_hold_per_day": 8},
    "standard": {},
    "aggressive": {"lead_min": 120, "weekly_tail_hours": 24, "five_safety_pct": 2, "weekly_reserve_pct": 3,
                   "busier_factor": 1.0, "min_budget_pct": 3, "quiet_cap_pct": 95, "weekly_hold_per_day": 2},
}

def resolve(user_cfg):
    user_cfg = user_cfg or {}
    cfg = {**CFG, **PRESETS.get(user_cfg.get("preset", "standard"), {})}
    cfg.update({k: v for k, v in user_cfg.items() if k in CFG})
    return cfg

def _t(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None

def _iso(d):
    return d.isoformat(timespec="minutes")

def weekly_surplus(w, now, cfg, burned=0.0, last_week_organic=None):
    """Weekly points the user is on course to leave unused. None = too early to tell."""
    left_h = max((_t(w["resets_at"]) - now).total_seconds() / 3600, 0)
    elapsed_h = max(168 - left_h, 1)
    organic = max(w["used_pct"] - burned, 0)          # what the user spent themselves
    if elapsed_h < 24 and last_week_organic is None:
        return None, {"left_h": round(left_h, 1)}
    rate = organic / elapsed_h
    if last_week_organic is not None and elapsed_h < 48:   # early in the week, lean on last week's pace
        rate = max(rate, last_week_organic / 168)
    more = rate * cfg["busier_factor"] * left_h
    reserve = max(1.0, cfg["weekly_reserve_pct"] * min(1, left_h / 48))
    hold = cfg["weekly_hold_per_day"] * left_h / 24       # the further from the reset, the more stays untouched
    by_pace, by_hold = 100 - w["used_pct"] - more - reserve, 100 - w["used_pct"] - hold
    return min(by_pace, by_hold), {
        "left_h": round(left_h, 1), "user_will_still_use": round(more, 1), "reserve": round(reserve, 1),
        "forecast_end_without_us": round(w["used_pct"] + more, 1),
        "held_for_later": round(hold, 1), "limited_by": "hold" if by_hold < 1 else "pace"}

def plan(state):
    cfg = resolve(state.get("config"))
    tz = ZoneInfo(cfg["tz"])
    now = _t(state["now"]).astimezone(tz)
    five, weekly, modes = state.get("five_hour"), state.get("weekly"), cfg["enabled_modes"]
    out = {"action": "skip", "mode": None, "budget_five_pct": 0, "numbers": {}}
    if not five and not weekly:
        out.update(reason="读不到额度，不盲花 quota unreadable, so nothing is spent", next_check_at=_iso(now + timedelta(hours=3)))
        return out

    # 1) weekly pool: is there real surplus? (with several weekly limits the tightest one decides)
    surplus, wk = None, {}
    for p in [x for x in [weekly] + state.get("other_weekly", []) if x]:
        s, info = weekly_surplus(p, now, cfg, state.get("burned_weekly_pct", 0.0), state.get("last_week_organic_pct"))
        if s is None:
            out.update(reason="这周才刚开始，还看不出你用不用得完 too early in the week to forecast",
                       next_check_at=_iso(now + timedelta(hours=12)), numbers=info)
            return out
        if 100 - p["used_pct"] < cfg["min_weekly_unused_pct"]:
            s = 0
        if surplus is None or s < surplus:
            surplus, wk = s, info
    out["numbers"].update(wk)
    weekly_tail = wk.get("left_h") is not None and wk["left_h"] <= cfg["weekly_tail_hours"]
    if surplus is not None and surplus < 1:
        held = wk.get("limited_by") == "hold"          # little weekly quota left and the reset is still far away
        out.update(reason="周额度剩得不多、离重置还早，留给你后面用 weekly quota is low with days to go, so it is kept for you" if held
                   else "按你现在的节奏，这周额度自己就用得完 you are on pace to use the week yourself",
                   next_check_at=_iso(now + timedelta(hours=12)))
        return out

    # 2) 5h window: when is spending safe for the user?
    used5 = five["used_pct"] if five else 0.0
    reset5 = _t(five["resets_at"]).astimezone(tz) if five and five.get("resets_at") else now + timedelta(hours=5)
    left_min = (reset5 - now).total_seconds() / 60
    q0, q1 = cfg["quiet_hours"]
    quiet = (q0 <= now.hour < q1) if q0 < q1 else (now.hour >= q0 or now.hour < q1)
    quiet_end = now.replace(hour=q1, minute=0, second=0, microsecond=0)
    if quiet_end <= now:
        quiet_end += timedelta(days=1)
    gap = timedelta(minutes=cfg["stop_before_reset_min"])
    if left_min <= cfg["stop_before_reset_min"] + 3:
        out.update(action="wait", reason="离重置太近，来不及问完 too close to the reset", next_check_at=_iso(reset5 + timedelta(hours=4)))
        return out
    if left_min <= cfg["lead_min"] and "window-tail" in modes:
        mode, cap, stop = "window-tail", 100 - cfg["five_safety_pct"], reset5 - gap
    elif quiet and "quiet-hours" in modes:
        fits = reset5 <= quiet_end + timedelta(hours=1)      # the window dies before the user is back
        mode, cap, stop = "quiet-hours", (100 - cfg["five_safety_pct"]) if fits else cfg["quiet_cap_pct"], min(reset5 - gap, quiet_end)
    elif weekly_tail and "weekly-tail" in modes:
        mode, cap, stop = "weekly-tail", cfg["quiet_cap_pct"], reset5 - gap
    else:
        nxt = max(reset5 - timedelta(minutes=cfg["lead_min"]), now + timedelta(hours=1))
        out.update(action="wait", next_check_at=_iso(nxt),
                   reason="现在不是出手的时机，等窗口快重置再看 not a good moment yet; look again near the reset")
        return out
    if weekly:
        stop = min(stop, _t(weekly["resets_at"]).astimezone(tz) - gap)

    # 3) budget = the smaller of "room in the window" and "weekly surplus"
    spare5, k = cap - used5, cfg["k_weekly_per_five"]
    budget = spare5 if surplus is None else min(spare5, surplus / k)
    out["numbers"].update(five_used=used5, five_left_min=round(left_min), spare_five=round(spare5, 1), k=k,
                          weekly_surplus=None if surplus is None else round(surplus, 1),
                          bound_by="5h" if surplus is None or spare5 <= surplus / k else "weekly")
    if budget < cfg["min_budget_pct"]:
        out.update(reason="剩下的不值得专门跑一趟 what is left is too small to be worth a run",
                   next_check_at=_iso(reset5 + timedelta(hours=4)))
        return out
    active, choice = state.get("user_active"), state.get("user_choice")
    if active and choice == "now":
        budget *= cfg["share_when_active"]            # running alongside the user: leave them most of the room
    out.update(action="burn", mode=mode, budget_five_pct=round(budget, 1), target_five_pct=round(used5 + budget, 1),
               weekly_cap_pct=None if not weekly else round(weekly["used_pct"] + budget * k + 1, 1),
               expected_weekly_cost_pct=None if not weekly else round(budget * k, 1),
               stop_at=_iso(stop), next_check_at=_iso(reset5 + timedelta(hours=4)),
               reason={"window-tail": "5 小时窗口快重置了，还剩一大截没用 the 5h window resets soon with quota left",
                       "quiet-hours": "你在休息，这周又明显用不完 you are away and the week has surplus",
                       "weekly-tail": "周额度快重置了，剩下的马上作废 the weekly limit resets soon"}[mode])
    if active and choice != "now":                     # the user's own work goes first
        out.update(action="suggest", recheck_min=cfg["active_recheck_min"],
                   reason="你正在用，先不抢额度：题目发给你挑，等你停下来再开始 you are busy, so tasks are only offered for now")
    return out

# ---------- state file ----------
def load(path):
    p = pathlib.Path(path)
    st = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    for key, default in (("version", 2), ("config", {}), ("calibration", {}), ("runs", []), ("skips", []),
                         ("archived_tokens", 0), ("archived_runs", 0), ("note", "")):
        st.setdefault(key, default)
    return st

def save(path, st):
    pathlib.Path(path).write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")

def check(path, r):
    st = load(path)
    cfg = resolve(st["config"])
    now = r.get("now") or _iso(datetime.now(ZoneInfo(cfg["tz"])))
    w, last = r.get("weekly"), st.get("last_reading")
    burned = 0.0
    if w:
        week_start = _t(w["resets_at"]) - timedelta(days=7)
        burned = sum(x["weekly"]["after"] - x["weekly"]["before"] for x in st["runs"]
                     if x.get("started_at") and x.get("weekly") and x["weekly"].get("before") is not None
                     and _t(x["started_at"]) >= week_start)
        if last and abs((_t(w["resets_at"]) - _t(last["weekly_resets_at"])).total_seconds()) > 86400:   # a new week began
            st["last_week_organic_pct"] = max(last["weekly_used"] - last.get("burned", 0), 0)
        st["last_reading"] = {"at": now, "weekly_used": w["used_pct"], "weekly_resets_at": w["resets_at"], "burned": burned}
    user_cfg = dict(st["config"])
    if st["calibration"].get("k_weekly_per_five"):
        user_cfg["k_weekly_per_five"] = st["calibration"]["k_weekly_per_five"]
    d = plan({"now": now, "five_hour": r.get("five_hour"), "weekly": w, "other_weekly": r.get("other_weekly", []),
              "burned_weekly_pct": burned, "last_week_organic_pct": st.get("last_week_organic_pct"), "config": user_cfg,
              "user_active": r.get("user_active"), "user_choice": r.get("user_choice")})
    st["next_check"] = d["next_check_at"][:16].replace("T", " ")
    if r.get("gave_up"):                               # the user stayed busy, or said not this time
        d = {**d, "action": "skip", "reason": "你一直在用，这一轮让给你了 you were busy, so this round stayed yours"}
    if d["action"] in ("wait", "skip"):
        st["skips"] = (st["skips"] + [{"at": now[5:16].replace("T", " "), "reason": d["reason"]}])[-20:]
    save(path, st)
    return d

def calibrate(runs):
    ks, tp = [], []
    for r in runs:
        f, w = r.get("five") or {}, r.get("weekly") or {}
        if r.get("trial") or f.get("before") is None or f.get("after") is None or f["after"] - f["before"] < 10:
            continue                                   # readings are whole percents; small moves are noise
        d5 = f["after"] - f["before"]
        if w.get("before") is not None and w.get("after") is not None:
            ks.append(max(w["after"] - w["before"], 0.5) / d5)
        if r.get("tokens_measured") and r.get("tokens"):
            tp.append(r["tokens"] / d5)
    return {"k_weekly_per_five": round(statistics.median(ks), 3) if ks else None,
            "tokens_per_five_pct": round(statistics.median(tp)) if tp else None}

def commit(path, run):
    st = load(path)
    st["runs"] = [x for x in st["runs"] if not x.get("trial")] + [run]      # the first real run replaces the sample
    st["skips"] = [x for x in st["skips"] if "示意" not in x.get("at", "")]
    st["note"] = ""
    st["calibration"].update({k: v for k, v in calibrate(st["runs"]).items() if v})
    while len(st["runs"]) > 12:
        old = st["runs"].pop(0)
        st["archived_tokens"] += old.get("tokens") or 0
        st["archived_runs"] += 1
    save(path, st)
    return {"runs": len(st["runs"]) + st["archived_runs"],
            "tokens_all": st["archived_tokens"] + sum(x.get("tokens") or 0 for x in st["runs"]), "calibration": st["calibration"]}

if __name__ == "__main__":
    cmd, a = (sys.argv[1] if len(sys.argv) > 1 else "plan"), sys.argv[2:]
    if cmd == "plan":
        res = plan(json.load(sys.stdin))
    elif cmd == "config":
        st = load(a[0])
        if len(a) > 1:
            st["config"].update(json.loads(a[1]))
            save(a[0], st)
        res = {"saved": st["config"], "effective": resolve(st["config"])}
    elif cmd == "check":
        res = check(a[0], json.loads(a[1]))
    elif cmd == "commit":
        res = commit(a[0], json.loads(pathlib.Path(a[1]).read_text(encoding="utf-8")))
    else:
        sys.exit(__doc__)
    print(json.dumps(res, ensure_ascii=False, indent=1))
