"""Download new leak and DAS datasets found Dec 7 (all CC BY 4.0, open)."""
import json, urllib.request, urllib.parse, concurrent.futures as cf
from pathlib import Path
R = Path("/home/user/V1/data/real")
J = []
def zen(rec, dest, only=None):
    d = json.load(urllib.request.urlopen(f"https://zenodo.org/api/records/{rec}"))
    for f in d["files"]:
        if only and f["key"] not in only: continue
        J.append((f["links"]["self"], R / dest / f["key"], f["size"]))
zen(8068609, "das-granada-urban-mobility-zenodo")
zen(15869300, "das-cfos-telaviv-traffic-zenodo", only={"cfos-full-supervised-without-video.zip"})
zen(24248031, "leak-vietnam-vwpl-preview-zenodo")
J.append(("https://ndownloader.figshare.com/files/64402239", R/"leak-sheffield-cid-mdpe-orda/sheffield_leak.zip", 0))
J.append(("https://data.mendeley.com/public-files/datasets/fp77d4223z/files/13a7afff-532c-406c-81c3-f0e8557e82cc/file_downloaded", R/"das-xihua-buried-cable-mendeley/DAS.zip", 0))
def get(j):
    url, p, sz = j
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and sz and p.stat().st_size == sz: return f"skip {p.name}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "curl/8.5.0"})
        with urllib.request.urlopen(req, timeout=600) as r, open(p, "wb") as o:
            while b := r.read(1 << 20): o.write(b)
        return f"OK {p.parent.name}/{p.name} {p.stat().st_size/1e6:.0f} MB"
    except Exception as e:
        return f"ERR {p.name} {e}"
with cf.ThreadPoolExecutor(5) as ex:
    for m in ex.map(get, J): print(m, flush=True)
print("DONE")
