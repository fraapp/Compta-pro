import json, os, re, urllib.request, urllib.error
OUT="probe"; os.makedirs(OUT,exist_ok=True); UA={"User-Agent":"Mozilla/5.0 veille-matieres"}; log=[]
def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers=UA),timeout=120) as r:
            d=r.read(); log.append(f"OK {len(d)} {url}"); return d
    except urllib.error.HTTPError as e: log.append(f"HTTP {e.code} {url} :: {e.read()[:300]!r}")
    except Exception as e: log.append(f"ERR {e!r} {url}")
base="https://ec.europa.eu/eurostat/api/comext/dissemination"
x=get(base+"/sdmx/2.1/dataflow/ESTAT/DS-045409/latest?references=descendants&detail=referencepartial")
if x:
    s=x.decode("utf8","ignore")
    summ={"dims":re.findall(r'<s:(?:Dimension|TimeDimension)[^>]*id="([^"]+)"',s)[:20],
          "codelists":re.findall(r'<s:Codelist[^>]*id="([^"]+)"',s),
          "indicators":re.findall(r'<s:Code id="([A-Z_]+(?:EUR|KG|SUPPL)[A-Z_0-9]*)"',s)[:30],
          "reporters_EU":[c for c in re.findall(r'<s:Code id="([^"]+)"',s) if c.startswith(("EU","EXT"))][:40]}
    open(OUT+"/dsd_summary.json","w").write(json.dumps(summ,indent=1))
for i,q in enumerate([
 "?format=JSON&lang=en&freq=M&reporter=EU27_2020&partner=EXT_EU27_2020&product=39012090&flow=1&time=2025-06",
 "?format=JSON&lang=en&freq=M&reporter=EU27_2020&partner=EXT_EU27_2020&product=39012090&flow=1&sinceTimePeriod=2024-01",
 "?format=JSON&lang=en&freq=M&reporter=EU&partner=EXT_EU27_2020&product=39012090&flow=1&time=2025M06",
 "?format=JSON&lang=en&freq=M&reporter=EU27_2020&partner=EXT_EU27_2020&product=39012090&flow=1",
 "?format=JSON&lang=en&freq=M&reporter=EU27_2020&partner=EXT_EU27_2020&product=440712&flow=1&sinceTimePeriod=2025-01",
]):
    d=get(base+"/statistics/1.0/data/DS-045409"+q)
    if d: open(f"{OUT}/comext_try{i}.json","wb").write(d[:60000])
open(OUT+"/log.txt","w").write("\n".join(log)); print("\n".join(log))
