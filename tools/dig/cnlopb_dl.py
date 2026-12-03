"""Download every file (log CSVs, reports, spreadsheets) linked from C-NLOPB ArcGIS Hub well pages.

C-NLOER pointed us (Dec 3 2026) to these newer Newfoundland offshore wells with large data programs.
    python3 -I tools/dig/cnlopb_dl.py
"""
import json, re, ssl, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data/real/cnlopb-nl-offshore-wells"
PAGES = {"cappahayden-c-85": "747cfee45ec44e478d84dfa6ab7dfce9", "cappahayden-k-67": "d8a33ac4afba4afdbbb9e48465239780",
         "cappahayden-k-67z": "c1c2c48979d449329a5140b94a5c42e2", "gale-n-66": "05db5e2b7529428a8d5cef1034c30c8b",
         "hibernia-k-39": "b5388bd8cbc64903a7029b1e8030af94", "hibernia-k-39z": "a965cee6693145f8ac770c189af6fb9e"}
CTX = ssl.create_default_context(cafile="/root/.ccr/ca-bundle.crt")
MAX_BYTES = 150e6
API = "https://www.arcgis.com/sharing/rest/content/items/"


def get(url, timeout=60):
    return urllib.request.urlopen(url, context=CTX, timeout=timeout).read()


def one(job):
    well, item = job
    try:
        meta = json.loads(get(f"{API}{item}?f=json"))
        name = re.sub(r"[^\w.\-]", "_", meta.get("name") or item)
        out = ROOT / well / name
        if out.exists() and out.stat().st_size == (meta.get("size") or -1):
            return well, name, "have"
        if (meta.get("size") or 0) > MAX_BYTES:  # huge image/waveform logs: list them, don't download (disk is limited)
            if out.exists():
                out.unlink()
            return well, name, f"SKIPPED {meta['size'] / 1e6:.0f} MB"
        out.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f"{API}{item}/data", context=CTX, timeout=600) as r, open(out, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        return well, name, out.stat().st_size
    except Exception as e:  # noqa: BLE001
        return well, item, f"ERR {e}"


def main():
    jobs, manifest = [], {}
    for well, page in PAGES.items():
        t = get(f"{API}{page}/data?f=json").decode()
        ids = sorted(set(re.findall(r"items/([0-9a-f]{32})/data", t)))
        manifest[well] = dict(page=f"https://home-cnlopb.hub.arcgis.com/pages/{page}", items=ids)
        jobs += [(well, i) for i in ids]
        print(well, len(ids), "files", flush=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    with ThreadPoolExecutor(6) as ex:
        for r in ex.map(one, jobs):
            print(*r, flush=True)


if __name__ == "__main__":
    sys.exit(main())
