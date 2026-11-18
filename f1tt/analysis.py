from html import escape
from datetime import datetime
from zoneinfo import ZoneInfo


def clock(ms):
    return "—" if ms is None else f"{ms // 60000}:{ms % 60000 / 1000:06.3f}"


def valid_laps(attempt):
    return [
        lap for lap in attempt["laps"]
        if lap.get("eligible", not lap["practice"]) and lap["valid"] and lap["sectors"]
        and lap["time_ms"] is not None
    ]


def analyze(attempt, reference=None):
    eligible = [lap for lap in attempt["laps"] if lap.get("eligible", not lap["practice"])]
    valid = valid_laps(attempt)
    invalid = sum(lap["time_ms"] is not None and not lap["valid"] for lap in eligible)
    pending = sum(lap["time_ms"] is None for lap in eligible)
    result = {
        "valid_laps": len(valid), "invalid_laps": invalid, "pending_laps": pending,
        "best_lap_ms": None, "spread_ms": None, "theoretical_best_ms": None,
        "sector_deltas_ms": None, "focus_sector": None, "notes": [],
    }
    if not valid:
        result["notes"].append("Complete a valid full lap for a timing comparison.")
        return result
    best = min(valid, key=lambda lap: (lap["time_ms"], lap["ordinal"]))
    result["best_lap_ms"] = best["time_ms"]
    result["spread_ms"] = max(lap["time_ms"] for lap in valid) - best["time_ms"]
    sector_bests = [
        min((lap["sectors"][index] for lap in valid if lap["sectors"][index] > 0), default=None)
        for index in range(3)
    ]
    if all(sector_bests):
        result["theoretical_best_ms"] = sum(sector_bests)
    result["notes"].append(
        f"{len(valid)} valid full lap(s), {invalid} invalid, {pending} pending."
    )
    if len(valid) > 1:
        result["notes"].append(
            f"Fastest-to-slowest valid lap spread: {result['spread_ms'] / 1000:.3f}s."
        )
    if reference and all(best["sectors"]):
        deltas = [best["sectors"][i] - reference["sectors"][i] for i in range(3)]
        result["sector_deltas_ms"] = deltas
        focus = max(range(3), key=lambda i: deltas[i])
        if deltas[focus] > 0:
            result["focus_sector"] = focus + 1
            result["notes"].append(
                f"Sector {focus + 1} was {deltas[focus] / 1000:.3f}s slower than "
                "the reference lap. Start your next comparison there."
            )
    gap = best["time_ms"] - (result["theoretical_best_ms"] or best["time_ms"])
    if gap > 0:
        result["notes"].append(
            f"Your best valid sectors suggest {gap / 1000:.3f}s of theoretical "
            "opportunity; that combination is not a completed lap."
        )
    result["notes"].append(
        "Timing identifies where to investigate, not the cause. Compare matching "
        "car/assist settings and distance-aligned speed/brake/throttle traces "
        "before recommending a driving change."
    )
    return result


def results_dataset(state):
    sessions = []
    for attempt in reversed(state["attempts"]):
        candidates = []
        for other in state["attempts"]:
            if other["status"] != "completed" or other.get("admin_practice"):
                continue
            if attempt.get("track_id") is not None:
                if other.get("track_id") != attempt["track_id"]:
                    continue
            elif other["session"] != attempt["session"]:
                continue
            for lap in valid_laps(other):
                if not lap.get("scored", True) or not all(lap["sectors"]):
                    continue
                candidates.append({
                    "name": other["name"], "team": other["team"],
                    "time_ms": lap["time_ms"], "sectors": lap["sectors"],
                })
        reference = min(candidates, key=lambda lap: lap["time_ms"]) if candidates else None
        sessions.append({
            **attempt, "analysis": analyze(attempt, reference),
            "reference": reference,
        })
    employees = {person["id"]: person for person in state["employees"]}
    for attempt in sessions:
        employee_id = attempt["employee_id"]
        employees.setdefault(employee_id, {
            "id": employee_id, "name": attempt["name"], "team": attempt["team"],
        })
    return {"employees": sorted(employees.values(), key=lambda person: person["name"].casefold()),
            "sessions": sessions}


def report(state, attempt_id):
    attempt = next((a for a in state["attempts"] if a["id"] == attempt_id), None)
    if attempt is None:
        raise KeyError("Unknown attempt")
    esc = lambda value: escape(str(value))
    rows = []
    for lap in attempt["laps"]:
        label = f"Lap {lap['ordinal']}" + (" · excluded outlap" if lap["practice"] else "")
        if not lap["practice"] and not lap.get("eligible", True):
            label += " · beyond scoring limit"
        status = "Pending" if lap["time_ms"] is None else "Valid" if lap["valid"] else "Invalid"
        values = [
            label, clock(lap["time_ms"]),
            *[clock(v) for v in (lap["sectors"] or [None] * 3)], status,
        ]
        rows.append("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in values) + "</tr>")
    started = datetime.fromtimestamp(
        attempt["started"], ZoneInfo("America/Denver")
    ).isoformat(timespec="seconds")
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<title>Kenect session results</title>'
        '<style>body{font:16px system-ui;max-width:1000px;margin:35px auto;padding:20px}'
        'table{width:100%;border-collapse:collapse}td,th{padding:10px;text-align:left;'
        'border-bottom:1px solid #ccc}</style>'
        f'<h1>Kenect Racing · {esc(attempt["name"])}</h1>'
        f'<p>Racing team: {esc(attempt["team"])}</p>'
        f'<p>Status: {esc(attempt["status"])} · Best scored lap: '
        f'<strong>{clock(attempt["best_ms"])}</strong></p>'
        f'<p>Attempt: {esc(attempt["id"])} · Started {esc(started)} (America/Denver)</p>'
        '<table><thead><tr><th>Lap</th><th>Lap time</th><th>S1</th><th>S2</th>'
        '<th>S3</th><th>Status</th></tr></thead><tbody>'
        + "".join(rows) +
        '</tbody></table><p>Excluded outlaps, invalid and pending laps do not score. '
        'Running timed results are provisional. Aborted attempts do not rank.</p>'
        '<p>Use your browser Print command to save this report as PDF.</p></html>'
    )
