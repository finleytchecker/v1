import json,urllib.request,time,collections,ssl,os
c=json.load(open('cand.json'))
ctx=ssl.create_default_context(cafile='/root/.ccr/ca-bundle.crt')
groups=collections.defaultdict(list)
for x in sorted(c,key=lambda x:-x['nplugs']): groups[x['result']].append(x)
quota={'GAS':70,'OIL':50,'DRY':50,'WTR':20,'OAG':25,'GSS':15,'OLS':10,'GWOS':8,'GOS':8,'FLR':10,'WTS':3,'OWGS':3}
sel=[x for k,q in quota.items() for x in groups[k][:q]]
out={}
if os.path.exists('logdocs.json'): out=json.load(open('logdocs.json'))
for x in sel:
    if x['shortName'] in out: continue
    req=urllib.request.Request('https://www.nlog.nl/nlog-mapviewer-api/rest/brh/logdocuments',data=str(x['dbk']).encode(),headers={'Content-Type':'application/json'})
    try: out[x['shortName']]=json.load(urllib.request.urlopen(req,timeout=60,context=ctx))
    except Exception as e: print('ERR',x['shortName'],e); continue
    time.sleep(0.3)
json.dump(out,open('logdocs.json','w'))
print(len(out))
