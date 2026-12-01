"""Probe NLOG log-document lists for every wellbore that has lithostratigraphic intervals.
Resume-safe: keeps results in a JSON cache (only the COMPOSITE_LOG_FILE entries + group counts per well).
Polite: 2 worker threads, 0.4 s pause after each request.
Usage: python3 -I nlog_probe_all.py <workdir>
"""
import json, csv, ssl, sys, os, time, urllib.request, threading
from concurrent.futures import ThreadPoolExecutor
D = '/home/user/V1/data/real/nlog-nl-wells/'
W = sys.argv[1]
CACHE = os.path.join(W, 'logdocs_all.json')
ctx = ssl.create_default_context(cafile='/root/.ccr/ca-bundle.crt')
brh = {x['shortName']: x for x in json.load(open(D + 'nlog_all_boreholes_metadata.json'))}
strat = sorted(set(r['WELLBORE'] for r in csv.DictReader(open(D + 'thematic/nlog_stratstelsel_20260923.csv', encoding='latin-1'), delimiter=';')) & set(brh))
out = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
old = os.path.join(W, 'logdocs.json')       # first-pass cache (272 wells, full lists)
if os.path.exists(old):
    for w, docs in json.load(open(old)).items():
        out.setdefault(w, docs)
lock = threading.Lock()
def slim(docs):
    return [d for d in docs if d.get('documentGroup') == 'COMPOSITE_LOG_FILE'] + [{'_groups': sorted(set(str(d.get('documentGroup')) for d in docs))}]
def one(w):
    req = urllib.request.Request('https://www.nlog.nl/nlog-mapviewer-api/rest/brh/logdocuments',
                                 data=str(int(brh[w]['boreholeDbk'])).encode(), headers={'Content-Type': 'application/json'})
    for a in range(3):
        try:
            docs = json.load(urllib.request.urlopen(req, timeout=60, context=ctx)); break
        except Exception as e:
            print('ERR', w, e, file=sys.stderr); time.sleep(5 * (a + 1))
    else:
        return
    with lock:
        out[w] = slim(docs)
    time.sleep(0.4)
todo = [w for w in strat if w not in out]
print('todo', len(todo), 'cached', len(out), flush=True)
done = 0
with ThreadPoolExecutor(2) as ex:
    for i, _ in enumerate(ex.map(one, todo)):
        if i % 200 == 199:
            with lock: json.dump(out, open(CACHE + '.tmp', 'w')); os.replace(CACHE + '.tmp', CACHE)
            print(i + 1, flush=True)
json.dump(out, open(CACHE + '.tmp', 'w')); os.replace(CACHE + '.tmp', CACHE)
n = sum(1 for w in strat if any(d.get('documentGroup') == 'COMPOSITE_LOG_FILE' and d.get('fileTypeCode') == 'LAS' for d in out.get(w, [])))
print('probed', len(out), 'strat wells with composite LAS', n)
