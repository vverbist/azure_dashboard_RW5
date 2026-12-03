"""Create a readable report for a completed provisional intraday snapshot."""
import json
import sys
from pathlib import Path
import pandas as pd

p=Path(sys.argv[1]).resolve()
d=pd.read_parquet(p/'intraday_provisional.parquet')
m=json.loads((p/'metadata.json').read_text())
summary=m['scada_summary']
def amount(key): return summary[key]['sum']
end=pd.Timestamp(m['interval_end_exclusive_utc']).tz_convert('Europe/Amsterdam')
minutes=d.timestamp_local.dt.hour*60+d.timestamp_local.dt.minute
event=d.loc[minutes.ge(510)&minutes.lt(720)]
event_mwh=event.technical_loss_mwh.sum()
event_eur=(event.technical_loss_mwh*event.epex_eur_per_mwh).sum()
technical_eur=(d.technical_loss_mwh*d.epex_eur_per_mwh).sum()
assert len(d)==61 and d.timestamp_utc.is_unique
assert all(d[c].notna().all() for c in ['P','PavaVWind','AbstMaxP','PSet1','Vwind','epex_eur_per_mwh'])
assert not d.scada_frozen_signal.any()
assert d.delivered_volume_usable_mwh.notna().sum()==9
metrics=[('Actual turbine generation',f'{amount("actual_energy_mwh"):.2f} MWh'),('Wind-potential energy',f'{amount("wind_potential_energy_mwh"):.2f} MWh'),('Technical loss',f'{amount("technical_loss_mwh"):.2f} MWh'),('External-setpoint curtailment loss',f'{amount("dispatch_loss_mwh"):.2f} MWh'),('Other positive below-cap deviations',f'{amount("underperformance_loss_mwh"):.2f} MWh'),('Net potential minus actual',f'{amount("wind_potential_energy_mwh")-amount("actual_energy_mwh"):.2f} MWh'),('Technical loss at day-ahead prices',f'&euro;{technical_eur:,.0f}')]
metric_table=''.join(f'<tr><td>{name}</td><td>{value}</td></tr>' for name,value in metrics)
cols=['timestamp_local','actual_energy_mwh','wind_potential_energy_mwh','technical_loss_mwh','dispatch_loss_mwh','underperformance_loss_mwh','delivered_volume_mwh','delivered_volume_usable_mwh','nominated_volume_mwh','epex_eur_per_mwh']
table=d[cols].copy()
table.timestamp_local=table.timestamp_local.dt.strftime('%H:%M')
table.columns=['Interval start CET','SCADA actual MWh','Wind potential MWh','Technical loss MWh','Curtailment MWh','Below-cap deviation MWh','Meter API MWh (raw)','Meter usable MWh','Nomination MWh','Day-ahead EUR/MWh']
body=f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>RW5 provisional update - {m['day']}</title><style>body{{font:17px/1.55 Arial,sans-serif;max-width:1200px;margin:40px auto;color:#16334b;padding:0 20px}}h1,h2{{line-height:1.2}}.lead{{background:#eaf4f5;padding:20px;border-left:5px solid #087e8b}}.note{{background:#fff0db;padding:18px}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{padding:8px;border-bottom:1px solid #dde4ea;text-align:right}}td:first-child,th:first-child{{text-align:left}}.scroll{{overflow-x:auto}}a{{color:#087e8b}}</style></head><body>
<h1>RW5 provisional daily update</h1><p>{m['day']}, 00:00-{end.strftime('%H:%M')} Amsterdam time. Requested at {pd.Timestamp(m['requested_at_local']).strftime('%H:%M:%S')} CET. All 61 completed quarter-hours have SCADA and day-ahead prices.</p>
<p class="lead"><b>Morning stoppage: approximately {event_mwh:.2f} MWh technical loss, equivalent to &euro;{event_eur:,.0f} at the affected quarter-hours' day-ahead prices.</b> The calculation uses 08:30-12:00 quarters that overlap the 08:40-11:59 outage and restart. Estimated full-window technical loss is {amount('technical_loss_mwh'):.2f} MWh. The small difference is approximately 0.008 MWh outside those quarters.</p>
<table>{metric_table}</table>
<p>Other positive below-cap deviations include normal control lag and measurement differences and are not assigned to the maintenance event. Positive-only loss components do not necessarily equal the net energy gap because overproduction and signal-order deviations can offset them. The estimate uses quarter-hour averages; the earlier one-minute event estimate of approximately 9.3 MWh is consistent with it.</p>
<h2>Source coverage and current limitations</h2><ul><li><b>SCADA:</b> all 61 elapsed quarters through {end.strftime('%H:%M')} CET. No missing signal means and no frozen quarters. Source counts are 896-900 samples per signal per quarter, consistent with nearly one-second logging. Small missing sample gaps are not reconstructed.</li><li><b>EDMIJ nominations:</b> available for all elapsed quarters; {d.nominated_volume_mwh.sum():.2f} MWh nominated.</li><li><b>E-View metering:</b> API returns numerical entries throughout, but all values from 02:15 onward are zero. SCADA confirms substantial production in many of those quarters. The raw response is retained, with a separate usable-meter column limited to the nine quarters before 02:15. Raw non-null coverage must not be mistaken for valid meter coverage.</li><li><b>Day-ahead prices:</b> available for all elapsed quarters; used only as an energy-value benchmark.</li><li><b>Imbalance prices:</b> today's request returned no matching data through the existing source client (RuntimeError). No settlement-loss estimate is presented.</li></ul>
<p class="note"><b>The &euro;{event_eur:,.0f} figure is a day-ahead value benchmark, not a confirmed cash or settlement loss.</b> Actual cash impact depends on metered delivery, nominations, imbalance settlement prices and contract adjustments. The existing nominations were held fixed. Contract fees and certificates are not included. No forward estimate for the rest of today is made.</p>
<h2>Method and provisional status</h2><p>SCADA actual and potential energy = quarter-hour mean kW multiplied by 0.25 / 1000. Technical loss = max(PavaVWind - AbstMaxP, 0) multiplied by 0.25 / 1000. External curtailment is the reduction from AbstMaxP to min(AbstMaxP, PSet1). Quarter-hours are timestamped at their start. Only completed quarters at request time are included; the current partial quarter is excluded. The snapshot is saved under data/intraday as provisional, outside completed-day canonical partitions. Meter/source responses may be revised in the normal completed-day update.</p>
<h2>Quarter-hour evidence</h2><div class="scroll">{table.to_html(index=False,na_rep='Unavailable',float_format=lambda x:f'{x:,.4f}',border=0)}</div>
<p><a href="intraday_provisional.csv">Download provisional CSV</a> | <a href="intraday_provisional.parquet">Download provisional Parquet</a> | <a href="metadata.json">Coverage and retrieval details</a></p></body></html>'''
(p/'report.html').write_text(body,encoding='utf-8')
print('Verified and wrote',p/'report.html')
print('Outage technical MWh:',event_mwh,'day-ahead EUR:',event_eur)
