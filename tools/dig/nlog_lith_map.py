"""Write nlog_lith_map.csv: NLOG lithostratigraphic unit code -> FORCE-2020-style lithology class + confidence.

Basis: unit names/definitions in the Dutch stratigraphic nomenclature (TNO-GDN, Van Adrichem Boogaert & Kouwe
1993-1997 and later updates). These are FORMATION-LEVEL labels: a 'sandstone' member contains shale beds and so on.
confidence:
  high   = unit is defined by (and dominated by) one lithology, e.g. Z2 Salt, Bentheim Sandstone, Chalk
  medium = dominant lithology clear but interbeds common / regionally variable
  low    = mixed unit or lithology varies a lot; label is a best guess
  none   = no class (not interpreted, faults, undifferentiated groups, mixed Zechstein formations)
Usage: python3 -I nlog_lith_map.py <stratstelsel.csv> <out.csv>
"""
import csv, sys, collections

S, SH, SS, MA, LS, CH, DO, HA, AN, CO, TU, BA = ('sandstone', 'shale', 'sandstone/shale', 'marl', 'limestone', 'chalk',
                                                 'dolomite', 'halite', 'anhydrite', 'coal', 'tuff', 'basement')
H, M, L = 'high', 'medium', 'low'
MAP = {
 # ---- North Sea Supergroup (Cenozoic, mostly unconsolidated sands & clays)
 'N': (SS, L), 'NU': (SS, L), 'NM': (SH, L), 'NL': (SH, L),
 'NUMS': (SS, L), 'NUOT': (S, L), 'NUOO': (S, L), 'NUBA': (SS, L), 'NUB': (SS, L), 'NUBAK': (SS, L),
 'NUBAL': (SS, L), 'NUBAU': (SS, L), 'NUBAV': (SS, L), 'NUPZ': (S, M), 'NUAP': (S, M), 'NUKO': (S, L),
 'NUKI': (S, L), 'NUST': (S, M), 'NUDR': (SS, L), 'NUBX': (S, L), 'NUEE': (SS, L), 'NUEC': (SS, L),
 'NUIN': (SS, L), 'NUBE': (S, M), 'NUBH': (S, L), 'NUBD': (SS, L), 'NUVIH': (CO, M),
 'NMRF': (SH, M), 'NMRFC': (SH, H), 'NMRFB': (SH, H), 'NMRUBO': (SH, H), 'NMRFV': (S, M), 'NMRFT': (S, M),
 'NMRUST': (S, M), 'NMRUBE': (S, M), 'NMVF': (SS, L), 'NMVFO': (SH, M), 'NMVFV': (S, M), 'NMVEVO': (S, M),
 'NMVFS': (SS, L), 'NMVESO': (SS, L), 'NMVEWI': (S, M), 'NMTF': (SS, L), 'NMTFG': (SH, L), 'NMTFK': (S, L),
 'NLFF': (SH, M), 'NLDO': (SH, M), 'NLFFB': (SH, H), 'NLDOAS': (SH, H), 'NLFFC': (SH, H), 'NLFFD': (S, M),
 'NLFFM': (MA, M), 'NLDOBM': (MA, M), 'NLFFS': (S, M), 'NLDOBR': (S, M), 'NLFFT': (TU, M), 'NLFFY': (SH, H),
 'NLDOIE': (SH, H), 'NLDOOO': (SH, L), 'NLDOWY': (SS, L),
 'NLLF': (SH, M), 'NLLA': (SH, M), 'NLLFC': (SH, H), 'NLLFG': (MA, M), 'NLLAGE': (MA, M), 'NLLFL': (SH, M),
 'NLLASW': (SH, M), 'NLLFR': (S, M), 'NLLARE': (S, M), 'NLLFS': (S, L), 'NLLALI': (SS, L), 'NLLAOR': (S, L),
 # ---- Chalk Group (Upper Cretaceous - Danian)
 'CK': (CH, H), 'CKEK': (CH, H), 'CKGR': (CH, H), 'CKGP': (CH, H), 'CKHM': (LS, M), 'CKMA': (LS, M),
 'CKTX': (CH, M), 'CKTXM': (MA, M), 'CKTXP': (MA, M), 'CKTXG': (S, M), 'CKVA': (SS, L), 'CKAK': (S, L),
 'CKOP': (CH, L),
 # ---- Rijnland Group (Lower Cretaceous)
 'KN': (SH, L), 'KNGL': (MA, L), 'KNGLG': (S, M), 'KNGLL': (MA, M), 'KNGLM': (SH, H), 'KNGLU': (MA, M),
 'KNGLS': (S, M), 'KNN': (SS, L), 'KNNC': (SH, H), 'KNNCA': (SH, H), 'KNNCE': (SH, L), 'KNNCK': (MA, M),
 'KNNCM': (SH, H), 'KNNCS': (SH, M), 'KNNCU': (SH, M), 'KNNCV': (SH, H), 'KNNCW': (SH, M),
 'KNNS': (S, M), 'KNNSB': (S, H), 'KNNSC': (SS, M), 'KNNSD': (SS, L), 'KNNSF': (S, M), 'KNNSG': (S, H),
 'KNNSH': (S, M), 'KNNSI': (S, M), 'KNNSK': (S, M), 'KNNSL': (S, M), 'KNNSP': (S, H), 'KNNSR': (S, M),
 'KNNSY': (S, H),
 # ---- Upper Jurassic - lowermost Cretaceous: Niedersaksen, Schieland, Scruff groups
 'S': (None, None), 'SK': (SS, L), 'SKCF': (SH, L), 'SKCFL': (SH, L), 'SKCFM': (SH, L), 'SKCFU': (SH, L),
 'SKWF': (MA, L), 'SKWFA': (SS, L), 'SKWFB': (AN, L), 'SKWFC': (MA, M), 'SKWFD': (AN, L), 'SKWFE': (MA, M),
 'SKWFF': (LS, M),
 'SL': (SS, L), 'SLC': (SS, L), 'SLCF': (S, L), 'SLCFM': (S, L), 'SLCFR': (SS, L), 'SLCL': (S, M),
 'SLCM': (SS, L), 'SLCML': (SH, M), 'SLCMS': (S, M), 'SLCMU': (SH, M), 'SLCP': (SS, L), 'SLCU': (S, M),
 'SLD': (SS, L), 'SLDB': (SS, L), 'SLDBA': (S, M), 'SLDBB': (S, M), 'SLDBC': (SH, H), 'SLDBD': (SH, H),
 'SLDBH': (SS, L), 'SLDBN': (SH, H), 'SLDBS': (S, M), 'SLDN': (SS, L), 'SLDNA': (SS, M), 'SLDND': (S, H),
 'SLDNM': (SS, L), 'SLDNR': (SH, H), 'SLDZ': (SH, L), 'SLDZL': (SH, L), 'SLDZU': (SH, L), 'SLDZV': (TU, M),
 'SG': (SS, L), 'SGGS': (S, M), 'SGGSA': (SH, L), 'SGGSP': (S, L), 'SGGSS': (S, M), 'SGKI': (SH, H),
 'SGKIS': (SH, L), 'SGLU': (SH, M), 'SGLUC': (SH, H), 'SGLUS': (SH, L), 'SGSK': (SS, L), 'SGSKL': (SH, M),
 'SGSKN': (S, M), 'SGSKO': (SH, M), 'SGSKT': (S, H),
 # ---- Altena Group (Lower-Middle Jurassic)
 'AT': (SH, L), 'ATAL': (SH, H), 'ATPO': (SH, H), 'ATRT': (SH, M), 'ATWD': (SH, M), 'ATWDL': (SH, M),
 'ATWDM': (SH, M), 'ATWDU': (SH, M), 'ATBR': (LS, L), 'ATBR1': (LS, M), 'ATBR2': (LS, M), 'ATBR3': (LS, M),
 'ATBRO': (LS, M), 'ATBRL': (MA, M), 'ATBRM': (MA, M), 'ATBRU': (MA, M),
 # ---- Upper Germanic Trias Group
 'RN': (SH, L), 'RNKP': (SH, L), 'RNKPC': (SH, M), 'RNKPD': (DO, L), 'RNKPE': (HA, L), 'RNKPL': (SH, M),
 'RNKPM': (SH, M), 'RNKPR': (SH, M), 'RNKPS': (HA, M), 'RNKPU': (SH, M),
 'RNMU': (LS, L), 'RNMUA': (MA, M), 'RNMUC': (SH, M), 'RNMUE': (AN, L), 'RNMUL': (LS, M), 'RNMUU': (LS, M),
 'RNRO': (SH, L), 'RNRO1': (HA, M), 'RNRO1A': (HA, L), 'RNRO1B': (HA, L), 'RNRO1C': (HA, L), 'RNRO1D': (HA, L),
 'RNRO2': (HA, L), 'RNROC': (SH, H), 'RNROF': (S, M), 'RNROL': (SH, M), 'RNROM': (SH, M), 'RNROU': (SH, M),
 'RNROY': (SH, M), 'RNSO': (SH, L), 'RNSOB': (S, H), 'RNSOC': (SH, H), 'RNSOL': (SH, M), 'RNSOM': (S, M),
 'RNSOU': (SH, M), 'RNUB': (SS, L),
 # ---- Lower Germanic Trias Group (Buntsandstein)
 'RB': (SS, L), 'RBM': (SS, L), 'RBBM': (S, L), 'RBMD': (S, L), 'RBMDC': (SH, M), 'RBMDL': (S, H),
 'RBMDU': (S, M), 'RBMH': (S, L), 'RBMV': (SS, L), 'RBMVA': (SH, L), 'RBMVC': (SH, M), 'RBMVL': (S, H),
 'RBMVU': (S, M), 'RBS': (SH, L), 'RBSH': (SH, M), 'RBSHM': (SH, H), 'RBSM': (SH, H), 'RBSHN': (S, M),
 'RBSN': (S, M), 'RBSHR': (SH, L), 'RBSR': (SH, L),
 # ---- Zechstein Group (Upper Permian evaporites)
 'ZE': (None, None), 'ZEUN': (None, None), 'ZEZ1': (None, None), 'ZEZ2': (None, None), 'ZEZ3': (None, None),
 'ZEZ4': (None, None), 'ZEZ5': (None, None),
 'ZECP': (AN, L), 'ZESA': (HA, M), 'ZESAL': (HA, M), 'ZESAU': (HA, M), 'ZEUC': (SH, H),
 'ZEZ1A': (AN, H), 'ZEZ1B': (AN, L), 'ZEZ1C': (LS, L), 'ZEZ1E': (SH, M), 'ZEZ1F': (LS, L), 'ZEZ1G': (SH, M),
 'ZEZ1H': (HA, H), 'ZEZ1K': (SH, H), 'ZEZ1M': (SH, M), 'ZEZ1S': (S, M), 'ZEZ1T': (AN, H), 'ZEZ1W': (AN, H),
 'ZEZ2A': (AN, H), 'ZEZ2C': (DO, M), 'ZEZ2F': (AN, M), 'ZEZ2H': (HA, H), 'ZEZ2M': (SH, M), 'ZEZ2R': (SH, M),
 'ZEZ2S': (S, M), 'ZEZ2T': (AN, H), 'ZEZ3A': (AN, H), 'ZEZ3B': (AN, L), 'ZEZ3C': (DO, M), 'ZEZ3G': (SH, H),
 'ZEZ3H': (HA, H), 'ZEZ3S': (S, M), 'ZEZ3U': (SH, M), 'ZEZ4A': (AN, H), 'ZEZ4H': (HA, H), 'ZEZ4R': (SH, H),
 'ZEZ4S': (S, M), 'ZEZ4T': (AN, M), 'ZEZ5H': (HA, H), 'ZEZ5R': (SH, M),
 # ---- Rotliegend
 'RO': (SS, L), 'ROCL': (SH, L), 'ROCLA': (SH, M), 'ROCLB': (SH, L), 'ROCLE': (HA, L), 'ROCLH': (SS, L),
 'ROCLL': (SH, H), 'ROCLT': (SH, M), 'ROCLU': (SH, H), 'ROSL': (S, H), 'ROSLA': (S, M), 'ROSLL': (S, H),
 'ROSLU': (S, H), 'RV': (TU, L), 'RVVE': (TU, L),
 # ---- Carboniferous (Limburg = coal measures; coal seams are thin, so not labelled coal)
 'DC': (SS, L), 'DCC': (SS, L), 'DCCB': (SS, L), 'DCCK': (SS, L), 'DCCKB': (SS, L), 'DCCKM': (SS, L),
 'DCCM': (SS, L), 'DCCR': (SH, L), 'DCCU': (SS, L), 'DCCUK': (SS, L), 'DCD': (SS, L), 'DCDG': (S, L),
 'DCDH': (SS, L), 'DCDT': (S, M), 'DCG': (SH, L), 'DCGE': (SH, L), 'DCGEG': (SH, M), 'DCGEM': (SH, L),
 'DCGET': (SH, L), 'DCGEU': (SH, L), 'DCGM': (S, L), 'DCH': (SS, L), 'DCHL': (SH, L), 'DCHP': (SS, L),
 'DCHS': (SS, L),
 'CL': (LS, M), 'CLZL': (LS, M), 'CLZLB': (LS, M), 'CLZLG': (LS, M), 'CLZLS': (LS, M),
 'CF': (SS, L), 'CFCS': (MA, L), 'CFEB': (SS, L), 'CFYD': (SS, L),
 # ---- Devonian / Silurian / igneous
 'OB': (SH, L), 'OBBS': (SH, L), 'OBGC': (SH, M), 'ORBUL': (S, M), 'ORBUU': (S, M), 'ORBUR': (BA, L),
 'ORPA': (S, L), 'ORTP': (S, L), 'OS': (BA, L),
 'XX': (BA, L), 'XXD': (BA, L), 'XXP': (BA, L), 'XXE': (TU, L), 'XXZV': (TU, L),
 # ---- no lithology
 'NN': (None, None), 'FAULT': (None, None), 'FLT_N': (None, None), 'FLT_R': (None, None),
}
NOTE = {'NLFFT': 'tuffitic clays (Paleocene ash layers); FORCE has a tuff class',
        'CKTX': 'Texel = marly chalk', 'ZEZ1C': 'Z1 carbonate: limestone or dolomite by area',
        'ZEZ2C': 'Hauptdolomit; limestone in places', 'ZEZ3C': 'Plattendolomit', 'ZECP': 'caprock: anhydrite/gypsum/carbonate',
        'ZESA': 'undivided Zechstein salt incl. potash/anhydrite/clay layers', 'RNMUE': 'halite in depocentres, anhydrite elsewhere',
        'RNKPD': 'dolomitic claystones with dolomite beds', 'DCCU': 'coal-rich Westphalian but seams are thin (<2 m)',
        'RVVE': 'basalt/andesite flows and tuffs; no volcanic class in FORCE', 'XX': 'igneous; no FORCE class, coded basement',
        'OS': 'Brabant Massif metasediments', 'SKWFB': 'evaporite: anhydrite + halite', 'SKWFD': 'evaporite: anhydrite + halite',
        'RBSHR': 'claystones with oolite beds', 'ROCLT': 'claystone/siltstone with thin sands', 'NUVIH': 'lignite seams (Ville Fm)'}
for k in ('FAULT', 'FLT_N', 'FLT_R'): NOTE[k] = 'fault marker, zero thickness'
NOTE['NN'] = 'not interpreted'

if __name__ == '__main__':
    n = collections.Counter(); name = {}
    for r in csv.DictReader(open(sys.argv[1], encoding='utf-8'), delimiter=';'):
        n[r['STRAT_UNIT_CD']] += 1; name[r['STRAT_UNIT_CD']] = r['STRAT_UNIT_NM']
    missing = sorted(set(n) - set(MAP))
    if missing: print('UNMAPPED', missing)
    with open(sys.argv[2], 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['STRAT_UNIT_CD', 'STRAT_UNIT_NM', 'n_intervals_all_wells', 'lith_class', 'lith_confidence', 'note'])
        for cd in sorted(n):
            c, conf = MAP.get(cd, (None, None))
            w.writerow([cd, name[cd], n[cd], c or '', conf or 'none', NOTE.get(cd, '')])
    print('units', len(n), 'mapped', sum(1 for cd in n if MAP.get(cd, (None,))[0]))
