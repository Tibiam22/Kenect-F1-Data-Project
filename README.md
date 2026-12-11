# Kenect Racing

F1 25 Time Trial collector, host controls and live spectator leaderboard. The
receiver stores results and the audit log in SQLite. See the
[rehearsal runbook](docs/REHEARSAL.md) for network setup, verification, backups
and manual scoring.

For event-day setup, backups, and offline scoring, open the
[event-day checklist](docs/EVENT-DAY.md).

## Dashboard preview

![Kenect Racing dashboard with synthetic driver standings](./docs/images/live-dashboard.png)

The dashboard shows the standings from a local run with two synthetic drivers. Live telemetry panels are idle in this capture.

## Install on the receiver laptop

From the source checkout in Windows PowerShell, with Python 3.12 installed:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m unittest discover -v
```

## Test without F1

```powershell
.\.venv\Scripts\python.exe -m scripts.demo --output data\demo-001 --interval 1
.\.venv\Scripts\python.exe -m f1tt replay data\demo-001\synthetic.jsonl --http-port 8080 --speed 0.5 --start-delay 10
```

Open [the dashboard](http://127.0.0.1:8080) in two browser windows during the
10-second countdown. Both should show driver swaps and standings without
refreshing. Alex should finish at 1:30.000 with sectors of 31.000, 28.000 and
31.000 seconds. Blair should finish at 1:33.000, a gap of +3.000 seconds. Replay
uses an in-memory database and opens only the read-only dashboard. Omit
`--http-port` for a JSON snapshot after playback.

To exercise host review, export or backup on synthetic data, stop replay and
open the demo database in live mode. The receiver starts even with the game off.

```powershell
.\.venv\Scripts\python.exe -m f1tt live --database data\demo-001\results.sqlite --recording data\demo-host-001.jsonl
```

Open [Session Results](http://127.0.0.1:8080/results). Export should include both
reviewed drivers. Try a correction to see the export require another review.

## Start the receiver for live driving

```powershell
.\.venv\Scripts\python.exe -m f1tt live --database data\rehearsal.sqlite --recording data\rehearsal-001.jsonl --spectator-port 8085
```

Open [Host controls](http://127.0.0.1:8080/host) on the receiver laptop. Open
`http://LAPTOP_IP:8085` on the TV or spectator device. The spectator listener
rejects host commands and serves live updates via SSE. Use a new capture filename
each time. Reuse the event database on a receiver restart and use a fresh one
for a different event or track.

## Scoring

- Start opens an eight-minute window. The lap underway at assignment is the
  excluded opening partial lap. The first three subsequent full laps are
  eligible, including attempts marked invalid or pending. Extra laps can be
  recorded for review.
- A lap started before zero may finish after zero. End stops the attempt early
  and keeps completed eligible laps.
- History supplies lap validity and all three sectors. A pending or invalid
  lap cannot score. Invalid, pending, excluded and stale sectors have gray
  cues. Purple marks event-best pace, green marks personal-best pace, and
  yellow marks slower pace. Tentative live splits are compared to valid
  eligible laps from completed attempts.
- Repeat attempts contribute to the employee's best and second-best valid
  laps. A missing second lap sorts behind a recorded second lap at the same best
  time. Employees still tied share a position, with the next position skipped.
  Team and sectors come from the lap that set the best time.
- Setup, assist and car/team changes are logged while the attempt continues
  within the same game session. A different lap stream starts with a partial
  lap. A game session change, track change, flashback or receiver restart aborts
  the active attempt. Completed attempts and their audit logs stay in SQLite.
- Running standings can change. The final CSV requires reviewed completed
  attempts. Late history can reconcile pending timing. Manual corrections are
  logged and retained when later game history disagrees. A scoring change or
  new discrepancy requires another review.
- Earlier database attempts and version 1 and 2 captures retain their original
  eligibility limits. The three-full-lap cap applies to new timed attempts.

Synthetic replay verifies software behavior. Use the real capture and the
runbook to verify timing parity and Quest stability on the intended equipment.

## Attempt reports

The host can download a printable attempt report or open a draft in their email
app. To share the report as a PDF, print it to PDF and attach it to the draft.

## Admin practice and on-track recovery

In Host controls, enter your name, check **Admin practice (unranked)**, and
click **Add employee**. Select that profile for your runs. Use **Map reference**
to compare against your own best or the official event best. Admin attempts
appear in attempt history and their times stay out of official standings,
sector benchmarks, and the standings export.

For a spin, let the driver recover safely. If needed, use F1 25’s **Reset to
Track** control where the game mode allows it. The attempt clock keeps running
and F1 25 determines lap validity. Avoid Flashback during official runs.
Flashbacks or lap counter rollbacks abort the attempt and require a new game
session. When a reset forces a new session, start a fresh attempt.

Lap validity comes from the game's full-lap flag. A small difference between
lap time and the sum of the sectors leaves both reported values intact.
