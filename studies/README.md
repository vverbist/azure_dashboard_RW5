# Standalone studies and incident investigations

| Folder | Contents |
| --- | --- |
| [`wind_direction/`](wind_direction/README.md) | Directional nomination error, wind measurements, wake research, and report |
| [`curtailment_delay/`](curtailment_delay/README.md) | Earlier curtailment setpoints and zero-nomination analysis |
| [`stoppage_2026_11_27/`](stoppage_2026_11_27/README.md) | SCADA investigation, provisional event report, and subsequent settlement analysis |

Each study documents its entry points and local data locations. The dashboard
and production pipeline do not import these studies. Reusable fetchers remain
in `scripts/`; commands that repair or publish canonical production data belong
in `pipeline/` or `scripts/maintenance/`.

Existing local caches and outputs retain their paths. Do not copy credentials
into a study; retrieval helpers use the project-root `.env`.
