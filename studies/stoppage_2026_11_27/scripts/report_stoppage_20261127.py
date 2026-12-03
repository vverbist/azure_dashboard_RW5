"""Render local investigation evidence using the bundled imaging runtime."""
import csv
import html
from pathlib import Path
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'data/analysis/stoppage_2026-11-27'
rows = list(csv.DictReader((OUT / 'means_local.csv').open()))
rows = [r for r in rows if datetime.fromisoformat(r['timestamp_utc']).hour >= 6]
font_path = 'C:/Windows/Fonts/arial.ttf'
def font(size):
    return ImageFont.truetype(font_path, size)
im = Image.new('RGB', (1500, 1050), '#ffffff')
d = ImageDraw.Draw(im)
d.text((100,28), 'RW5 | Morning stoppage | 27 November 2026', font=font(32), fill='#15304a')
d.text((100,76), 'Amsterdam time (CET) | One-minute means; status transitions checked at source resolution', font=font(20), fill='#526173')
left,right=110,1420
start,end=6*60,15*60+12
def x(minute): return left+(minute-start)/(end-start)*(right-left)
def minute(row):
    t=datetime.fromisoformat(row['timestamp_utc'])
    return t.hour*60+t.minute
panels=[(150,365,'Power (MW)',4.2,[('P','Actual','#087e8b',.001),('PavaVWind','Wind potential','#d28b00',.001),('PSet1','External setpoint','#8594a8',.001)]),
        (440,625,'Wind speed (m/s)',14,[('Vwind','Wind speed','#3768ad',1)]),
        (700,885,'Rotor speed (rpm)',14,[('NRotor','Rotor speed','#7959a6',1)])]
for top,bottom,title,maximum,signals in panels:
    d.rectangle((x(520+17/60),top,x(719+22/60),bottom),fill='#fff0db')
    d.text((left,top-32),title,font=font(22),fill='#15304a')
    for n in range(5):
        value=maximum*n/4
        y=bottom-(bottom-top)*n/4
        d.line((left,y,right,y), fill='#dce3eb',width=1)
        d.text((left-60,y-10),f'{value:.1f}',font=font(17),fill='#526173')
    for hour in range(6,16):
        xx=x(hour*60)
        d.line((xx,top,xx,bottom),fill='#edf0f4',width=1)
        if top==700: d.text((xx-24,bottom+12),f'{hour:02d}:00',font=font(18),fill='#526173')
    for key,label,color,scale in signals:
        points=[(x(minute(r)),bottom-float(r[key])*scale/maximum*(bottom-top)) for r in rows]
        d.line(points,fill=color,width=3)
    offset=left+280
    for key,label,color,scale in signals:
        d.line((offset,top-19,offset+26,top-19),fill=color,width=4)
        d.text((offset+35,top-32),label,font=font(19),fill='#526173')
        offset+=240
