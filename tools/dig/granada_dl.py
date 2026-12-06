"""Granada DAS Urban Mobility (Zenodo 8060471): 4,816 loose .minidas files, labelled C=car, B=bus, P=pedestrian."""
import json, urllib.request, concurrent.futures as cf
from pathlib import Path
D = Path("/home/user/V1/data/real/das-granada-urban-mobility-zenodo"); D.mkdir(parents=True, exist_ok=True)
H = {"User-Agent": "curl/8.5.0"}
F = json.load(urllib.request.urlopen(urllib.request.Request("https://zenodo.org/api/records/8060471", headers=H)))["files"]
def get(f):
    p = D / f["key"]
    if p.exists() and p.stat().st_size == f["size"]: return 0
    for _ in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(f["links"]["self"], headers=H), timeout=120) as r: p.write_bytes(r.read())
            return 0
        except Exception: pass
    return 1
with cf.ThreadPoolExecutor(12) as ex: bad = sum(ex.map(get, F))
print(f"DONE granada {len(F)-bad}/{len(F)} files, {bad} failed", flush=True)
