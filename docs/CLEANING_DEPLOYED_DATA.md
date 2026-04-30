# Cleaning stale data on a deployed container

If the deployed app shows phantom records — e.g. `"UUID 1000 already exists"` for an instrument you never added in production — it almost certainly means the host volume mounted at `/app/data` still has rows from earlier testing or a prior deployment.

The Docker image is built clean (the `.dockerignore` excludes `data/`, `config/`, `static/uploads/`, and `google_ServiceAccount/`), so stale rows can only arrive via the deployment's persistent volume.

## How to confirm

1. Check the container's startup logs. After the v1.0.6+ refactor, every boot prints lines like:
   ```
   [Data] instruments.csv (/app/data/instruments.csv): 47 rows
   [Data] checkout_history.csv (/app/data/checkout_history.csv): 12 rows
   ```
   If you expected zero and see non-zero, the volume has stale data.

## How to clean (TrueNAS SCALE)

1. **Stop the app** in TrueNAS Apps.
2. **Locate the host data path** for the volume mounted at `/app/data` (Apps → Instrument-Asset-Tracking → Edit → Storage). It looks like `/mnt/<pool>/ix-applications/.../data`.
3. **Back up first:**
   ```
   cp -r /mnt/<pool>/.../data /mnt/<pool>/.../data.backup-$(date +%Y%m%d)
   ```
4. **Inspect and edit** the offending CSVs. Either:
   - Delete only the bad rows with an editor, keeping the header intact, or
   - Truncate the whole file and rewrite the header. Example for `instruments.csv`:
     ```
     head -n1 instruments.csv > instruments.header
     mv instruments.header instruments.csv
     ```
5. **Restart the app** in TrueNAS Apps.
6. **Verify** the next startup logs show the new row counts (e.g. `0 rows` after a full wipe).

## Files that hold persistent state

| File                              | Purpose                                       |
|-----------------------------------|-----------------------------------------------|
| `instruments.csv`                 | All registered instruments                    |
| `checkout_history.csv`            | Every checkout/check-in event                 |
| `checkout_requests.csv`           | Processed checkout-request decisions          |
| `renewal_requests.csv`            | Processed renewal-request decisions           |
| `return_reminders.csv`            | Reminder dedup state                          |
| `users.csv`                       | Admin/staff accounts                          |
| `signup_codes.csv`                | Active sign-up codes                          |
| `password_reset_tokens.csv`       | Active password-reset tokens                  |

## What about images?

Image files live under the volume mounted at `/app/static/uploads`. If you wipe `instruments.csv`, the orphaned image files won't be served (the app finds nothing referencing them) but they will still consume disk. Clean them up with:
```
rm /mnt/<pool>/.../static/uploads/*
```

## What about Google Sheets?

If Google Sheets backups are enabled (`GOOGLE_SHEETS_ENABLED = True`), local writes are pushed outbound to your spreadsheet. **Wiping local CSVs does not wipe the sheet.** If your sheet also has stale rows, clean it directly in Google Sheets — the next inbound restore (if you ever click "Restore from Google Sheets") would otherwise re-introduce them.

The default deployment has Sheets disabled (boot logs show `Google Sheets Enabled: False`), so this only matters once you enable it.
