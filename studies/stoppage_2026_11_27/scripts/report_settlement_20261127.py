"""Render and verify the local downtime settlement calculation."""
from pathlib import Path
import json
import pandas as pd

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'data/analysis/stoppage_2026-11-27/settlement_2026-11-30'
d=pd.read_parquet(OUT/'downtime_settlement.parquet')
s=json.loads((OUT/'summary.json').read_text())
a=s['sums']
assert len(d)==14 and d.timestamp_utc.is_unique
assert (d.timestamp_utc.diff().dropna()==pd.Timedelta(minutes=15)).all()
assert abs(a['da_revenue_eur']+a['imbalance_revenue_eur']-a['total_net_market_revenue_eur'])<1e-8
assert abs(a['no_stoppage_total_revenue_eur']-a['total_net_market_revenue_eur']-a['estimated_revenue_loss_eur'])<1e-8
assert abs(a['imbalance_short_revenue_eur']+a['imbalance_long_revenue_eur']-a['imbalance_revenue_eur'])<1e-8
assert d.loc[(d.timestamp_local.dt.hour*60+d.timestamp_local.dt.minute).between(525,690),'delivered_volume_mwh'].eq(0).all()
def euro(x):return f'&euro;{x:,.2f}'
rows=''.join(f'<tr><td>{label}</td><td>{euro(a[actual])}</td><td>{euro(a[potential])}</td></tr>' for label,actual,potential in [('Day-ahead revenue','da_revenue_eur','da_revenue_eur'),('Imbalance revenue / cost','imbalance_revenue_eur','no_stoppage_imbalance_revenue_eur'),('Combined market revenue','total_net_market_revenue_eur','no_stoppage_total_revenue_eur')])
core=s['fully_stopped_quarters_0845_1145']
table=d[['timestamp_local','nominated_volume_mwh','delivered_volume_mwh','epex_eur_per_mwh','imbalance_long_eur_per_mwh','imbalance_short_eur_per_mwh','da_revenue_eur','imbalance_revenue_eur','total_net_market_revenue_eur','estimated_event_loss_mwh','estimated_revenue_loss_eur']].copy()
table.timestamp_local=table.timestamp_local.dt.strftime('%H:%M')
table.columns=['Quarter start CET','Nomination MWh','Delivery MWh','DA EUR/MWh','Long EUR/MWh','Short EUR/MWh','DA EUR','Imbalance EUR','Combined EUR','Event loss MWh (estimated)','Foregone revenue EUR (estimated)']
report=f'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>RW5 downtime settlement - 27 November 2026</title><style>body{{font:17px/1.55 Arial,sans-serif;max-width:1200px;margin:40px auto;padding:0 20px;color:#15304a}}h1,h2{{line-height:1.2}}table{{border-collapse:collapse;width:100%;font-size:15px}}td,th{{padding:9px;border-bottom:1px solid #dae3e8;text-align:right}}td:first-child,th:first-child{{text-align:left}}.lead{{padding:20px;background:#edf6f6;border-left:5px solid #087e8b}}.note{{padding:18px;background:#fff0db}}.scroll{{overflow-x:auto}}a{{color:#087e8b}}</style></head><body>
<h1>RW5 downtime: actual settlement and estimated revenue loss</h1><p>Event: 27 November 2026, approximately 08:40:16-11:59:21 CET. Market inputs refreshed on 30 November 2026 at {pd.Timestamp(s['retrieved_at']).strftime('%H:%M')} CET.</p>
<p class="lead"><b>Estimated foregone revenue: {euro(a['estimated_revenue_loss_eur'])}.</b> For the 14 settlement quarters overlapping the outage, the actual imbalance result was {euro(a['imbalance_revenue_eur'])}; adding day-ahead revenue of {euro(a['da_revenue_eur'])} leaves {euro(a['total_net_market_revenue_eur'])} combined market revenue.</p>
<h2>Settlement comparison: 08:30-12:00 CET</h2><table><tr><th>Component</th><th>Actual refreshed meter + prices</th><th>Estimated without stoppage</th></tr>{rows}</table>
<p>Short-side settlement cost: {euro(a['imbalance_short_revenue_eur'])}; long-side settlement revenue: {euro(a['imbalance_long_revenue_eur'])}. Nominated energy: {a['nominated_volume_mwh']:.6f} MWh. Metered delivered energy: {a['delivered_volume_mwh']:.6f} MWh. Estimated event lost generation: {a['estimated_event_loss_mwh']:.3f} MWh.</p>
<p class="note"><b>The positive actual net revenue is not evidence that the stoppage was profitable.</b> Estimated no-stoppage combined revenue is {euro(a['no_stoppage_total_revenue_eur'])}, versus {euro(a['total_net_market_revenue_eur'])} recorded, giving {euro(a['estimated_revenue_loss_eur'])} foregone revenue. The DA position was held fixed in both cases, so DA revenue cancels in the difference. The earlier approximately EUR 3,340 figure valued missing energy at DA prices; this estimate instead uses actual long/short imbalance prices and the existing nomination.</p>
<h2>Boundary quarters and fully stopped period</h2><p>Settlement is calculated in 15-minute quarters, so the main comparison covers 08:30-12:00. The first quarter contains production before the stop, and the final quarter contains the start of generation during restart. The full 08:30-08:45 quarter contributes {euro(float(d.iloc[0].total_net_market_revenue_eur))} to actual combined revenue. Actual settlement cannot be assigned precisely to seconds inside these quarters using quarter-hour meter readings.</p>
<p>As a boundary-free check, the twelve fully stopped quarters from <b>08:45-11:45 CET</b> have zero metered delivery: DA revenue {euro(core['da_revenue_eur'])}, imbalance result {euro(core['imbalance_revenue_eur'])}, combined market revenue {euro(core['total_net_market_revenue_eur'])}. This shorter window excludes the two partially affected quarters and is not the whole event.</p>
<h2>Calculation and limitations</h2><ul><li>Actual imbalance result in each quarter = max(delivery - nomination, 0) x long price + min(delivery - nomination, 0) x short price. Short and long prices were applied separately, including dual-priced quarters; no forward filling was applied to the downloaded imbalance prices.</li><li>DA revenue = nominated MWh x DA EUR/MWh. Combined market revenue = DA revenue + imbalance result.</li><li>No-stoppage delivery estimate = actual metered delivery + estimated event lost energy. The nomination and market prices stay fixed. The estimated event loss integrates positive SCADA PavaVWind - P over the physical downtime, using one-minute means and prorated boundary minutes. This is a production counterfactual, not measured delivery.</li><li>All required meter, nomination and price entries are present for all 14 quarters. E-View now reports generation in the adjacent operating periods and zeros during the full stopped quarters, consistent with SCADA. Source feeds may still be revised.</li><li>Combined revenue is net of the imbalance settlement only. Supplier/aggregator charges, certificates, taxes, compensation, and repair or maintenance costs are excluded.</li><li>The model assumes this one turbine's nominations and metering settle at the published national long/short prices. An actual aggregator invoice may differ because of contract terms or portfolio netting.</li></ul>
<h2>Quarter-hour evidence</h2><div class="scroll">{table.to_html(index=False,border=0,float_format=lambda x:f'{x:,.4f}')}</div>
<p><a href="downtime_settlement.csv">Calculation CSV</a> | <a href="downtime_settlement.parquet">Calculation Parquet</a> | <a href="summary.json">Summary</a> | <a href="retrieval.json">Source coverage</a></p></body></html>'''
(OUT/'report.html').write_text(report,encoding='utf-8')
print('Verified interval coverage, metering consistency and settlement arithmetic.')
print(OUT/'report.html')
