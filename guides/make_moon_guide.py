import ephem, math, base64, datetime as dt
from zoneinfo import ZoneInfo
N='node_modules/@fontsource/'
def font(fam,f,w): return f"@font-face{{font-family:'{fam}';font-weight:{w};src:url(data:font/woff2;base64,{base64.b64encode(open(N+f,'rb').read()).decode()})}}"
F=font('Display','libre-caslon-display/files/libre-caslon-display-latin-400-normal.woff2',400)+''.join(font('Sans',f'libre-franklin/files/libre-franklin-latin-{w}-normal.woff2',w) for w in (400,600,700))
MON='January February March April May June July August September October November December'.split()
def moon(cx,cy,r,ph,ring=False):
    # ph 0 new .25 first quarter .5 full; northern view: waxing lit on the right
    o=f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#1B2A41"/>'
    k=math.cos(2*math.pi*ph); 
    rx=abs(k)*r
    if ph<.5: d=f'M{cx} {cy-r}A{r} {r} 0 0 1 {cx} {cy+r}A{rx:.2f} {r} 0 0 {0 if k>0 else 1} {cx} {cy-r}Z'
    else: d=f'M{cx} {cy-r}A{r} {r} 0 0 0 {cx} {cy+r}A{rx:.2f} {r} 0 0 {1 if k>0 else 0} {cx} {cy-r}Z'
    o+=f'<path d="{d}" fill="#F7D774"/>'
    if ring: o+=f'<circle cx="{cx}" cy="{cy}" r="{r+2.6}" fill="none" stroke="#B3480F" stroke-width="1.6"/>'
    return o
def phase(d):
    m=ephem.Moon(d); s=ephem.Sun(d)
    return ((ephem.Ecliptic(m).lon-ephem.Ecliptic(s).lon)%(2*math.pi))/(2*math.pi)
fulls=[];d=ephem.Date('2027/1/1')
while (f:=ephem.next_full_moon(d)).datetime().year==2027:
    fulls.append((f.datetime().replace(tzinfo=dt.timezone.utc)+dt.timedelta(seconds=30),ephem.Moon(f).earth_distance*149597870.7)); d=ephem.Date(f+1)
fd={x.date() for x,_ in fulls}
news=set();d=ephem.Date('2026/12/31')
while (f:=ephem.next_new_moon(d)).datetime().year==2027: news.add(f.datetime().date()); d=ephem.Date(f+1)
print(ephem.next_equinox('2027/1/1'),ephem.next_solstice('2027/1/1'),sorted(map(str,news)))
W,H=1010,560; x0,y0,cw,rh=78,34,30,43.5
s=''.join(f'<text x="{x0+i*cw+cw/2}" y="16" class="dn">{i+1}</text>' for i in range(31))
for m in range(12):
    y=y0+m*rh+rh/2
    s+=f'<text x="0" y="{y+5}" class="mn">{MON[m]}</text>'
    for day in range(1,32):
        try: D=dt.date(2027,m+1,day)
        except ValueError: continue
        x=x0+(day-1)*cw+cw/2
        s+=moon(x,y,11 if D!=dt.date(2027,1,22) else 13,phase(ephem.Date(f'2027/{m+1}/{day} 12:00')) if D not in fd else .4999,D in fd)
cal=f'<svg viewBox="0 0 {W} {H}">{s}</svg>'
names=['Wolf Moon','Snow Moon','Worm Moon','Pink Moon','Flower Moon','Strawberry Moon','Buck Moon','Sturgeon Moon','Harvest Moon','Hunter’s Moon','Beaver Moon','Cold Moon']
note={0:'<b>The closest of the year.</b> Look east around sunset.',1:'Close too. A very faint eclipse on the same night.',4:'A seasonal Blue Moon: the third of four in one season.',6:'<b>The farthest of the year.</b> About 12% narrower than January’s.',7:'Almost as far. A very faint eclipse on the same night.',8:'The full Moon nearest the September equinox.',11:'The closest since February to March.'}
note[11]='Close again: the nearest since February.'
Z=[('New York','America/New_York'),('London','Europe/London'),('Delhi','Asia/Kolkata'),('Sydney','Australia/Sydney')]
rows=''
for i,(t,km) in enumerate(fulls):
    r=15.5*357644/km
    c=''.join(f'<td>{(l:=t.astimezone(ZoneInfo(z))).day} {l:%b}<span>{l:%H:%M}</span></td>' for _,z in Z)
    rows+=f'<tr class="{"hi" if i==0 else ""}"><td class="disc"><svg viewBox="0 0 34 34" width="34" height="34"><circle cx="17" cy="17" r="16.4" fill="none" stroke="#9AA7B8" stroke-width=".6" stroke-dasharray="1.6 1.6"/><circle cx="17" cy="17" r="{r:.2f}" fill="#F7D774" stroke="#8A6A12" stroke-width=".5"/></svg></td><td class="nm">{names[i]}</td>{c}<td class="km">{km:,.0f} km</td><td class="nt">{note.get(i,"")}</td></tr>'
