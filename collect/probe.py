"""Sonde des sources publiques : enregistre des extraits dans probe/ pour vérification."""
import json, os, re, urllib.request, urllib.error, traceback

OUT = "probe"
os.makedirs(OUT, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (veille-matieres COLISEUS)"}
log = []

def get(url, n=None, binary=False):
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = r.read()
            log.append(f"OK {r.status} {len(data)} {url}")
            return data
    except urllib.error.HTTPError as e:
        body = e.read()[:600]
        log.append(f"HTTP {e.code} {url} :: {body!r}")
    except Exception as e:
        log.append(f"ERR {e!r} {url}")
    return None

def save(name, data, limit=20000):
    if data is None:
        return
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data[:limit])

# 1. Banque mondiale : trouver le lien du fichier mensuel
page = get("https://www.worldbank.org/en/research/commodity-markets")
links = []
if page:
    links = sorted(set(re.findall(rb'https?://[^"\']+CMO-Historical-Data-Monthly\.xlsx', page)))
    log.append("WB links: " + repr(links))
for u in [l.decode() for l in links] + [
    "https://thedocs.worldbank.org/en/doc/18675f1d1639c7a34d463f59263ba0a2-0050012025/related/CMO-Historical-Data-Monthly.xlsx",
    "https://thedocs.worldbank.org/en/doc/5d903e848db1d1b83e0ec8f744e55570-0350012021/related/CMO-Historical-Data-Monthly.xlsx",
]:
    d = get(u)
    if d:
        with open(os.path.join(OUT, "wb_monthly.xlsx"), "wb") as f:
            f.write(d)
        log.append("WB saved from " + u)
        break

# 2. Comext : structure et essais
base = "https://ec.europa.eu/eurostat/api/comext/dissemination"
save("comext_dsd.xml", get(base + "/sdmx/2.1/dataflow/ESTAT/DS-045409/latest?references=descendants&detail=referencepartial"), 200000)
for i, q in enumerate([
    "/statistics/1.0/data/DS-045409?format=JSON&lang=en&freq=M&reporter=EU&partner=EXT_EU27_2020&product=39012090&flow=1&sinceTimePeriod=2024M01",
    "/statistics/1.0/data/DS-045409?format=JSON&lang=en&freq=M&reporter=EU27_2020&partner=EXT_EU27_2020&product=39012090&flow=1&sinceTimePeriod=2024M01",
    "/statistics/1.0/data/DS-045409?format=JSON&lang=en&reporter=EU&partner=EXT_EU&product=39012090&flow=1&sinceTimePeriod=2024M01",
    "/statistics/1.0/data/DS-045409?format=JSON&lang=en&product=39012090&flow=1&sinceTimePeriod=2025M06&partner=EXT_EU27_2020",
    "/sdmx/2.1/data/DS-045409/M.EU.EXT_EU27_2020.39012090.1.?startPeriod=2024-01&format=csvdata",
]):
    save(f"comext_try{i}.txt", get(base + q), 30000)

# 3. Eurostat indices de prix production
es = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
save("es_sts_inpp_m.json", get(es + "sts_inpp_m?format=JSON&lang=en&geo=EU27_2020&nace_r2=C1712&sinceTimePeriod=2024-01"), 30000)
save("es_sts_inppd_m.json", get(es + "sts_inppd_m?format=JSON&lang=en&geo=EU27_2020&nace_r2=C1712&sinceTimePeriod=2024-01"), 30000)

# 4. BCE
save("ecb_usd.csv", get("https://data-api.ecb.europa.eu/service/data/EXR/M.USD.EUR.SP00.A?format=csvdata&startPeriod=2024-01"), 30000)

# 5. FRED (secours journalier)
save("fred_brent.csv", get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DCOILBRENTEU"), 400000)

with open(os.path.join(OUT, "log.txt"), "w") as f:
    f.write("\n".join(log))
print("\n".join(log))
