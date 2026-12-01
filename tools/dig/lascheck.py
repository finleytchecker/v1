import lasio,glob,os,collections,json,sys
D='/home/user/V1/data/real/nlog-nl-wells/las_composite/'
files=sorted(glob.glob(D+'*'))
cur=collections.Counter(); per={}; bad=[]
groups={'GR':['GR','SGR','CGR','GRC'],'RHOB':['RHOB','RHOZ','DEN','ZDEN'],'NPHI':['NPHI','TNPH','NPOR','CNC','PHIN'],'DT':['DT','DTC','DTCO','AC','DT4P'],'RES':['LLD','ILD','RT','RDEP','LLS','ILM','MSFL','RD','RS','SFL','RILD','HDRS','AT90','RLA5']}
for f in files:
    w=os.path.basename(f).split('__')[0]
    try: l=lasio.read(f,ignore_data=False)
    except Exception as e: bad.append((f,str(e)[:80])); continue
    m=[c.mnemonic.upper() for c in l.curves]
    cur.update(set(m)); s=per.setdefault(w,set()); s.update(m)
has={g:sum(1 for w,s in per.items() if any(any(x==a or x.startswith(a+'_') or x.startswith(a+':') for a in al) for x in s)) for g,al in groups.items()}
full=[w for w,s in per.items() if all(any(any(x==a or x.startswith(a) for a in al) for x in s) for al in groups.values())]
print('files',len(files),'parsed wells',len(per),'bad',len(bad)); print('wells having group:',has); print('wells with all 5 groups',len(full))
print(cur.most_common(45)); print(bad[:5])
json.dump({'curves_per_well':{k:sorted(v) for k,v in per.items()},'wells_all5':sorted(full)},open('nlog_las_summary.json','w'))
