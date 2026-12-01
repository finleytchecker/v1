"""Download NLOG composite LAS for all candidate wells (strat intervals + COMPOSITE_LOG_FILE LAS).
- polite: 2 parallel downloads, 0.5 s pause after each
- budget: stops when the dataset dir would exceed BUDGET bytes (keeps room for the training table)
- skips single files > 300 MB; resume-safe (skips files already present; writes .part then renames)
Pass 1 takes one file per well (largest allowed); pass 2 adds the other composite files while budget lasts.
Usage: python3 -I nlog_dl_all.py <workdir with logdocs_all.json> [budget_bytes]
"""
import json, csv, ssl, sys, os, time, urllib.request, threading
from concurrent.futures import ThreadPoolExecutor
D = '/home/user/V1/data/real/nlog-nl-wells/'
LD = D + 'las_composite/'
W = sys.argv[1]
BUDGET = float(sys.argv[2]) if len(sys.argv) > 2 else 3.70e9   # hard limit is 4 GB for the whole dataset dir
MAXF = 300e6
ctx = ssl.create_default_context(cafile='/root/.ccr/ca-bundle.crt')
brh = {x['shortName']: x for x in json.load(open(D + 'nlog_all_boreholes_metadata.json'))}
L = json.load(open(os.path.join(W, 'logdocs_all.json')))
plugs = {}
for r in csv.DictReader(open(D + 'thematic/nlog_poroperm_20260923.csv', encoding='utf-8'), delimiter=';'):
    k = r['SHORT_NM']
    plugs[k] = plugs.get(k, 0) + 1
def dirsize():
    t = 0
    for root, _, fs in os.walk(D):
        for f in fs: t += os.path.getsize(os.path.join(root, f))
    return t
comp = {}
for w, docs in L.items():
    c = [d for d in docs if d.get('documentGroup') == 'COMPOSITE_LOG_FILE' and d.get('fileTypeCode') == 'LAS']
    if c and w in brh: comp[w] = c
PRI = {'GAS': 0, 'OIL': 0, 'OAG': 0, 'DRY': 0, 'WTR': 0, 'GSS': 0, 'OLS': 0, 'GOS': 0, 'GWOS': 0, 'WTS': 0, 'OWGS': 0,
       'FLR': 1, 'UNK': 2, None: 2, 'SALT': 3, 'COAL': 3}
order = sorted(comp, key=lambda w: (PRI.get(brh[w]['resultCode'], 2), -plugs.get(w, 0), w))
fname = lambda w, d: f"{w}__{d['documentBfileDbk']}__{os.path.basename(d['fileName']).replace('/', '_')}"
have = set(os.listdir(LD))
jobs1, jobs2 = [], []
for w in order:
    ok = [d for d in comp[w] if int(d['fileSize'] or 0) <= MAXF]
    if not ok: continue
    ok.sort(key=lambda d: -int(d['fileSize'] or 0))
    if any(fname(w, d) in have for d in ok): jobs2 += [(w, d) for d in ok]
    else: jobs1.append((w, ok[0])); jobs2 += [(w, d) for d in ok[1:]]
skipped_big = [(w, d['fileName'], d['fileSize']) for w in order for d in comp[w] if int(d['fileSize'] or 0) > MAXF]
lock = threading.Lock()
state = {'used': dirsize(), 'stop': False, 'n': 0, 'err': 0}
print('candidate wells', len(comp), 'pass1 jobs', len(jobs1), 'pass2 jobs', len(jobs2), 'skipped >300MB', len(skipped_big),
      'start size', state['used'], flush=True)
json.dump(skipped_big, open(os.path.join(W, 'skipped_big.json'), 'w'))
def get(job):
    w, d = job
    fn = fname(w, d); p = LD + fn
    if os.path.exists(p): return
    sz = int(d['fileSize'] or 0)
    with lock:
        if state['stop'] or state['used'] + sz > BUDGET:
            state['stop'] = True; return
        state['used'] += sz            # reserve
    url = 'https://www.nlog.nl/nlog-mapviewer-api/rest/brh/logdocument/%d' % int(d['documentBfileDbk'])
    for a in range(3):
        try:
            with urllib.request.urlopen(url, timeout=300, context=ctx) as r, open(p + '.part', 'wb') as fh:
                got = 0
                while True:
                    b = r.read(1 << 20)
                    if not b: break
                    got += len(b); fh.write(b)
                    if got > MAXF: raise IOError('file larger than 300 MB')
            os.replace(p + '.part', p)
            with lock:
                state['used'] += got - sz; state['n'] += 1
                if state['n'] % 50 == 0: print('files', state['n'], 'used %.2f GB' % (state['used'] / 1e9), flush=True)
            break
        except Exception as e:
            print('ERR', fn, e, file=sys.stderr, flush=True)
            if os.path.exists(p + '.part'): os.remove(p + '.part')
            if 'larger than 300' in str(e): break
            time.sleep(5 * (a + 1))
    else:
        with lock: state['err'] += 1; state['used'] -= sz
    time.sleep(0.5)
for jobs in (jobs1, jobs2):
    with ThreadPoolExecutor(2) as ex: list(ex.map(get, jobs))
print('done: new files', state['n'], 'errors', state['err'], 'dataset size %.3f GB' % (dirsize() / 1e9), 'budget hit', state['stop'])
