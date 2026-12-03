"""Local provisional daily snapshot using existing read-only source clients."""
from __future__ import annotations
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from pathlib import Path
import pandas as pd
from influxdb_client import InfluxDBClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
sys.path.insert(0, str(ROOT / 'scripts'))
from fetch_scada_1min import _required_influx_settings
import pipeline_lib as lib

NOW = pd.Timestamp.now(tz='Europe/Amsterdam')
DAY = NOW.date()
START = NOW.normalize().tz_convert('UTC')
STOP = NOW.floor('15min').tz_convert('UTC')
OUT = ROOT / 'data/intraday' / str(DAY) / NOW.strftime('%H%M%S')
OUT.mkdir(parents=True, exist_ok=True)
SIGNALS = ['P', 'PavaVWind', 'AbstMaxP', 'PSet1', 'Vwind']

def scada():
    settings = _required_influx_settings()
    filt = ' or '.join('r._measurement == '+json.dumps(n) for n in SIGNALS)
    query = f'''from(bucket: {json.dumps(settings['bucket'])})
 |> range(start: time(v: "{START.isoformat()}"), stop: time(v: "{STOP.isoformat()}"))
 |> filter(fn: (r) => {filt})
 |> filter(fn: (r) => r._field == "value")
 |> aggregateWindow(every: 15m, fn: mean, createEmpty: false, timeSrc: "_start")
 |> keep(columns: ["_time", "_measurement", "_value"])
'''
    with InfluxDBClient(url=settings['url'],token=settings['token'],org=settings['org'],timeout=(10000,90000)) as client:
        rows=[{'timestamp_utc':r.get_time(),'signal':r.get_measurement(),'value':r.get_value()} for t in client.query_api().query(query) for r in t.records]
        frame=pd.DataFrame(rows)
        if frame.empty:
            raise ValueError('No SCADA data')
        wide=frame.pivot(index='timestamp_utc',columns='signal',values='value').reset_index()
        count_query=query.replace('fn: mean','fn: count')
        counts=[{'timestamp_utc':r.get_time(),'signal':r.get_measurement(),'value':r.get_value()} for t in client.query_api().query(count_query) for r in t.records]
        count_frame=pd.DataFrame(counts).pivot(index='timestamp_utc',columns='signal',values='value').add_suffix('_sample_count').reset_index()
        return wide.merge(count_frame,on='timestamp_utc',how='outer',validate='one_to_one')

