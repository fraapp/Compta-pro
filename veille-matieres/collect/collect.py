"""Collecte des cours publics pour la veille matières premières COLISEUS.

Sources gratuites uniquement : Banque mondiale (Pink Sheet mensuel), Eurostat Comext
(valeurs unitaires d'importation UE-27 depuis l'extra-UE), Eurostat (indices de prix à la
production), BCE (taux de change). Écrit veille-matieres/data/data.json et tient un journal
des révisions dans veille-matieres/data/journal.json.
"""
import json, os, re, sys, time, datetime, urllib.request, urllib.error, io

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "veille-matieres", "data")
os.makedirs(DATA_DIR, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (veille-matieres COLISEUS; usage interne)"}
SINCE = "2021-01"
SEUIL_TONNES = 10.0  # seuil Comext initial (CDC p.7)

COMEXT = "https://ec.europa.eu/eurostat/api/comext/dissemination/statistics/1.0/data/DS-045409"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
WB_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
ECB = "https://data-api.ecb.europa.eu/service/data/EXR/M.{cur}.EUR.SP00.A?format=csvdata&startPeriod=" + SINCE

# --------------------------------------------------------------------------- séries
# kind : marche (cotation de marché) · import (valeur d'importation) · indice
SERIES = {
    # Banque mondiale (moyennes mensuelles)
    "wb_aluminium": dict(src="wb", col="Aluminum", label="Aluminium – moyenne mensuelle LME (Banque mondiale)", kind="marche", unit="USD/t", grade="Aluminium primaire 99,7 %", geo="Marché mondial (LME)"),
    "wb_zinc": dict(src="wb", col="Zinc", label="Zinc – moyenne mensuelle LME (Banque mondiale)", kind="marche", unit="USD/t", grade="Zinc SHG 99,995 %", geo="Marché mondial (LME)"),
    "wb_etain": dict(src="wb", col="Tin", label="Étain – moyenne mensuelle (Banque mondiale)", kind="marche", unit="USD/t", grade="Étain 99,85 %", geo="Marché mondial (LME)"),
    "wb_brent": dict(src="wb", col="Crude oil, Brent", label="Pétrole Brent", kind="marche", unit="USD/baril", grade="Brent", geo="Mer du Nord"),
    "wb_gaz": dict(src="wb", col="Natural gas, Europe", label="Gaz naturel Europe (TTF)", kind="marche", unit="USD/MMBtu", grade="Gaz naturel", geo="Europe (TTF)"),
    "wb_charbon": dict(src="wb", col="Coal, Australian", label="Charbon thermique", kind="marche", unit="USD/t", grade="Charbon Newcastle", geo="Australie"),
    "wb_mais": dict(src="wb", col="Maize", label="Maïs", kind="marche", unit="USD/t", grade="Maïs jaune n°2", geo="Golfe des États-Unis"),
    "wb_sucre": dict(src="wb", col="Sugar, world", label="Sucre brut", kind="marche", unit="USD/kg", grade="Sucre brut ISA", geo="Marché mondial"),
    "wb_minerai": dict(src="wb", col="Iron ore, cfr spot", label="Minerai de fer", kind="marche", unit="USD/t sèche", grade="Fines 62 % Fe", geo="CFR Chine"),
    # BCE
    "ecb_usd": dict(src="ecb", cur="USD", label="Euro / dollar (1 € = x USD)", kind="marche", unit="USD pour 1 EUR", grade="Taux de référence BCE, moyenne mensuelle", geo="Zone euro"),
    "ecb_gbp": dict(src="ecb", cur="GBP", label="Euro / livre sterling (1 € = x GBP)", kind="marche", unit="GBP pour 1 EUR", grade="Taux de référence BCE, moyenne mensuelle", geo="Zone euro"),
    # Eurostat – indices de prix à la production (marché total, base 2021 = 100)
    "es_papier": dict(src="es", nace="C1712", label="Indice des prix à la production – papier et carton", kind="indice", unit="indice 2021 = 100", grade="NACE C17.12", geo="UE-27"),
    "es_ondule": dict(src="es", nace="C1721", label="Indice des prix à la production – carton ondulé et emballages", kind="indice", unit="indice 2021 = 100", grade="NACE C17.21", geo="UE-27"),
    "es_verre": dict(src="es", nace="C2313", label="Indice des prix à la production – verre creux", kind="indice", unit="indice 2021 = 100", grade="NACE C23.13", geo="UE-27"),
    "es_plastiques": dict(src="es", nace="C2016", label="Indice des prix à la production – plastiques de base", kind="indice", unit="indice 2021 = 100", grade="NACE C20.16", geo="UE-27"),
    "es_acier": dict(src="es", nace="C241", label="Indice des prix à la production – sidérurgie", kind="indice", unit="indice 2021 = 100", grade="NACE C24.1", geo="UE-27"),
    "es_energie": dict(src="es", nace="D35", label="Indice des prix à la production – électricité et gaz", kind="indice", unit="indice 2021 = 100", grade="NACE D35", geo="UE-27"),
    # Eurostat Comext – valeur d'importation UE-27 depuis l'extra-UE (€/t)
    "cx_kraft": dict(src="cx", code="48041111", label="Kraftliner écru < 150 g/m², en rouleaux", grade="Kraftliner écru < 150 g/m²"),
    "cx_testliner": dict(src="cx", code="48052400", label="Testliner (fibres recyclées) ≤ 150 g/m²", grade="Testliner ≤ 150 g/m²"),
    "cx_occ": dict(src="cx", code="47071000", label="Vieux cartons ondulés (OCC)", grade="Papier/carton kraft ou ondulé récupéré"),
    "cx_nbsk": dict(src="cx", code="47032100", label="Pâte chimique de résineux blanchie (type NBSK)", grade="Pâte kraft résineux blanchie"),
    "cx_bek": dict(src="cx", code="47032900", label="Pâte chimique de feuillus blanchie (type BEK, eucalyptus)", grade="Pâte kraft feuillus blanchie"),
    "cx_fibre": dict(src="cx", code="47010010", label="Pâte thermomécanique de bois", grade="Pâte mécanique de bois (TMP)"),
    "cx_bois": dict(src="cx", code="440712", label="Bois sciés de sapin et d'épicéa, > 6 mm", grade="Sapin / épicéa scié"),
    "cx_calcin": dict(src="cx", code="70010010", label="Calcin et débris de verre", grade="Calcin (verre de récupération)"),
    "cx_pet": dict(src="cx", code="39076100", label="PET indice de viscosité ≥ 78 ml/g (grade bouteille)", grade="PET grade bouteille"),
    "cx_pp": dict(src="cx", code="39021000", label="Polypropylène en formes primaires", grade="PP (toutes formes primaires)"),
    "cx_ps": dict(src="cx", code="39031900", label="Polystyrène non expansible (GPPS/HIPS)", grade="PS non expansible"),
    "cx_pebd": dict(src="cx", code="39011090", label="Polyéthylène basse densité (hors linéaire)", grade="PEBD densité < 0,94"),
    "cx_pehd": dict(src="cx", code="39012090", label="Polyéthylène haute densité", grade="PEHD densité ≥ 0,94"),
    "cx_pla": dict(src="cx", code="39077000", label="Poly(acide lactique) – PLA, formes primaires", grade="PLA"),
    "cx_amidon": dict(src="cx", code="11081200", label="Amidon de maïs", grade="Amidon de maïs natif"),
    "cx_bagasse": dict(src="cx", code="23032090", label="Résidus de sucrerie (dont bagasse), hors pulpe de betterave", grade="Proxy de famille – bagasse non isolée"),
    "cx_bambou": dict(src="cx", code="14011000", label="Bambous (matière à tresser)", grade="Bambou brut de vannerie"),
    "cx_osier": dict(src="cx", code="14019000", label="Autres matières à tresser (dont osier)", grade="Famille douanière – osier non isolé"),
    "cx_alu": dict(src="cx", code="760110", label="Aluminium brut non allié (SH 7601 10)", grade="Aluminium brut non allié"),
    "cx_zinc": dict(src="cx", code="79011100", label="Zinc brut ≥ 99,99 %", grade="Zinc brut ≥ 99,99 %"),
    "cx_hrc": dict(src="cx", code="72083900", label="Laminés à chaud en bobines (HRC) < 3 mm", grade="HRC < 3 mm, non plaqué"),
    "cx_ferblanc": dict(src="cx", code="72101220", label="Fer-blanc, largeur ≥ 600 mm, épaisseur < 0,5 mm", grade="Fer-blanc < 0,5 mm"),
}
for k, s in SERIES.items():
    if s["src"] == "cx":
        s.update(kind="import", unit="€/t", geo="Importations UE-27 depuis l'extra-UE")

# --------------------------------------------------------------------------- matières (22)
# drivers : (série, effet) — effet +1 : une hausse du facteur pousse le prix à la hausse
# -1 : une hausse du facteur pousse le prix à la baisse.  lag : délai de répercussion usuel.
MATERIALS = [
    dict(id="papier", nom="Papier", famille="Fibres", main="es_papier", comp=["cx_nbsk"],
         drivers=[("cx_nbsk", 1, "La pâte est la première matière du papier vierge."), ("es_energie", 1, "Le séchage du papier consomme beaucoup d'énergie."), ("wb_gaz", 1, "Le gaz alimente les sécheurs et la cogénération des papeteries.")]),
    dict(id="kraft", nom="Kraft", famille="Fibres", main="cx_kraft", comp=["es_papier"],
         drivers=[("cx_nbsk", 1, "Le kraftliner est fabriqué à partir de pâte de résineux."), ("cx_bois", 1, "Le bois de résineux est la ressource de base."), ("wb_gaz", 1, "Coût énergétique de la fabrication.")]),
    dict(id="carton", nom="Carton", famille="Fibres", main="es_ondule", comp=["cx_kraft"],
         drivers=[("cx_kraft", 1, "Le kraftliner forme les faces du carton ondulé."), ("cx_testliner", 1, "Le testliner recyclé est l'autre support majeur."), ("es_energie", 1, "L'onduleuse et le séchage consomment de l'énergie.")]),
    dict(id="carton_recycle", nom="Carton recyclé", famille="Fibres", main="cx_testliner", comp=["cx_occ"],
         drivers=[("cx_occ", 1, "Les vieux cartons (OCC) sont la matière première du testliner."), ("wb_gaz", 1, "Le gaz pèse lourd dans le coût de fabrication."), ("es_energie", 1, "Prix de l'électricité industrielle.")]),
    dict(id="cellulose", nom="Cellulose", famille="Fibres", main="cx_nbsk", comp=["cx_bek"],
         drivers=[("cx_bois", 1, "Le bois de résineux est la matière de la pâte NBSK."), ("ecb_usd", -1, "La pâte se négocie en dollars : un euro fort la rend moins chère en euros."), ("wb_gaz", 1, "Coût énergétique des usines de pâte.")]),
    dict(id="fibre_bois", nom="Fibre de bois", famille="Fibres", main="cx_fibre", comp=["cx_nbsk"],
         drivers=[("cx_bois", 1, "Le bois est la ressource de base."), ("es_energie", 1, "Le raffinage mécanique est très gourmand en électricité.")]),
    dict(id="bois", nom="Bois", famille="Bois et végétaux", main="cx_bois", comp=[],
         drivers=[("cx_nbsk", 1, "Une pâte chère augmente la demande en bois."), ("ecb_usd", -1, "Un euro fort réduit le coût des importations hors UE.")]),
    dict(id="bambou", nom="Bambou", famille="Bois et végétaux", main="cx_bambou", comp=[],
         drivers=[("ecb_usd", -1, "Importé d'Asie et payé en dollars : un euro fort le rend moins cher."), ("wb_brent", 1, "Le pétrole pèse sur le coût du fret maritime.")]),
    dict(id="osier", nom="Osier", famille="Bois et végétaux", main="cx_osier", comp=[],
         drivers=[("ecb_usd", -1, "Importations hors UE payées en devises."), ("wb_brent", 1, "Coût du transport.")]),
    dict(id="bagasse", nom="Bagasse", famille="Bois et végétaux", main="cx_bagasse", comp=[],
         drivers=[("wb_sucre", 1, "La bagasse est un coproduit de la canne à sucre."), ("wb_brent", 1, "Coût du fret depuis les pays producteurs.")]),
    dict(id="amidon", nom="Amidon de maïs", famille="Bois et végétaux", main="cx_amidon", comp=[],
         drivers=[("wb_mais", 1, "Le maïs grain est la matière de l'amidon."), ("wb_gaz", 1, "Le séchage de l'amidon consomme du gaz.")]),
    dict(id="pet", nom="PET", famille="Plastiques", main="cx_pet", comp=["es_plastiques"],
         drivers=[("wb_brent", 1, "Le PET dérive du pétrole (paraxylène, MEG)."), ("wb_gaz", 1, "Coût énergétique de la pétrochimie européenne."), ("ecb_usd", -1, "Les intrants pétrochimiques sont cotés en dollars.")]),
    dict(id="pp", nom="PP", famille="Plastiques", main="cx_pp", comp=["es_plastiques"],
         drivers=[("wb_brent", 1, "Le PP est issu du propylène, dérivé du pétrole."), ("wb_gaz", 1, "Coût énergétique du vapocraquage."), ("ecb_usd", -1, "Intrants cotés en dollars.")]),
    dict(id="ps", nom="PS", famille="Plastiques", main="cx_ps", comp=["es_plastiques"],
         drivers=[("wb_brent", 1, "Le styrène est dérivé du benzène pétrolier."), ("wb_gaz", 1, "Coût énergétique de la pétrochimie."), ("ecb_usd", -1, "Intrants cotés en dollars.")]),
    dict(id="pebd", nom="PEBD", famille="Plastiques", main="cx_pebd", comp=["es_plastiques"],
         drivers=[("wb_brent", 1, "L'éthylène provient du naphta pétrolier."), ("wb_gaz", 1, "Coût énergétique du vapocraquage."), ("ecb_usd", -1, "Intrants cotés en dollars.")]),
    dict(id="pehd", nom="PEHD", famille="Plastiques", main="cx_pehd", comp=["es_plastiques"],
         drivers=[("wb_brent", 1, "L'éthylène provient du naphta pétrolier."), ("wb_gaz", 1, "Coût énergétique du vapocraquage."), ("ecb_usd", -1, "Intrants cotés en dollars.")]),
    dict(id="pla", nom="PLA", famille="Plastiques", main="cx_pla", comp=[],
         drivers=[("wb_mais", 1, "Le PLA est fabriqué à partir de sucres de maïs."), ("wb_sucre", 1, "Le sucre de canne est l'autre source de fermentation."), ("ecb_usd", -1, "Le PLA est surtout importé (Asie, États-Unis).")]),
    dict(id="verre", nom="Verre", famille="Verre et métaux", main="es_verre", comp=["cx_calcin"],
         drivers=[("wb_gaz", 1, "Les fours verriers fonctionnent au gaz en continu."), ("es_energie", 1, "Prix de l'électricité et du gaz industriels."), ("cx_calcin", 1, "Le calcin remplace une partie du sable et réduit l'énergie.")]),
    dict(id="aluminium", nom="Aluminium", famille="Verre et métaux", main="wb_aluminium", comp=["cx_alu"],
         drivers=[("wb_charbon", 1, "L'électrolyse consomme énormément d'électricité, souvent au charbon (Chine)."), ("wb_gaz", 1, "Le prix de l'électricité européenne suit le gaz."), ("wb_brent", 1, "Coûts de l'alumine et du transport.")]),
    dict(id="zinc", nom="Zinc", famille="Verre et métaux", main="wb_zinc", comp=["cx_zinc"],
         drivers=[("wb_gaz", 1, "Les fonderies européennes de zinc sont très sensibles à l'énergie."), ("wb_charbon", 1, "Énergie des fonderies asiatiques.")]),
    dict(id="acier", nom="Acier", famille="Verre et métaux", main="cx_hrc", comp=["es_acier"],
         drivers=[("wb_minerai", 1, "Le minerai de fer est la principale matière des hauts fourneaux."), ("wb_charbon", 1, "Le charbon (coke) alimente les hauts fourneaux."), ("wb_gaz", 1, "Énergie des aciéries européennes.")]),
    dict(id="fer_blanc", nom="Fer-blanc", famille="Verre et métaux", main="cx_ferblanc", comp=["wb_etain"],
         drivers=[("cx_hrc", 1, "Le fer-blanc est un acier laminé puis étamé."), ("wb_etain", 1, "Le revêtement d'étain."), ("wb_minerai", 1, "Minerai de fer, base de l'acier.")]),
]

log = []
status = {}


def get(url, timeout=120, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            msg = f"HTTP {e.code}"
            if e.code in (429, 503):
                time.sleep(int(e.headers.get("Retry-After", "10") or 10))
                continue
            raise RuntimeError(msg + " " + e.read()[:200].decode("utf8", "ignore"))
        except Exception as e:
            if i == tries - 1:
                raise
            time.sleep(5)
    raise RuntimeError("échec après plusieurs essais")


def wb_period(p):
    m = re.match(r"(\d{4})M(\d{2})", str(p))
    return f"{m.group(1)}-{m.group(2)}" if m else None


def collect_wb(out):
    page = get(WB_PAGE).decode("utf8", "ignore")
    links = sorted(set(re.findall(r'https?://[^"\']+CMO-Historical-Data-Monthly\.xlsx', page)))
    if not links:
        raise RuntimeError("lien du fichier mensuel introuvable")
    import openpyxl
    data = get(links[-1])
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    rows = list(wb["Monthly Prices"].iter_rows(values_only=True))
    updated = next((str(r[0]) for r in rows[:6] if r and r[0] and "Updated" in str(r[0])), "")
    header = next(r for r in rows if r and "Aluminum" in r)
    cols = {name: i for i, name in enumerate(header) if name}
    for sid, s in SERIES.items():
        if s["src"] != "wb":
            continue
        i = cols.get(s["col"])
        obs = []
        for r in rows:
            p = wb_period(r[0]) if r else None
            if not p or p < SINCE or i is None:
                continue
            v = r[i]
            if isinstance(v, (int, float)) and v > 0:
                obs.append({"p": p, "v": float(v)})
        out[sid] = obs
    detail = updated
    m = re.search(r"Updated on (\w+) (\d+), (\d{4})", updated)
    if m:
        mois = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
        fr = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
        if m.group(1) in mois:
            detail = f"Fichier publié le {int(m.group(2))} {fr[mois.index(m.group(1))]} {m.group(3)}"
    status["wb"] = {"ok": True, "detail": detail, "url": links[-1]}


def collect_ecb(out):
    for sid, s in SERIES.items():
        if s["src"] != "ecb":
            continue
        txt = get(ECB.format(cur=s["cur"])).decode("utf8")
        lines = txt.strip().splitlines()
        hdr = lines[0].split(",")
        ip, iv = hdr.index("TIME_PERIOD"), hdr.index("OBS_VALUE")
        obs = []
        for ln in lines[1:]:
            c = ln.split(",")
            try:
                obs.append({"p": c[ip], "v": float(c[iv])})
            except (ValueError, IndexError):
                pass
        out[sid] = obs
    status["ecb"] = {"ok": True, "detail": "Taux de référence mensuels"}


def jsonstat_series(d):
    """Retourne {période: valeur} pour un jeu JSON-stat à une seule série hors temps."""
    tdim = d["dimension"]["time"]["category"]["index"]
    times = sorted(tdim, key=lambda t: tdim[t])
    vals = d.get("value", {})
    res = {}
    for t, pos in tdim.items():
        v = vals.get(str(pos)) if isinstance(vals, dict) else (vals[pos] if pos < len(vals) else None)
        if v is not None:
            res[t] = float(v)
    return res


def collect_es(out):
    errs = []
    for sid, s in SERIES.items():
        if s["src"] != "es":
            continue
        url = (EUROSTAT + f"sts_inpp_m?format=JSON&lang=en&geo=EU27_2020&nace_r2={s['nace']}"
               f"&indic_bt=PRC_PRR&s_adj=NSA&unit=I21&sinceTimePeriod={SINCE}")
        try:
            d = json.loads(get(url))
            ser = jsonstat_series(d)
            out[sid] = [{"p": p, "v": v} for p, v in sorted(ser.items()) if v > 0]
        except Exception as e:
            errs.append(f"{s['nace']}: {e}")
            out[sid] = []
    status["es"] = {"ok": not errs, "detail": "; ".join(errs) or "Indices mensuels UE-27"}


def collect_cx(out):
    errs = []
    for sid, s in SERIES.items():
        if s["src"] != "cx":
            continue
        url = (COMEXT + f"?format=JSON&lang=en&freq=M&reporter=EU27_2020&partner=EXT_EU27_2020"
               f"&product={s['code']}&flow=1&sinceTimePeriod={SINCE}")
        try:
            d = json.loads(get(url, timeout=180))
            dims = d["id"]
            size = d["size"]
            ind = d["dimension"]["indicators"]["category"]["index"]
            tix = d["dimension"]["time"]["category"]["index"]
            label = d["dimension"]["product"]["category"]["label"].get(s["code"], "")
            s["libelle_officiel"] = label
            # pas de la dimension indicateurs et temps (toutes les autres dimensions ont une taille 1)
            stride = {}
            acc = 1
            for name, n in reversed(list(zip(dims, size))):
                stride[name] = acc
                acc *= n
            vals = d.get("value", {})
            obs = []
            for t, pos in sorted(tix.items(), key=lambda x: x[1]):
                def val(code):
                    if code not in ind:
                        return None
                    k = ind[code] * stride["indicators"] + pos * stride["time"]
                    return vals.get(str(k))
                eur, q100 = val("VALUE_IN_EUROS"), val("QUANTITY_IN_100KG")
                if eur is None or q100 is None:
                    continue
                tonnes = float(q100) / 10.0
                if eur <= 0 or tonnes <= 0:
                    continue
                o = {"p": t, "v": round(float(eur) / tonnes, 2), "t": round(tonnes, 1), "eur": round(float(eur))}
                if tonnes < SEUIL_TONNES:
                    o["faible"] = True
                obs.append(o)
            # moyenne lissée 3 mois pondérée par les tonnes (CDC p.7)
            for i in range(len(obs)):
                w = [o for o in obs[max(0, i - 2): i + 1] if not o.get("faible")]
                if len(w) == 3 and _consecutive([o["p"] for o in w]):
                    obs[i]["lisse"] = round(sum(o["eur"] for o in w) / sum(o["t"] for o in w), 2)
            out[sid] = obs
            time.sleep(1)
        except Exception as e:
            errs.append(f"{s['code']}: {e}")
            out[sid] = []
    status["cx"] = {"ok": not errs, "detail": "; ".join(errs) or "Valeurs unitaires d'importation mensuelles"}


def _mi(p):
    y, m = p.split("-")
    return int(y) * 12 + int(m)


def _consecutive(ps):
    return all(_mi(ps[i + 1]) - _mi(ps[i]) == 1 for i in range(len(ps) - 1))


SOURCES = {
    "wb": dict(nom="Banque mondiale – Pink Sheet (prix mensuels des matières premières)", url="https://www.worldbank.org/en/research/commodity-markets", acces="Téléchargement officiel gratuit", cadence="Mensuelle, publiée début du mois suivant", droits="Données ouvertes Banque mondiale (CC BY 4.0)"),
    "ecb": dict(nom="Banque centrale européenne – taux de change de référence", url="https://data.ecb.europa.eu/", acces="API publique", cadence="Mensuelle (moyenne des taux quotidiens)", droits="Réutilisation libre avec mention de la source"),
    "es": dict(nom="Eurostat – indices des prix à la production industrielle (sts_inpp_m)", url="https://ec.europa.eu/eurostat/databrowser/view/sts_inpp_m/default/table", acces="API publique", cadence="Mensuelle, environ 1 mois de décalage", droits="Réutilisation libre avec mention « Source : Eurostat »"),
    "cx": dict(nom="Eurostat Comext – commerce extérieur UE (DS-045409)", url="https://ec.europa.eu/eurostat/comext/newxtweb/", acces="API publique", cadence="Mensuelle, environ 46 jours de décalage", droits="Réutilisation libre avec mention « Source : Eurostat »"),
}


def main():
    out = {}
    for name, fn in [("wb", collect_wb), ("ecb", collect_ecb), ("es", collect_es), ("cx", collect_cx)]:
        try:
            fn(out)
        except Exception as e:
            status[name] = {"ok": False, "detail": f"Source indisponible : {e}"}
            log.append(f"{name}: {e}")

    path = os.path.join(DATA_DIR, "data.json")
    old = {}
    if os.path.exists(path):
        try:
            old = json.load(open(path, encoding="utf8"))
        except Exception:
            old = {}
    old_series = old.get("series", {})

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    series = {}
    stats = {"nouveaux": 0, "revises": 0}
    journal_path = os.path.join(DATA_DIR, "journal.json")
    journal = json.load(open(journal_path, encoding="utf8")) if os.path.exists(journal_path) else []
    for sid, meta in SERIES.items():
        obs = out.get(sid)
        prev = old_series.get(sid, {}).get("obs", [])
        if not obs and prev:
            # source en échec : on conserve le dernier état validé (CDC p.10)
            obs = prev
            meta = dict(meta, conserve=True)
        prev_map = {o["p"]: o["v"] for o in prev}
        for o in obs or []:
            if o["p"] not in prev_map:
                stats["nouveaux"] += 1
            elif abs(prev_map[o["p"]] - o["v"]) > 1e-9:
                stats["revises"] += 1
                journal.append({"date": now, "serie": sid, "periode": o["p"], "avant": prev_map[o["p"]], "apres": o["v"]})
        m = {k: v for k, v in meta.items() if k not in ("col", "cur")}
        m["source"] = SOURCES[meta["src"]]["nom"]
        series[sid] = dict(m, obs=obs or [])

    result = {
        "genere_le": now,
        "sources": {k: dict(v, **status.get(k, {"ok": False, "detail": "non exécutée"})) for k, v in SOURCES.items()},
        "series": series,
        "matieres": [dict(m, drivers=[{"serie": s, "effet": e, "pourquoi": w} for s, e, w in m["drivers"]]) for m in MATERIALS],
        "bilan": stats,
        "seuil_tonnes": SEUIL_TONNES,
    }
    if not any(st.get("ok") for st in status.values()) and old:
        print("Toutes les sources ont échoué : données précédentes conservées.")
        sys.exit(1)
    json.dump(result, open(path, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    json.dump(journal[-2000:], open(journal_path, "w", encoding="utf8"), ensure_ascii=False, indent=0)
    print(json.dumps({k: v.get("detail") for k, v in result["sources"].items()}, ensure_ascii=False, indent=1))
    print("bilan", stats)
    for sid, s in series.items():
        o = s["obs"]
        print(f"{sid:14} {len(o):3} pts  dernier={o[-1]['p'] + ' ' + str(o[-1]['v']) if o else '—'}")


if __name__ == "__main__":
    main()
