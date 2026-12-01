"""Write manifest_composite_las_all.csv (one row per downloaded composite LAS) and
composite_las_index_all.csv (every COMPOSITE_LOG_FILE LAS listed by NLOG for wells with strat intervals).
Usage: python3 -I nlog_manifest.py <workdir with logdocs_all.json>"""
import json, os, sys, csv
D = '/home/user/V1/data/real/nlog-nl-wells/'
L = json.load(open(os.path.join(sys.argv[1], 'logdocs_all.json')))
brh = {x['shortName']: x for x in json.load(open(D + 'nlog_all_boreholes_metadata.json'))}
have = {}
for f in os.listdir(D + 'las_composite'):
    p = f.split('__')
    if len(p) >= 3: have[(p[0], p[1])] = f
cols = ['well', 'boreholeDbk', 'resultCode', 'onOffshore', 'documentBfileDbk', 'fileName', 'topDepth', 'bottomDepth', 'fileSize', 'downloaded_as']
with open(D + 'composite_las_index_all.csv', 'w', newline='') as fa, open(D + 'manifest_composite_las_all.csv', 'w', newline='') as fm:
    wa, wm = csv.writer(fa), csv.writer(fm); wa.writerow(cols); wm.writerow(cols)
    for w in sorted(L):
        for d in L[w]:
            if d.get('documentGroup') != 'COMPOSITE_LOG_FILE' or d.get('fileTypeCode') != 'LAS': continue
            b = brh.get(w, {}); f = have.get((w, str(d['documentBfileDbk'])), '')
            row = [w, b.get('boreholeDbk'), b.get('resultCode'), b.get('onOffshore'), d['documentBfileDbk'], d['fileName'],
                   d['topDepth'], d['bottomDepth'], d['fileSize'], f]
            wa.writerow(row)
            if f: wm.writerow(row)
print('done')
