"""Refresh settlement inputs and value the 27 November stoppage locally."""
import json
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import pandas as pd

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'pipeline'))
import pipeline_lib as lib
from config import ENTSOE_TOKEN
from entsoe import EntsoePandasClient

OUT=ROOT/'data/analysis/stoppage_2026-11-27/settlement_2026-11-30'
OUT.mkdir(parents=True,exist_ok=True)
START=pd.Timestamp('2026-11-27',tz='Europe/Amsterdam').tz_convert('UTC')
END=START+pd.Timedelta(days=1)

def imbalance():
    raw=EntsoePandasClient(api_key=ENTSOE_TOKEN,timeout=60).query_imbalance_prices('NL',start=START,end=END,psr_type=None)
    raw.index=pd.to_datetime(raw.index,utc=True)
    if not isinstance(raw,pd.DataFrame):
        raise ValueError('Expected separate long and short settlement prices')
    return raw.rename(columns={'Long':'imbalance_long_eur_per_mwh','Short':'imbalance_short_eur_per_mwh'}).rename_axis('timestamp_utc').reset_index()

def main():
    jobs={
        'imbalance':imbalance,
        'day_ahead':lambda:lib.fetch_entsoe_day_ahead_prices_utc_15min('NL',START,END),
        'nominations':lambda:lib.fetch_edmij_nominations_utc_15min('2026-11-27','2026-11-28'),
        'delivered':lambda:lib.fetch_eview_delivered_utc_15min('2026-11-27','2026-11-28'),
    }
    data=lib.utc_15min_timeline(START,END)
    status={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending={pool.submit(fn):name for name,fn in jobs.items()}
        for future in as_completed(pending):
            name=pending[future]
            try:
                frame=future.result()
                frame.timestamp_utc=pd.to_datetime(frame.timestamp_utc,utc=True)
                frame.to_parquet(OUT/f'{name}_source.parquet',index=False)
                if frame.timestamp_utc.duplicated().any(): raise ValueError('Duplicate timestamps')
                data=data.merge(frame,on='timestamp_utc',how='left',validate='one_to_one')
                status[name]={'rows':len(frame),'non_null':{c:int(frame[c].notna().sum()) for c in frame if c!='timestamp_utc'}}
                print(name, json.dumps(status[name]),flush=True)
            except Exception as exc:
                status[name]={'error_type':type(exc).__name__}
                print(name,'FAILED',type(exc).__name__,flush=True)
            (OUT/'retrieval.json').write_text(json.dumps(status,indent=2),encoding='utf-8')
    data.to_parquet(OUT/'refreshed_market.parquet',index=False)
    if any('error_type' in s for s in status.values()):
        raise RuntimeError('Incomplete refreshed sources')
    calculate(data)

def calculate(data):
    data['timestamp_local']=data.timestamp_utc.dt.tz_convert('Europe/Amsterdam')
    target=data.loc[(data.timestamp_local>=pd.Timestamp('2026-11-27 08:30',tz='Europe/Amsterdam'))&(data.timestamp_local<pd.Timestamp('2026-11-27 12:00',tz='Europe/Amsterdam'))].copy()
    required=['epex_eur_per_mwh','nominated_volume_mwh','delivered_volume_mwh','imbalance_long_eur_per_mwh','imbalance_short_eur_per_mwh']
    assert len(target)==14 and target[required].notna().all().all(), 'Incomplete outage settlement quarters'
    # One-minute SCADA means already captured while eCatcher was connected.
    raw=pd.read_parquet(OUT.parent/'signals_1min_mean.parquet')
    w=raw.loc[raw.signal.isin(['P','PavaVWind'])].pivot(index='timestamp_utc',columns='signal',values='value')
    w.index=pd.to_datetime(w.index,utc=True)
    stop=pd.Timestamp('2026-11-27 08:40:16',tz='Europe/Amsterdam').tz_convert('UTC')
    restart=pd.Timestamp('2026-11-27 11:59:21',tz='Europe/Amsterdam').tz_convert('UTC')
    seconds=pd.Series([(max(0,(min(t+pd.Timedelta(minutes=1),restart)-max(t,stop)).total_seconds())) for t in w.index],index=w.index)
    loss=(w.PavaVWind-w.P).clip(lower=0)*seconds/3600000
    event=loss.groupby(loss.index.floor('15min')).sum().rename('estimated_event_loss_mwh').reset_index()
    event.columns=['timestamp_utc','estimated_event_loss_mwh']
    target=target.merge(event,on='timestamp_utc',how='left',validate='one_to_one')
    assert target.estimated_event_loss_mwh.notna().all()
    n=target.nominated_volume_mwh
    actual=target.delivered_volume_mwh
    potential=actual+target.estimated_event_loss_mwh
    def revenue(volume):
        difference=volume-n
        return difference.clip(lower=0)*target.imbalance_long_eur_per_mwh+difference.clip(upper=0)*target.imbalance_short_eur_per_mwh
    target['short_volume_mwh']=(n-actual).clip(lower=0)
    target['long_volume_mwh']=(actual-n).clip(lower=0)
    target['da_revenue_eur']=n*target.epex_eur_per_mwh
    target['imbalance_short_revenue_eur']=-target.short_volume_mwh*target.imbalance_short_eur_per_mwh
    target['imbalance_long_revenue_eur']=target.long_volume_mwh*target.imbalance_long_eur_per_mwh
    target['imbalance_revenue_eur']=revenue(actual)
    target['total_net_market_revenue_eur']=target.da_revenue_eur+target.imbalance_revenue_eur
    target['no_stoppage_imbalance_revenue_eur']=revenue(potential)
    target['no_stoppage_total_revenue_eur']=target.da_revenue_eur+target.no_stoppage_imbalance_revenue_eur
    target['estimated_revenue_loss_eur']=target.no_stoppage_total_revenue_eur-target.total_net_market_revenue_eur
    target['event_loss_day_ahead_value_eur']=target.estimated_event_loss_mwh*target.epex_eur_per_mwh
    columns=['nominated_volume_mwh','delivered_volume_mwh','estimated_event_loss_mwh','short_volume_mwh','long_volume_mwh','da_revenue_eur','imbalance_short_revenue_eur','imbalance_long_revenue_eur','imbalance_revenue_eur','total_net_market_revenue_eur','no_stoppage_imbalance_revenue_eur','no_stoppage_total_revenue_eur','estimated_revenue_loss_eur','event_loss_day_ahead_value_eur']
    summary={'settlement_period_local':'2026-11-27 08:30-12:00 CET','physical_downtime_local':'2026-11-27 08:40:16-11:59:21 CET','retrieved_at':pd.Timestamp.now(tz='Europe/Amsterdam').isoformat(),'quarters':len(target),'sums':{c:float(target[c].sum()) for c in columns}}
    core=target.loc[(target.timestamp_local>=pd.Timestamp('2026-11-27 08:45',tz='Europe/Amsterdam'))&(target.timestamp_local<pd.Timestamp('2026-11-27 11:45',tz='Europe/Amsterdam'))]
    summary['fully_stopped_quarters_0845_1145']={c:float(core[c].sum()) for c in columns}
    target.to_parquet(OUT/'downtime_settlement.parquet',index=False)
    target.to_csv(OUT/'downtime_settlement.csv',index=False)
    (OUT/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2),flush=True)
    print(target[['timestamp_local',*required,'estimated_event_loss_mwh','da_revenue_eur','imbalance_revenue_eur','total_net_market_revenue_eur','estimated_revenue_loss_eur']].to_string(index=False),flush=True)

if __name__=='__main__': main()
