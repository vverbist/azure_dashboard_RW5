"""Read-only SCADA investigation; local evidence only, no uploads or controls."""
import json
import sys
from pathlib import Path
from datetime import datetime, timezone
import pandas as pd
from influxdb_client import InfluxDBClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'scripts'))
from fetch_scada_1min import _required_influx_settings

OUT = ROOT / 'data/analysis/stoppage_2026-11-27'
OUT.mkdir(parents=True, exist_ok=True)
settings = _required_influx_settings()
mode = sys.argv[1] if len(sys.argv) > 1 else 'discover'
try:
    with InfluxDBClient(url=settings['url'], token=settings['token'], org=settings['org'], timeout=(10000, 60000)) as client:
        print('Connection:', client.health().status, flush=True)
        if mode == 'discover':
            query = f'''import "influxdata/influxdb/schema"
schema.measurements(bucket: {json.dumps(settings['bucket'])}, start: 2026-11-26T00:00:00Z, stop: now())'''
            names = [r.get_value() for t in client.query_api().query(query) for r in t.records]
            (OUT / 'measurements.json').write_text(json.dumps(names, indent=2), encoding='utf-8')
            print(json.dumps(names), flush=True)
        elif mode == 'inventory':
            inventory = {}
            try:
                inventory['buckets'] = [{'name': b.name, 'retention_seconds': [r.every_seconds for r in b.retention_rules or []]} for b in client.buckets_api().find_buckets().buckets]
            except Exception as exc:
                inventory['buckets_error'] = type(exc).__name__
            for name, expression in {
                'field_keys': f'schema.fieldKeys(bucket: {json.dumps(settings["bucket"])}, start: 2026-11-26T00:00:00Z, stop: now())',
                'tag_keys': f'schema.tagKeys(bucket: {json.dumps(settings["bucket"])}, start: 2026-11-26T00:00:00Z, stop: now())',
            }.items():
                try:
                    inventory[name] = [r.get_value() for t in client.query_api().query('import "influxdata/influxdb/schema"\n' + expression) for r in t.records]
                except Exception as exc:
                    inventory[name + '_error'] = type(exc).__name__
            (OUT/'expanded_inventory.json').write_text(json.dumps(inventory, indent=2), encoding='utf-8')
            print(json.dumps(inventory), flush=True)
        elif mode == 'status_full':
            query = f'''from(bucket: {json.dumps(settings['bucket'])})
 |> range(start: 2026-11-25T23:00:00Z, stop: 2026-11-27T11:15:00Z)
 |> filter(fn: (r) => r._measurement == "St")
 |> keep(columns: ["_time", "_field", "_value"])
'''
            rows = [{'timestamp_utc': r.get_time(), 'field': r.get_field(), 'value': r.get_value()} for t in client.query_api().query(query) for r in t.records]
            frame = pd.DataFrame(rows)
            frame.to_parquet(OUT/'status_raw_full.parquet', index=False)
            frame['second'] = pd.to_datetime(frame.timestamp_utc).dt.floor('s')
            wide = frame.pivot_table(index='second', columns='field', values='value', aggfunc='last')
            wide.index = wide.index.tz_convert('Europe/Amsterdam')
            changes = wide.loc[wide.ne(wide.shift()).any(axis=1)]
            changes.to_csv(OUT/'status_full_changes_local.csv')
            print('Raw rows:',len(frame),'Seconds:',len(wide),'Missing fields:',int(wide.isna().sum().sum()),flush=True)
            print('Main statuses:',sorted(wide['St[0]'].dropna().unique().tolist()),flush=True)
            print('Warning flag counts:',wide['St[5]'].value_counts().to_dict(),flush=True)
            print(changes.to_string(), flush=True)
        elif mode == 'events':
            query = f'''from(bucket: {json.dumps(settings['bucket'])})
 |> range(start: 2026-11-27T07:38:00Z, stop: 2026-11-27T11:00:00Z)
 |> filter(fn: (r) => r._measurement == "St")
 |> filter(fn: (r) => r._time < 2026-11-27T07:43:00Z or (r._time >= 2026-11-27T09:41:00Z and r._time < 2026-11-27T09:44:00Z) or r._time >= 2026-11-27T10:44:00Z)
 |> keep(columns: ["_time", "_measurement", "_field", "_value"])
'''
            rows = [{'timestamp_utc': r.get_time(), 'field': r.get_field(), 'value': r.get_value()} for t in client.query_api().query(query) for r in t.records]
            frame = pd.DataFrame(rows)
            frame.to_parquet(OUT / 'status_raw_transition_windows.parquet', index=False)
            frame['second'] = pd.to_datetime(frame.timestamp_utc).dt.floor('s')
            wide = frame.pivot_table(index='second', columns='field', values='value', aggfunc='last')
            wide.index = wide.index.tz_convert('Europe/Amsterdam')
            changes = wide.loc[wide.ne(wide.shift()).any(axis=1)]
            changes.to_csv(OUT / 'status_changes_local.csv')
            print(changes.to_string(), flush=True)
        else:
            names = json.loads((OUT / 'selected.json').read_text())
            filt = ' or '.join('r._measurement == ' + json.dumps(n) for n in names)
            query = f'''from(bucket: {json.dumps(settings['bucket'])})
 |> range(start: 2026-11-25T23:00:00Z, stop: now())
 |> filter(fn: (r) => {filt})
 |> aggregateWindow(every: 1m, fn: {'mean' if mode == 'mean' else 'last'}, createEmpty: false, timeSrc: "_start")
 |> keep(columns: ["_time", "_measurement", "_field", "_value"])
'''
            rows = [{'timestamp_utc': r.get_time(), 'signal': r.get_measurement(), 'field': r.get_field(), 'value': r.get_value()} for t in client.query_api().query(query) for r in t.records]
            frame = pd.DataFrame(rows)
            frame.to_parquet(OUT / f'signals_1min_{"mean" if mode == "mean" else "last"}.parquet', index=False)
            print('Rows:', len(frame), 'Signals:', frame.signal.unique().tolist(), flush=True)
            print(frame.groupby(['signal','field']).agg(count=('value','count'), first=('timestamp_utc','min'), last=('timestamp_utc','max')).to_string(), flush=True)
except Exception as exc:
    print('SCADA query failed:', type(exc).__name__, flush=True)
    sys.exit(1)
