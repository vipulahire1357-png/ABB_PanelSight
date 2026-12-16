# Backup and recovery

Backups contain sensitive database and evidence contents. Use approved encrypted storage, restricted access, retention and an independent recovery location. Draft storage is transient and is excluded from the permanent-evidence backup. Preserve drafts separately if operational policy requires them.

## Create a snapshot

Stop all application writers and confirm the configured database and evidence directory are the intended originals. The command requires a new destination outside the protected storage. The `--quiesced` flag acknowledges that writers have stopped.

```powershell
.\.venv\Scripts\python.exe manage.py audit_evidence
.\.venv\Scripts\python.exe manage.py backup_panelsight --destination 'E:\ApprovedBackups\PanelSight-001' --quiesced
.\.venv\Scripts\python.exe manage.py restore_panelsight --source 'E:\ApprovedBackups\PanelSight-001'
```

For a database awaiting the Phase 7 migration, use `python -m validation.audit_snapshot` for a read-only audit of a migrated temporary copy. Take the backup before applying migrations. The backup uses SQLite's backup API, checks SQLite integrity, copies evidence and verifies SHA-256 hashes in the manifest. An interrupted backup may leave an incomplete directory. Preserve it for investigation and use a new destination for the next attempt.

## Restore to an isolated location

```powershell
.\.venv\Scripts\python.exe manage.py restore_panelsight --source 'E:\ApprovedBackups\PanelSight-001' --destination 'E:\Recovery\PanelSight-001'
```

The destination must not exist. Restore verifies the source and copies into a new directory containing `database.sqlite3`, `evidence` and the manifest. It never replaces the live database or evidence. Use an isolated environment pointed at the restored paths to run the evidence audit and inspect representative records. Have the responsible owner approve any production cutover. Preserve the previous storage and stop writers before changing configuration.

Synthetic tests verified successful restore, refusal to overwrite and detection of modified backup files. Perform an actual recovery exercise with approved populated data before release.
