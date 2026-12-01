import json,urllib.request,time,collections,ssl,os,sys
D='/home/user/V1/data/real/nlog-nl-wells/'
os.makedirs(D+'las_composite',exist_ok=True)
L=json.load(open('logdocs.json')); c={x['shortName']:x for x in json.load(open('cand.json'))}
brh={x['shortName']:x for x in json.load(open('brh.json'))}
ctx=ssl.create_default_context(cafile='/root/.ccr/ca-bundle.crt')
cmp={w:[d for d in docs if d['documentGroup']=='COMPOSITE_LOG_FILE' and d['fileTypeCode']=='LAS'] for w,docs in L.items()}
cmp={w:v for w,v in cmp.items() if v}
quota={'GAS':25,'OIL':20,'DRY':20,'OAG':10,'WTR':8,'GSS':5,'GWOS':4,'OLS':3,'GOS':3,'WTS':1,'OWGS':1}
g=collections.defaultdict(list)
for w in sorted(cmp,key=lambda w:-c[w]['nplugs']): g[c[w]['result']].append(w)
sel=[w for k,q in quota.items() for w in g[k][:q]]
man=[]
for w in sel:
    for d in cmp[w]:
        fn=f"{w}__{d['documentBfileDbk']}__{os.path.basename(d['fileName'])}"
        p=D+'las_composite/'+fn
        if not os.path.exists(p):
            url='https://www.nlog.nl/nlog-mapviewer-api/rest/brh/logdocument/%d'%d['documentBfileDbk']
            for a in range(3):
                try:
                    data=urllib.request.urlopen(url,timeout=180,context=ctx).read(); open(p,'wb').write(data); break
                except Exception as e: print('ERR',w,e,file=sys.stderr); time.sleep(3)
            time.sleep(0.3)
        man.append(dict(well=w,boreholeDbk=c[w]['dbk'],resultCode=c[w]['result'],onOffshore=c[w]['onoff'],core_plugs=c[w]['nplugs'],file=fn,documentBfileDbk=d['documentBfileDbk'],topDepth=d['topDepth'],bottomDepth=d['bottomDepth'],size=int(d['fileSize'])))
json.dump(man,open(D+'manifest_composite_las.json','w'),indent=1)
json.dump([brh[w] for w in sel],open(D+'wells_selected_metadata.json','w'),indent=1)
print(len(sel),len(man))
