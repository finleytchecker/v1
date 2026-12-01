"""Count curve mnemonics + units across NLOG composite LAS headers (header only, fast).
Usage: python3 -I nlog_mnemonics.py <las_dir> <out_csv>"""
import sys, os, glob, collections, csv, re
cnt = collections.Counter(); wells = collections.defaultdict(set); desc = {}
for f in sorted(glob.glob(os.path.join(sys.argv[1], '*'))):
    w = os.path.basename(f).split('__')[0]
    sec = None
    with open(f, 'rb') as fh:
        for raw in fh:
            line = raw.decode('latin-1').strip()
            if line.startswith('~'):
                sec = line[1:2].upper()
                if sec == 'A': break
                continue
            if sec != 'C' or not line or line.startswith('#'): continue
            m = re.match(r'([^.\s][^.]*?)\s*\.(\S*)\s+([^:]*):(.*)', line)
            if not m: continue
            mn, unit, d = m.group(1).strip().upper(), m.group(2).strip(), m.group(4).strip()
            k = (mn, unit.upper()); cnt[k] += 1; wells[k].add(w); desc.setdefault(k, d[:60])
with open(sys.argv[2], 'w', newline='') as fh:
    wr = csv.writer(fh); wr.writerow(['mnemonic', 'unit', 'n_files', 'n_wells', 'example_description'])
    for k, n in cnt.most_common(): wr.writerow([k[0], k[1], n, len(wells[k]), desc[k]])
print(len(cnt))