def main():
    start_day,end_day=str(DAY),str(DAY+timedelta(days=1))
    jobs={
        'scada':scada,
        'nominations':lambda:lib.fetch_edmij_nominations_utc_15min(start_day,end_day),
        'delivered':lambda:lib.fetch_eview_delivered_utc_15min(start_day,end_day),
        'day_ahead':lambda:lib.fetch_entsoe_day_ahead_prices_utc_15min('NL',START,STOP),
        'imbalance':lambda:lib.fetch_entsoe_imbalance_prices_utc_15min('NL',START,STOP),
    }
    metadata={'provisional':True,'requested_at_local':NOW.isoformat(),'day':str(DAY),'interval_start_utc':START.isoformat(),'interval_end_exclusive_utc':STOP.isoformat(),'sources':{}}
    timeline=lib.utc_15min_timeline(START,STOP)
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures={executor.submit(fn):name for name,fn in jobs.items()}
        for future in as_completed(futures):
            name=futures[future]
            try:
                frame=future.result()
                frame['timestamp_utc']=pd.to_datetime(frame.timestamp_utc,utc=True)
                frame.to_parquet(OUT/f'{name}_source.parquet',index=False)
                frame=frame.loc[(frame.timestamp_utc>=START)&(frame.timestamp_utc<STOP)].copy()
                if frame.timestamp_utc.duplicated().any():
                    raise ValueError('Duplicate source timestamps')
                metadata['sources'][name]={'status':'retrieved','rows':len(frame),'columns':list(frame.columns),'non_null':{c:int(frame[c].notna().sum()) for c in frame.columns if c!='timestamp_utc'}}
                timeline=timeline.merge(frame,on='timestamp_utc',how='left',validate='one_to_one')
                print(name+': '+json.dumps(metadata['sources'][name]),flush=True)
            except Exception as exc:
                metadata['sources'][name]={'status':'failed','error_type':type(exc).__name__}
                print(name+': unavailable ('+type(exc).__name__+')',flush=True)
            (OUT/'metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
            timeline.to_parquet(OUT/'intraday_provisional.parquet',index=False)
    timeline['timestamp_local']=timeline.timestamp_utc.dt.tz_convert('Europe/Amsterdam')
    if all(c in timeline for c in SIGNALS):
        valid=timeline[SIGNALS].notna().all(axis=1)
        # Same frozen-signal criterion used by the normal dashboard pipeline.
        same=timeline[['P','PavaVWind','AbstMaxP','Vwind']].diff().abs().le(.001).all(axis=1)
        groups=(~same).cumsum()
        frozen=groups.map(groups.value_counts()).ge(4)
        valid &= ~frozen
        timeline['scada_valid']=valid
        timeline['scada_frozen_signal']=frozen
        cap=timeline[['AbstMaxP','PSet1']].min(axis=1)
        for key,values in {
            'actual_energy_mwh':timeline.P*.00025,
            'wind_potential_energy_mwh':timeline.PavaVWind*.00025,
            'technical_loss_mwh':(timeline.PavaVWind-timeline.AbstMaxP).clip(lower=0)*.00025,
            'dispatch_loss_mwh':(timeline.AbstMaxP-cap).clip(lower=0)*.00025,
            'underperformance_loss_mwh':(cap-timeline.P).clip(lower=0)*.00025,
            'total_loss_mwh':(timeline.PavaVWind-timeline.P).clip(lower=0)*.00025,
        }.items():
            timeline[key]=values.where(valid)
        if 'epex_eur_per_mwh' in timeline:
            timeline['loss_at_day_ahead_eur']=timeline.total_loss_mwh*timeline.epex_eur_per_mwh
        # Nomination is held fixed in this counterfactual; settlement prices remain provisional.
        needed=['nominated_volume_mwh','delivered_volume_mwh','imbalance_long_eur_per_mwh','imbalance_short_eur_per_mwh']
        if all(c in timeline for c in needed):
            n=timeline.nominated_volume_mwh
            actual=timeline.delivered_volume_mwh
            potential=actual+timeline.total_loss_mwh
            def settlement(volume):
                delta=volume-n
                return delta.clip(lower=0)*timeline.imbalance_long_eur_per_mwh+delta.clip(upper=0)*timeline.imbalance_short_eur_per_mwh
            timeline['counterfactual_imbalance_delta_eur']=settlement(potential)-settlement(actual)
        metadata['scada_summary']={'valid_quarters':int(valid.sum()),'expected_elapsed_quarters':len(timeline),'frozen_quarters':int(frozen.sum())}
        for c in ['actual_energy_mwh','wind_potential_energy_mwh','technical_loss_mwh','dispatch_loss_mwh','underperformance_loss_mwh','total_loss_mwh','loss_at_day_ahead_eur','counterfactual_imbalance_delta_eur']:
            if c in timeline:
                metadata['scada_summary'][c]={'sum':None if not timeline[c].notna().any() else float(timeline[c].sum(min_count=1)),'covered_quarters':int(timeline[c].notna().sum())}
        if 'delivered_volume_mwh' in timeline:
            suspicious=timeline.delivered_volume_mwh.abs().le(.000001)&timeline.actual_energy_mwh.gt(.05)
            groups=(suspicious!=suspicious.shift()).cumsum()
            long_zero=suspicious & groups.map(groups.value_counts()).ge(4)
            timeline['meter_zero_vs_scada_warning']=long_zero
            metadata['meter_quality']={'suspect_zero_quarters_while_scada_producing':int(long_zero.sum()),'settlement_use':'provisional; inspect meter coverage before use'}
            if long_zero.any():
                first=timeline.loc[long_zero,'timestamp_utc'].min()
                metadata['meter_quality']['suspect_from_utc']=first.isoformat()
                # A sustained unexplained zero tail is not treated as measured zero delivery.
                timeline['delivered_volume_usable_mwh']=timeline.delivered_volume_mwh.where(timeline.timestamp_utc<first)
                metadata['meter_quality']['usable_prefix_quarters']=int(timeline.delivered_volume_usable_mwh.notna().sum())
                if 'counterfactual_imbalance_delta_eur' in timeline:
                    timeline.loc[timeline.timestamp_utc>=first,'counterfactual_imbalance_delta_eur']=float('nan')
    timeline.to_parquet(OUT/'intraday_provisional.parquet',index=False)
    timeline.to_csv(OUT/'intraday_provisional.csv',index=False)
    (OUT/'metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    print('OUTPUT:',str(OUT),flush=True)
    print(json.dumps(metadata,indent=2),flush=True)

if __name__=='__main__':
    main()