Q=[('How far does the Moon move away from us each year?','1 cm','3.8 cm','30 cm','B. About as fast as your fingernails grow. Mirrors left by Apollo let us measure it.'),
('How many days did a year have 70 million years ago?','372','365','340','A. The days were shorter, about 23 and a half hours. A fossil shell kept the count.'),
('Who gets more sunlight, the near side or the far side?','Near side','Far side','About the same','C. There is no permanently dark side, only a side we can’t see from here.'),
('What did Apollo astronauts say Moon dust smells like?','Wet stone','Spent gunpowder','Nothing','B. By the time it reached the lab on Earth, the smell had gone.'),
('Is the Moon bigger when it’s low on the horizon?','Yes','No','Only in winter','B. It’s an illusion. Your little finger covers it either way.'),
('Why did the Moon shake for almost an hour after a crash in 1969?','It’s hollow','It’s dry and cracked','It’s small','B. There’s no water in the rock to soak up the shaking.'),
('When was the far side first photographed?','1609','1959','1969','B. By the Soviet probe Luna 3, on film it developed on board.'),
('Is it safe to look at a full Moon through binoculars?','Yes','No','Only for a second','A. It’s bright, but harmless. The Sun is the one you must never look at.')]
qs=''.join(f'<li><p>{q}</p><div><u><i>A</i> {a}</u> <u><i>B</i> {b}</u> <u><i>C</i> {c}</u></div></li>' for q,a,b,c,_ in Q)
an=' '.join(f'<span><b>{i+1}</b> {x[4]}</span>' for i,x in enumerate(Q))
TR=[('Shrink a giant Moon','When it’s low and looks huge, stretch out your arm and cover it with the tip of your little finger. Try again when it’s high. Same size.'),
('See light from Earth','Two to four days after a new Moon, look at the dark part of the crescent. It glows faintly. That’s sunlight bouncing off Earth, on to the Moon, and back to you.'),
('Skip the full Moon for craters','With binoculars, the best night is around first quarter. Look along the line between light and dark, where the shadows are long.'),
('Time tomorrow’s moonrise','Note when it rises tonight. Tomorrow it will usually be later, by about 50 minutes on average.')]
tr=''.join(f'<div><h3>{a}</h3><p>{b}</p></div>' for a,b in TR)
foot=lambda n:f'<footer><span>Noggix Facts, youtube.com/@noggixfacts</span><span>Free to print and share. Not for resale.</span><span>{n} of 3</span></footer>'
E=[('6 Feb','Ring of fire (annular solar)','Parts of South America and West Africa'),('20 Feb','Faint lunar eclipse','You may see a slight dimming'),('18 Jul','Faint lunar eclipse','Almost impossible to notice'),('2 Aug','Total solar eclipse','Southern Spain, North Africa, Saudi Arabia, Yemen'),('17 Aug','Faint lunar eclipse','You may see a slight dimming')]
ec=''.join(f'<div class="{"hi" if a=="2 Aug" else ""}"><b>{a}</b><strong>{b}</strong><span>{c}</span></div>' for a,b,c in E)
R=100; r2=R*357644/405979
cmp=f'''<svg viewBox="0 0 330 205" width="82mm" style="display:block"><circle cx="102" cy="102" r="{R}" fill="#F7D774"/><circle cx="102" cy="102" r="{r2:.1f}" fill="none" stroke="#1B2A41" stroke-width="1.6" stroke-dasharray="5 4"/><text x="216" y="52" class="mn">22 January</text><text x="216" y="69" class="cl">the whole disc</text><text x="216" y="106" class="mn">18 July</text><text x="216" y="123" class="cl">inside the dashes</text><text x="216" y="160" class="cl">Both as they look</text><text x="216" y="175" class="cl">from Earth, to scale</text></svg>'''
html=f'''<!doctype html><html lang="en"><meta charset="utf-8"><title>Moon Guide 2027, Noggix Facts</title><style>{F}
@page{{size:A4 landscape;margin:0}}*{{box-sizing:border-box;margin:0}}body{{font:400 10.5pt/1.42 Sans;color:#16202E;-webkit-print-color-adjust:exact}}
section{{width:297mm;height:209.8mm;padding:11mm 14mm 9mm;position:relative;break-after:page;overflow:hidden}}section:last-child{{break-after:auto}}
h1{{font:400 37pt/1 Display;letter-spacing:-.01em}}h2{{font:400 25pt/1.05 Display}}h3{{font-weight:700;font-size:10.5pt;margin-bottom:1mm}}
.top{{display:flex;justify-content:space-between;align-items:flex-end;gap:12mm;margin-bottom:4mm}}.top p{{max-width:112mm;font-size:10pt}}
.dn{{font:600 11px Sans;text-anchor:middle;fill:#51607A}}  .cl{{font:400 12px Sans;fill:#51607A}}.mn{{font:600 13px Sans;fill:#16202E}}
.key{{display:flex;gap:8mm;font-size:9pt;align-items:center;margin-top:1mm}}.key{{font-size:8.6pt;white-space:nowrap;gap:6mm}}.key span{{display:flex;gap:2mm;align-items:center}}
footer{{position:absolute;left:14mm;right:14mm;bottom:6.5mm;display:flex;justify-content:space-between;font-size:8pt;color:#51607A}}
table{{border-collapse:collapse;width:100%;font-size:9.6pt}}th{{text-align:left;font-weight:600;font-size:8.6pt;color:#51607A;padding:0 2mm 1.2mm}}td{{padding:.55mm 2mm;border-top:.3mm solid #D5DCE5;white-space:nowrap}}td span{{color:#51607A;margin-left:1.6mm}}.disc{{width:12mm;padding-left:0}}.disc svg{{display:block}}.nm{{font-weight:700}}.nt{{white-space:normal;width:74mm;font-size:9pt;line-height:1.25}}.km{{font-variant-numeric:tabular-nums}}tr.hi td{{background:#FDF3D3}}
.ec{{display:grid;grid-template-columns:repeat(5,1fr);gap:4mm;margin-top:2mm}}.ec div{{border-top:.7mm solid #1B2A41;padding-top:1.3mm;font-size:8.8pt;line-height:1.28}}.ec div.hi{{border-color:#B3480F}}.ec b{{display:block;font-size:11pt}}.ec strong{{display:block;font-weight:600}}
.safe{{font-size:9pt;margin-top:2mm}}
.two{{display:grid;grid-template-columns:86mm 1fr;gap:14mm}}.try div{{margin-bottom:4.2mm}}.try p{{font-size:10pt}}
ol{{row-gap:6mm!important;padding:0;list-style:none;counter-reset:q;display:grid;grid-template-columns:1fr 1fr;gap:3.6mm 9mm;margin-top:4mm}}li{{counter-increment:q;font-size:9.8pt;padding-left:7mm;position:relative}}li:before{{content:counter(q);position:absolute;left:0;font:400 17pt/1 Display;color:#B3480F}}li p{{font-weight:600;line-height:1.3;margin-bottom:.8mm}}li u{{text-decoration:none;white-space:nowrap;margin-right:2.5mm}}li i{{font-style:normal;font-weight:700;color:#B3480F}}
.ans{{transform:rotate(180deg);;margin-top:9mm;border:.3mm solid #9AA7B8;padding:3mm 4mm;font-size:8pt;line-height:1.4;columns:2;column-gap:7mm}}.ans span{{display:block;break-inside:avoid}}
.src{{font-size:7.6pt;color:#51607A;margin-top:3.5mm;line-height:1.35}}</style>
<section><div class="top"><h1>The Moon in 2027</h1><p>Every night’s Moon for the whole year. Find today, see what’s up there, then go outside and check.</p></div>{cal}
<div class="key"><span><svg width="26" height="26" viewBox="0 0 30 30">{moon(15,15,11,.4999,True)}</svg>Full Moon</span><span><svg width="26" height="26" viewBox="0 0 30 30">{moon(15,15,11,.25)}</svg>First quarter</span><span><svg width="26" height="26" viewBox="0 0 30 30">{moon(15,15,11,.75)}</svg>Last quarter</span><span><svg width="26" height="26" viewBox="0 0 30 30">{moon(15,15,11,.0001)}</svg>New Moon</span><span>Drawn for the northern half of the world, midday UTC. South of the equator, the Moon looks upside down.</span></div>{foot(1)}</section>
<section><div class="top"><h2>Twelve full Moons, drawn to scale</h2><p>The dashed ring is the same size every time, so you can see how much each Moon really changes. Times are local, 24-hour clock.</p></div>
<table><tr><th></th><th>Popular name</th>{"".join(f"<th>{a}</th>" for a,_ in Z)}<th>Distance</th><th>Worth knowing</th></tr>{rows}</table>
<div class="ec">{ec}</div><p class="safe"><b>Solar eclipses:</b> never look at the Sun without proper eclipse glasses, even when most of it is covered. Lunar eclipses are safe to watch.</p>{foot(2)}</section>
<section><div class="two"><div class="try"><h2 style="margin-bottom:5mm">Four things to try</h2>{tr}<h3 style="margin-top:7mm">January’s Moon against July’s</h3>{cmp}</div><div><h2>How well do you know it?</h2><ol>{qs}</ol><div class="ans">{an}</div></div></div>
<p class="src">Dates, times and distances computed with the PyEphem astronomy library and checked against NASA and EarthSky (Fred Espenak). Eclipses: NASA Goddard. Facts: NASA; Eos; AGU, 2020 (de Winter and others); NASA Apollo 12 Preliminary Science Report. Moon names are North American traditional names. Distances are from the centre of Earth to the centre of the Moon.</p>{foot(3)}</section></html>'''
open('guide.html','w').write(html)
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox']); g=b.new_page(); g.goto('file:///home/claude/moon/guide.html'); g.wait_for_timeout(500)
    g.pdf(path='Noggix-Moon-Guide-2027.pdf',prefer_css_page_size=True,print_background=True); b.close()
