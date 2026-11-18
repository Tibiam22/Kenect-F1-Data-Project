# Kenect Racing event-day checklist

## Start the receiver

On the Windows receiver laptop, open PowerShell in the repo with the project's
virtual environment active. Run `python -m unittest discover -q` before packing.
If you need to update the checkout, stop the current receiver before pulling
`kenect-rehearsal`. Install dependencies with `python -m pip install -e .` while
online if this is a new checkout or environment.

Use a fresh event database so VR test runs stay in the rehearsal database. This
command names the database by today's local date and gives each receiver start
its own recording. Reusing the same date keeps the event results on a restart.

```powershell
$eventDay = Get-Date -Format yyyy-MM-dd
$runStamp = Get-Date -Format yyyyMMdd-HHmmss
python -m f1tt live --database "data\event-$eventDay.sqlite" --recording "data\event-$runStamp.jsonl" --spectator-port 8085
```

- **Laptop host** [Open Host controls](http://127.0.0.1:8080/host).
- **TV** Open `http://LAPTOP_IP:8085` on the same network. If the TV can't reach
  the receiver, use HDMI and put the laptop spectator browser at
  `http://127.0.0.1:8085` on the TV.
- **Gaming PC** Find the laptop's current IPv4 address with `ipconfig`. In F1 25
  enable UDP telemetry, set format **2025**, broadcast **Off**, target the
  laptop IPv4 address, and use UDP **20777** at **20 Hz**. Confirm **Live
  telemetry** while driving. Guest Wi-Fi can block device-to-device traffic.
  If the game PC cannot reach the laptop after checking the address and
  firewall, use an approved wired network or switch to manual scoring.
- **VR smoke test** With the Quest, receiver, and TV running, finish a test
  attempt before event scoring. Check the game and dashboard agree on the
  best eligible lap. Use the rehearsal database for that test and stop its
  receiver before opening the event database.

## Run and hand off

1. Select the driver in **Host controls** and click **Start attempt** once on
   track. The eight-minute timer starts immediately.
2. Exclude the opening partial lap. The first three full laps can score. At
   zero, let the driver finish the lap already underway.
3. If you are stopping early, click **End attempt**. Check **Attempts** for
   pending game history before restarting Time Trial for the next employee.
   Keep the receiver running while restarting Time Trial.

## Save results and shut down

1. Finish the last attempt and wait for game history. In **Session Results**,
   use **Review attempt** for each completed official attempt, then click
   **Export reviewed standings**. Save the CSV where the host can retrieve it.
   If a scoring lap remains pending, resolve it using game evidence or use the
   manual fallback and retain the evidence.
2. In **Host controls**, click **Download SQLite backup**. Save the downloaded
   SQLite file with the CSV. Copy both to a second approved location.
3. Press **Ctrl+C** in the receiver terminal and wait for the PowerShell prompt.
   Copy the raw `data\event-*.jsonl` captures for that event alongside the backup.
   Keep the original event database in place.

### Restore

Stop the receiver. Copy the downloaded backup to a **new** database filename,
leaving the original database and backup intact. Set the backup path below to
the downloaded file and run this from the repo:

```powershell
$backupPath = "$env:USERPROFILE\Downloads\kenect-backup.sqlite"
$restoreStamp = Get-Date -Format yyyyMMdd-HHmmss
$restoredDb = "data\event-restored-$restoreStamp.sqlite"
Copy-Item -LiteralPath $backupPath -Destination $restoredDb -ErrorAction Stop
python -m f1tt live --database $restoredDb --recording "data\restore-$restoreStamp.jsonl" --spectator-port 8085
```

Check the roster and standings against the saved CSV. Restart Time Trial
before taking new attempts on the restored database.

## Excel or paper fallback

Open [manual-scoring.xlsx](manual-scoring.xlsx) in desktop Excel and save a
working copy. For paper, print the **Lap log** sheet or use
[manual-laps.csv](manual-laps.csv).

1. Use a stopwatch for the eight-minute attempt. Record the opening partial
   lap as excluded, the first three full laps even if invalid, and any lap
   already underway at zero. Extra laps stay in the log with **Eligible = No**.
2. Record F1 25's validity, total lap time and three sectors from the same lap,
   all in integer milliseconds. For example, `1:35.763` is `95763`.
   Keep the game-reported total even if the sector sum differs. Leave unknown
   timing **Pending** and save a game screenshot for reconciliation. Mark
   admin practice separately.
3. Filter the log to **Official**, **Eligible = Yes**, and **Valid**. For each
   driver, enter their fastest and second-fastest valid lap across attempts on
   the **Standings** sheet. Take the team and sectors from the actual best lap.
   Leave second-best blank if only one lap qualifies. The workbook calculates
   position and gap. Sort by Position or read the calculated ranks as entered.
4. If you're scoring on paper, compare fastest laps first and second-fastest
   laps when tied. A recorded second lap beats a blank second lap. If both
   times are tied, share the rank and skip the next position. Gap is each
   driver's best time minus the overall best time. Keep the original log and
   save or share the verified standings.

## Password-protected attempt deletion

To enable deletion, run these lines in the same PowerShell window before the
receiver startup command. Choose a password for this receiver run.

```powershell
$deleteSecret = Read-Host "Attempt deletion password" -AsSecureString
$env:F1TT_DELETE_PASSWORD = [pscredential]::new('receiver', $deleteSecret).GetNetworkCredential().Password
Remove-Variable deleteSecret
```

In Host controls, open an ended attempt, expand **Delete attempt**, enter the
password and click **Delete this attempt**. The attempt disappears from
standings, benchmarks and reports. The SQLite file retains the original
record with a deletion timestamp. The password is not stored in SQLite or the
recording. To clear it after stopping the receiver, run
`Remove-Item Env:F1TT_DELETE_PASSWORD -ErrorAction SilentlyContinue`.

Sector benchmarks use eligible valid official laps on the same track. When
track information is unavailable, compare sectors only within that game
session. Ties for the fastest split are purple and labeled **Event best**.