d.text((110,945),'08:40:17: service flag ON   |   11:46:01: fault 231:157   |   11:59:22: normal status',font=font(22),fill='#15304a')
d.text((110,988),'Shaded period: stoppage and restart. Temperature during stoppage: approximately -1 to 0 C.',font=font(20),fill='#526173')
im.save(OUT / 'stoppage_chart.png')
changes=list(csv.DictReader((OUT/'status_changes_local.csv').open()))
table=''.join('<tr>'+''.join('<td>'+html.escape(r[k])+'</td>' for k in ['second','St[0]','St[1]','St[2]','St[6]'])+'</tr>' for r in changes)
report='''<!doctype html><html><head><meta charset="utf-8"><title>RW5 stoppage investigation - 27 November 2026</title><style>body{font:17px/1.6 Arial,sans-serif;max-width:1100px;margin:40px auto;color:#15304a}img{width:100%}td,th{padding:5px 12px;text-align:left;border-bottom:1px solid #ddd}h1,h2{line-height:1.2}.finding{background:#fff0db;padding:20px}small{color:#526173}</style></head><body>
<h1>RW5 morning stoppage - 27 November 2026</h1>
<p class="finding"><b>Finding: service / maintenance mode is the strongest explanation for the recorded stop. Icing is not confirmed.</b> The service flag is explicitly set during most of the outage. This identifies the operating state; it does not establish why service mode was selected or whether work was performed because of ice.</p>
<img src="stoppage_chart.png" alt="Power, wind and rotor speed during the stoppage">
<h2>Evidence and timeline</h2><ul>
<li>08:00-08:39 CET: actual power averaged 3.026 MW versus 3.018 MW wind potential, with no sustained pre-stop deficit in that window.</li>
<li>08:40:07: status 0:8 appears briefly. At 08:40:17 status becomes 8:0, with service flag 1 and fault flag 0. The rotor stops; blades subsequently show approximately 92 degrees.</li>
<li>08:41 onward: technical available power is zero while external PSet1 remains 4,000 kW. Actual power is slightly negative, consistent with auxiliary consumption.</li>
<li>10:42:57-10:43:04: brief status 1:1; service status 8:0 then returns.</li>
<li>11:46:01: service flag clears and fault 231:157 is recorded with fault flag 1. This occurs over three hours after the initial stop. Its model-specific meaning is unavailable, so it is not decoded here.</li>
<li>11:50:41 onward: fault clears and startup states follow. Generation resumes around 11:59; normal status 0:0 is recorded at 11:59:22.</li>
<li>12:00-15:10: actual power averaged 1.742 MW, closely matching 1.741 MW potential.</li></ul>
<h2>Icing assessment and alternatives</h2><p>The recorded nacelle ambient temperature is roughly -1 to 0 C during the outage. Freezing conditions are compatible with icing but do not prove it. No IceDet, blade-heating, ice-sensor, or grid electrical measurements are present among the turbine measurements discovered for 26-27 November. Missing icing signals cannot establish that no ice existed.</p>
<p>The observed service flag and abrupt transition from power tracking to standstill support a service intervention more strongly than an unobserved icing trip. Adequate wind and the unchanged 4 MW external setpoint make low wind and curtailment through PSet1 poor explanations. Grid interruption cannot be independently excluded without electrical/event logs, but no grid-specific evidence was retrieved.</p>
<h2>Estimated production impact</h2><p>Approximately <b>9.3 MWh</b> of unproduced energy, integrating max(PavaVWind - P, 0) over one-minute means from 08:40 through 11:58 CET (199 minutes). This includes turbine auxiliary consumption and startup. It is a SCADA model-based estimate, not settlement-meter loss. PavaVWind can be affected by turbine control state and wind measurement during standstill; no formal uncertainty bound is available.</p>
<h2>What would settle the underlying cause</h2><p>Obtain the ENERCON service work order / event log for 08:40-12:00 CET and the turbine-specific definitions of 8:0 and 231:157. Ask why service mode was selected and what the 231:157 fault represents. If icing remains suspected, retrieve IceDet and heating history from ENERCON SCADA, where available.</p>
<h2>Status changes at source resolution</h2><small>Columns: Amsterdam time, main status, substatus, fault flag, service flag. Sampling timestamps are converted to seconds for alignment. Values were collected independently by field; they are not an atomic event-log export. Gaps between the three queried transition windows are intentional.</small>
<table><tr><th>Time (CET)</th><th>Main</th><th>Sub</th><th>Fault</th><th>Service</th></tr>'''+table+'''</table>
<h2>Sources and method</h2><p>Read-only InfluxDB queries over the eCatcher connection. Numeric signals: 26 November 00:00 to 27 November approximately 15:12 CET, one-minute means and last samples. Raw status windows: 08:38-08:43, 10:41-10:44 and 11:44-12:00 CET. No missing one-minute numeric cells in the retrieved range; final minute is potentially partial and excluded from the stated post-restart average. No turbine commands, uploads, or dashboard updates.</p>
<p>Supplied ENERCON PDI-OPC datasheet D0141328/18.1-en: pp.14-15 define the seven status array elements, explicitly naming index 6 as service flag; the turbine-specific status message list must be requested from ENERCON. Page 117 defines IceDet. Optional ice-sensor data is described on pp.36-40.</p>
<p>Corroboration only: <a href="https://www.sardegnaambiente.it/documenti/18_357_20150603123814.pdf">ENERCON E-40 operating instructions, section 3.24</a> describe 8:0 as maintenance. This is a different turbine model and is not treated as RW5's definitive codebook.</p>
<p><a href="signals_1min_mean.parquet">One-minute means</a> | <a href="signals_1min_last.parquet">One-minute last samples</a> | <a href="status_raw_transition_windows.parquet">Raw status windows</a> | <a href="status_changes_local.csv">Status changes CSV</a> | <a href="means_local.csv">Today numeric means CSV</a></p></body></html>'''
(OUT/'investigation.html').write_text(report,encoding='utf-8')
print(OUT/'investigation.html')
