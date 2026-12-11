# Kenect Racing â€” recovered project

Read RECOVERY_NOTES.md first. This is reconstructed source and requires local
validation.

## Dashboard preview

![Kenect Racing dashboard with synthetic driver standings](./docs/images/live-dashboard.png)

Screenshot from a local run of the [rehearsal branch](https://github.com/Tibiam22/Kenect-F1-Data-Project/tree/kenect-rehearsal) with synthetic results.

## Windows setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m unittest discover -v
```

Run the receiver:

```powershell
.\.venv\Scripts\python.exe -m f1tt live --recording data\event-001.jsonl
```

Open the local receiver's browser at HTTP port 8080. The Live page links to
Session Results. The host server binds only to 127.0.0.1.

For optional read-only LAN viewers:

```powershell
.\.venv\Scripts\python.exe -m f1tt live --recording data\event-002.jsonl --spectator-port 8085
```

Spectators use the laptop's LAN IPv4 address and port 8085. Their listener rejects
all POST commands. It is intended for your event network, not public Internet
deployment.

## F1 settings

Enable UDP telemetry, select the 2025 packet format, disable broadcast, and target
the collector laptop's reachable IPv4 address on UDP port 20777. Start with 20 Hz.
Both computers must remain connected to the local network, even if Steam is offline.
Allow the game's inbound UDP traffic through the receiver's Windows Firewall.

Real-device connectivity and game timing parity are not established by this
reconstruction.

## Rules

- Add/select an employee. Racing team comes from participant packets.
- Start begins an eight-minute wall-clock window.
- The lap underway at assignment is excluded.
- Every subsequent eligible valid full lap can set the result.
- A lap started before zero may finish after zero.
- End finishes early and retains completed eligible laps.
- Running results are provisional.
- Invalid and pending laps cannot win.
- Session, car, racing-team or known-track changes abort an active attempt.
- Counter rollback/flashback blocks new attempts until a new game session.
- Receiver restart aborts active attempts.
- Historical three-lap replay is retained as a compatibility path.

Times are integer milliseconds. Lap ownership is unique by game session UID,
player car and game lap number. History supplies authoritative sector times and
validity. Missing history remains pending.

Equal-time ordering is only a deterministic display order. The new official tie
policy and PostgreSQL ranking implementation remain undecided.

## Live and Results

Live includes speed, gear-relative RPM arc, DRS, pedals, timer, employee/event
position, rotating tilted track trace, sector comparisons, a six-card readout row,
and scrollable standings.

The decorative terrain does not represent measured elevation. The track outline
builds as motion data arrives. Reduced-motion browser preferences stop rotation.

Session Results includes lap history, validity, consistency spread, theoretical
best and sector differences against one completed reference lap. Timing alone
does not establish a braking-point or racing-line cause.

Fuel, ERS, wear and damage values may be fixed/reset in Time Trial. Prioritize
timing, driving inputs, temperatures and pressures.

## Recording and replay

Use a NEW capture filename each time. Existing recordings are never overwritten.

```powershell
.\.venv\Scripts\python.exe -m f1tt replay data\event-001.jsonl
```

Replay uses an isolated in-memory database and original event times. It does not
change the live database.

Raw JSONL captures contain format metadata, initial database state, receive times,
raw base64 datagrams and host commands.

## Reports and email

Host attempt logs offer a printable report and a mailto email draft. Download the
report, print it to PDF if desired, attach it manually and send through your mail app.
The application does not automatically send email or attach files.

## Synthetic sample

From the source checkout:

```powershell
.\.venv\Scripts\python.exe -m scripts.demo --output data\demo-001
.\.venv\Scripts\python.exe -m f1tt live --database data\demo-001\results.sqlite --recording data\demo-view-001.jsonl
```

Sample data is synthetic and is not proof of game timing parity.

SQL views: v_lap_facts and v_session_metrics.
See docs/LEARNING_ROADMAP.md for the next development exercises.
