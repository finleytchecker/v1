import json,urllib.request,urllib.parse,ssl,csv,sys,time
ctx=ssl.create_default_context(cafile='/root/.ccr/ca-bundle.crt')
S='https://geoscience-data-system.saskatchewan.ca/arcgis/rest/services/P_GeoDS_DrillingPage_EM/FeatureServer/'
def dump(layer,fields,out,orderby='ObjectID'):
    w=None; off=0; n=0
    with open(out,'w',newline='') as fh:
        while True:
            q=urllib.parse.urlencode(dict(where='1=1',outFields=fields,returnGeometry='false',resultOffset=off,resultRecordCount=5000,orderByFields=orderby,f='json'))
            for a in range(4):
                try: d=json.load(urllib.request.urlopen(S+f'{layer}/query?'+q,timeout=180,context=ctx)); break
                except Exception as e: print('retry',e,file=sys.stderr); time.sleep(5)
            feats=d.get('features',[])
            if not feats: break
            rows=[f['attributes'] for f in feats]
            if w is None: w=csv.DictWriter(fh,fieldnames=list(rows[0].keys())); w.writeheader()
            w.writerows(rows); n+=len(rows); off+=len(rows)
            if not d.get('exceededTransferLimit') and len(rows)<5000: break
    print(out,n)
dump(26,'*',sys.argv[1]+'/lithology_intervals.csv')
