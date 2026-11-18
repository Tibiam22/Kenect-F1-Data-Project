# Rehearsal runbook

## Receiver and display

1. Install and run the smoke test in the [README](../README.md) on the receiver
   laptop. Start the real collector with a fresh rehearsal database and capture.
2. Run `ipconfig` on the laptop and note the IPv4 address of the active Wi-Fi or
   Ethernet adapter. In F1 25 on the gaming PC, enable UDP telemetry, select
   packet format **2025**, turn broadcast off, target that laptop IPv4 address,
   and use UDP **20777** at **20 Hz**.
3. Allow inbound UDP 20777 from the gaming PC on the receiver's active Windows
   Firewall profile. For a separate TV browser, also allow inbound TCP 8085 from
   the display device on that profile. The host dashboard uses loopback on
   port 8080. Use the [README](../README.md) startup command.
4. Open **Host controls** at `http://127.0.0.1:8080/host` on the laptop. Open
   `http://LAPTOP_IP:8085` on the separate display, select **TV view** and use
   full screen. A second laptop browser can also use
   `http://127.0.0.1:8085`. If the TV lacks a working browser, use HDMI from the
   laptop and put that spectator window on the TV.
5. Drive from the game. Confirm **Live telemetry**, a changing speed, gear and
   pedals, and an advancing lap timer. If the TV fails to load, try
   `Test-NetConnection LAPTOP_IP -Port 8085` from another Windows device. It
   tests the display's TCP path. Check UDP by seeing the real telemetry arrive
   in the laptop dashboard or by checking **UDP receiver** under Host controls.
   Guest Wi-Fi may isolate clients even on the same SSID. If it does, move to
   an approved network that permits device-to-device traffic, such as an
   approved wired connection for the PC and laptop, then update the target IP
   and recheck. Use HDMI if only the TV path is blocked.

## Acceptance checklist

- [ ] Run the synthetic replay first in two browsers. Confirm both update on
  their own and display the exact best-lap sectors and expected gap.
- [ ] With the Quest running and the real spectator output on, complete
  multiple attempts. Compare the game’s best valid lap and its sectors against
  the browser. Watch for VR stutter, tracking loss, game disconnect or display
  problems through a full attempt. If VR stutters on Wi-Fi, repeat on the
  intended wired arrangement if available, or trial 10 Hz and confirm the
  dashboard still updates and lap history agrees.
- [ ] Swap employees, repeat a driver, change setup/team/assists and check the
  attempt log. Run a faster opening partial, an invalid lap and a faster fourth
  full lap. All three should stay out of scoring. Start a qualifying lap before
  zero and finish it after zero. Check the equal-millisecond tie in replay.
- [ ] Refresh the TV tab mid-attempt. Stop telemetry briefly and check that age
  changes to stale and driving values clear, then resume. Restart the game
  session and confirm the open attempt aborts. In a separate rehearsal attempt,
  restart the receiver with a new capture filename and the same database.
  Confirm the browser reconnects, the open attempt is aborted and previous
  completed results remain.
- [ ] In **Session Results**, inspect pending history and compare completed
  attempts with the game or capture before marking them reviewed. If necessary
  use **Correct a recorded lap**, supplying lap time, all three sectors,
  validity, operator and reason. Confirm the audit shows old and new values.
  When late history changes an eligible result, review it again.
- [ ] End the final attempt. Download **Export reviewed standings** and check
  position, employee, team, best, gap and all three splits against the verified
  game results. Save the CSV, SQLite backup and raw capture together.
- [ ] Before Monday evening, walk through the full sequence on the intended kit
  using startup commands only. Freeze event feature scope after that run.
  Repeat the display, VR and export checks at Tuesday rehearsal.

## Shutdown, backup and restore

End the attempt, review the results and export. Download **SQLite backup** from
the host before stopping, then press Ctrl+C in the receiver window. Copy the raw
JSONL capture after shutdown. To restore, keep the original database and start
with `--database` pointed at a copy of the downloaded backup and a new
`--recording` path. Start a fresh game session before taking new attempts from a
restored database.

## Manual or Excel fallback

Use [manual-laps.csv](manual-laps.csv) in Excel, or print its columns. Start the
eight-minute clock with the host's stopwatch and mark the opening partial lap
as excluded. Record each of the first three full attempts, even if invalid, and
allow the lap underway before zero to finish. Record the time and three sectors
from the same lap on the game's results screen. Leave unresolved entries pending
and keep a screenshot or other game evidence for later reconciliation.

Filter for valid eligible rows. For each employee across attempts, take the two
lowest lap times in milliseconds and copy the team and sectors from their best
row. Use the best time, then second-best, to sort ascending. Use a blank second
time after any recorded second time at the same best. With both values equal,
share position and skip the next rank. The gap is each best time minus the
overall best, in milliseconds. Save the verified standings and retain the
original lap sheet and correction notes.


## Switching drivers

1. Finish or end the outgoing attempt. If any scoring lap is pending, wait
   for F1 25 to send its timing history before leaving the session.
2. Restart Time Trial in F1 25 and select the next employee in Host controls.
   Keep the receiver running. It recognizes a fresh game session by its
   telemetry session ID and retains earlier results.
3. Once the new session has fresh lap and car data, click **Start attempt**.
   If **Restart Session** leaves the old session ID or the dashboard reports a
   lap counter reset, exit to the game's menu and enter Time Trial again.
