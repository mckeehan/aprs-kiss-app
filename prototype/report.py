"""The result of a radio test: python prototype/report.py navit-probe.json events.jsonl"""
import json,sys
p=json.load(open(sys.argv[1])); ev=[json.loads(l) for l in open(sys.argv[2])]
for n,r in p.items():
    if n not in ('still','mbtiles','navit'): continue
    e=[x for x in ev if r['begun']<=x['t']<=r['ended']]; m=(r['ended']-r['begun'])/60
    d=sorted(x['ms'] for x in e if x['e']=='digi_back'); o=[x for x in e if x['e']=='out' and '<I ' in x['kind']]
    # repeated I frame: same number again without the window moving on
    print(f"{n:8} moves {r['moves']} stalled {r['stalled']} | late med {r['median']} p99 {r['p99']} max {r['max']} | tiles {r['tiles']} med {r['tile_median_ms']} p95 {r['tile_p95_ms']} ms | full after pan max {max(r['settle'],default=0)} s med {sorted(r['settle'])[len(r['settle'])//2] if r['settle'] else 0} | RSS {r['rss_mb']} MB | digi out {sum(x['e']=='digi_out' for x in e)} back {len(d)} med {d[len(d)//2]:.1f} max {d[-1]:.1f} ms | I/min {len(o)/m:.0f} T1 {sum(x['e']=='t1' for x in e)} REJ {sum(x['e']=='in' and 'REJ' in x['kind'] for x in e)} drops {sum(x['e']=='state' for x in e)}")
