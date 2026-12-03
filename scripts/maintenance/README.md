# Dated maintenance commands

These commands repair canonical production data. They are separate from
read-only investigations in `studies/` and normal scheduled jobs in `pipeline/`.

## EPEX repair for 21 November 2026

`repair_epex_20261121.py` validates saved source responses under
`data/custom/epex_2026-11-21_*.txt` and previews the repair locally by default.
With `--apply`, it patches that day's prices, rebuilds the affected monthly/YTD
exports, and uploads the repaired artifacts to Azure. It records backups and
verification under `data/audit/epex_20261121/`.

Inspect the command's options without performing a repair:

```powershell
uv run python scripts/maintenance/repair_epex_20261121.py --help
```

This is a historical repair, not a routine update command.
