"""Collecte des cours publics pour la veille matières premières COLISEUS.

Sources gratuites uniquement : Banque mondiale (Pink Sheet mensuel), Eurostat Comext
(valeurs unitaires d'importation UE-27 depuis l'extra-UE), Eurostat (indices de prix à la
production), BCE (taux de change), complétées par des cours récents (LME via Westmetall, Brent via FRED,
BCE quotidien, contrats à terme via Yahoo Finance, OCC via letsrecycle) qui fournissent des
points provisoires pour les mois pas encore publiés. Écrit veille-matieres/data/data.json et tient un journal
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


_CACHE = {}


def get(url, timeout=120, tries=3):
    """Téléchargement avec reprise ; mis en cache le temps d'une collecte (une URL = un appel)."""
    if url not in _CACHE:
        _CACHE[url] = _get(url, timeout, tries)
    return _CACHE[url]


def _get(url, timeout=120, tries=3):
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


# --------------------------------------------------------------------------- cours récents
# Les séries officielles sont mensuelles et publiées avec retard. Pour les mois qui manquent
# encore, on ajoute des points PROVISOIRES calculés à partir de cotations plus fraîches :
#   valeur provisoire = dernière valeur officielle × (moyenne du mois / moyenne du mois officiel)
# (chaînage : la série garde son niveau et sa définition, seule l'évolution récente est reprise).
# Les points provisoires sont remplacés par la valeur officielle dès sa publication.
MOIS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
MIN_JOURS_MOIS_EN_COURS = 3
HIST_DEBUT = "2020-12-01"  # historique quotidien demandé (sert aussi au calibrage des estimations)

FRESH = {
    # série officielle : (source, paramètre, méthode)
    "wb_aluminium": ("wm", "LME_Al_cash", "chaine"),
    "wb_zinc": ("wm", "LME_Zn_cash", "chaine"),
    "wb_etain": ("wm", "LME_Sn_cash", "chaine"),
    "wb_brent": ("fred", "DCOILBRENTEU", "chaine"),
    "wb_gaz": ("yf", "TTF=F", "chaine"),
    "wb_charbon": ("yf", "MTF=F", "chaine"),
    "wb_mais": ("yf", "ZC=F", "chaine"),
    "wb_sucre": ("yf", "SB=F", "chaine"),
    "wb_minerai": ("yf", "TIO=F", "chaine"),
    "ecb_usd": ("ecbd", "USD", "direct"),
    "ecb_gbp": ("ecbd", "GBP", "direct"),
    "cx_occ": ("lr", "OCC 1.05", "chaine_gbp"),
}
FRESH_SOURCES = {
    "wm": dict(nom="Westmetall – cours officiels LME au comptant (quotidiens)", url="https://www.westmetall.com/en/markdaten.php", acces="Page publique", cadence="Quotidienne (jours de bourse)", droits="Cours LME : usage interne uniquement, licence LME requise pour toute rediffusion"),
    "fred": dict(nom="FRED (Réserve fédérale de Saint-Louis) – Brent au comptant, source EIA (quotidien)", url="https://fred.stlouisfed.org/series/DCOILBRENTEU", acces="Téléchargement public gratuit", cadence="Quotidienne, quelques jours de décalage", droits="Données publiques EIA"),
    "yf": dict(nom="Yahoo Finance – contrats à terme (gaz TTF, charbon, maïs, sucre, minerai de fer)", url="https://finance.yahoo.com/", acces="Accès public non officiel, sans garantie", cadence="Quotidienne", droits="Indicatif, usage interne uniquement"),
    "ecbd": dict(nom="Banque centrale européenne – taux de change quotidiens", url="https://data.ecb.europa.eu/", acces="API publique", cadence="Quotidienne (vers 16 h)", droits="Réutilisation libre avec mention de la source"),
    "lr": dict(nom="letsrecycle.com – prix des vieux cartons OCC 1.05 au Royaume-Uni (sortie usine, £/t)", url="https://www.letsrecycle.com/prices/waste-paper/uk-domestic-mill-prices/", acces="Page publique", cadence="Mensuelle, publiée vers le 22 du mois en cours", droits="Indicateur de marché, usage interne"),
}
fresh_status = {}


def _strip(html):
    txt = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"[ \t\r\f\v]+", " ", txt.replace("&nbsp;", " ").replace("&#160;", " "))


def daily_wm(field):
    html = get(f"https://www.westmetall.com/en/markdaten.php?action=table&field={field}").decode("utf8", "ignore")
    out = {}
    pat = r"(\d{1,2})\.\s*(" + "|".join(MOIS_EN) + r")\s+(\d{4})\s+([\d,]+\.\d+)"
    for d, mo, y, v in re.findall(pat, _strip(html)):
        out[f"{y}-{MOIS_EN.index(mo) + 1:02d}-{int(d):02d}"] = float(v.replace(",", ""))
    return out


def daily_fred(sid):
    since = HIST_DEBUT
    txt = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={since}").decode("utf8")
    out = {}
    for ln in txt.strip().splitlines()[1:]:
        c = ln.split(",")
        try:
            out[c[0]] = float(c[1])
        except (ValueError, IndexError):
            pass  # « . » = jour sans cotation
    return out


def daily_yf(ticker):
    d = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range=6y&interval=1d"))
    r = d["chart"]["result"][0]
    closes = r["indicators"]["quote"][0]["close"]
    out = {}
    for ts, v in zip(r.get("timestamp") or [], closes):
        if v:
            out[datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).date().isoformat()] = float(v)
    return out


def daily_ecb(cur):
    since = HIST_DEBUT
    txt = get(f"https://data-api.ecb.europa.eu/service/data/EXR/D.{cur}.EUR.SP00.A?format=csvdata&startPeriod={since}").decode("utf8")
    lines = txt.strip().splitlines()
    hdr = lines[0].split(",")
    ip, iv = hdr.index("TIME_PERIOD"), hdr.index("OBS_VALUE")
    out = {}
    for ln in lines[1:]:
        c = ln.split(",")
        try:
            out[c[ip]] = float(c[iv])
        except (ValueError, IndexError):
            pass
    return out


def monthly_lr(label):
    """letsrecycle : {AAAA-MM: milieu de fourchette £/t} pour l'année en cours et la précédente."""
    out = {}
    y0 = datetime.date.today().year
    for y in range(y0 - 5, y0 + 1):
        try:
            html = get(f"https://www.letsrecycle.com/prices/waste-paper/uk-domestic-mill-prices/{y}-domestic-mill-prices/").decode("utf8", "ignore")
        except Exception:
            continue
        txt = _strip(html)
        # avant 2026, le carton OCC figurait sous « Old KLS (cardboard) »
        mt = None
        for lab in (label, "Old KLS (cardboard)"):
            mt = re.search(re.escape(lab) + r"\*?\s+(?=\d+\s*-\s*\d+)", txt)
            if mt:
                break
        if not mt:
            continue
        seg = txt[mt.end(): mt.end() + 600]
        seg = re.split(r"[A-Za-z]{3,}", seg, maxsplit=1)[0]  # jusqu'à la ligne suivante
        cells = re.findall(r"(\d+)\s*-\s*(\d+)", seg)
        for m, (a, b) in enumerate(cells[:12]):
            out[f"{y}-{m + 1:02d}"] = {"v": (float(a) + float(b)) / 2, "n": 1, "jusqu": None}
    return out


def to_monthly(daily):
    acc = {}
    for d, v in sorted(daily.items()):
        a = acc.setdefault(d[:7], {"s": 0.0, "n": 0, "jusqu": d})
        a["s"] += v; a["n"] += 1; a["jusqu"] = d
    return {p: {"v": a["s"] / a["n"], "n": a["n"], "jusqu": a["jusqu"]} for p, a in acc.items()}


def collect_fresh():
    """Retourne {série: {AAAA-MM: {v, n, jusqu}}} et renseigne fresh_status par source."""
    res, errs = {}, {}
    fetch = {"wm": daily_wm, "fred": daily_fred, "yf": daily_yf, "ecbd": daily_ecb}
    for sid, (src, param, _) in FRESH.items():
        try:
            if src == "lr":
                res[sid] = monthly_lr(param)
            else:
                res[sid] = to_monthly(fetch[src](param))
            if not res[sid]:
                raise RuntimeError("aucune cotation lue")
        except Exception as e:
            errs.setdefault(src, []).append(f"{param}: {str(e)[:120]}")
        time.sleep(0.5)
    today = datetime.date.today().isoformat()
    for src in FRESH_SOURCES:
        lus = [sid for sid, f in FRESH.items() if f[0] == src and res.get(sid)]
        derniers = [max((m["jusqu"] or p) for p, m in res[sid].items()) for sid in lus]
        if errs.get(src):
            fresh_status[src] = {"ok": bool(lus), "detail": ("Partiellement lue. " if lus else "Source indisponible : ") + "; ".join(errs[src])}
        else:
            fresh_status[src] = {"ok": True, "detail": f"Dernière cotation lue : {max(derniers)}" if derniers else "OK"}
    return res


def add_provisional(sid, obs, fresh, fx_obs=None):
    """Ajoute les mois manquants (marqués prov) à la suite de la série officielle."""
    f = FRESH.get(sid)
    m = fresh.get(sid)
    if not f or not m or not obs:
        return obs, 0
    src, _, method = f
    cur_month = datetime.date.today().strftime("%Y-%m")
    anchor = obs[-1]
    fxm = {o["p"]: o["v"] for o in (fx_obs or [])}

    def level(p):
        x = m.get(p)
        if not x:
            return None
        if method == "chaine_gbp":  # £ → € avec le taux BCE du mois (1 € = x £)
            return x["v"] / fxm[p] if fxm.get(p) else None
        return x["v"]

    base = level(anchor["p"]) if method != "direct" else None
    if method != "direct" and not base:
        return obs, 0
    added = []
    for p in sorted(k for k in m if k > anchor["p"]):
        x = m[p]
        if p == cur_month and x["n"] < MIN_JOURS_MOIS_EN_COURS and src != "lr":
            continue
        lv = level(p)
        if lv is None:
            continue
        v = lv if method == "direct" else anchor["v"] * lv / base
        o = {"p": p, "v": round(v, 6 if v < 10 else 2), "prov": True, "src_prov": src}
        if p == cur_month and src != "lr":
            o["jusqu"] = x["jusqu"]
        added.append(o)
    return obs + added, len(added)


SOURCES = {
    "wb":dict(nom="Banque mondiale – Pink Sheet (prix mensuels des matières premières)", url="https://www.worldbank.org/en/research/commodity-markets", acces="Téléchargement officiel gratuit", cadence="Mensuelle, publiée début du mois suivant", droits="Données ouvertes Banque mondiale (CC BY 4.0)"),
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
    try:
        fresh = collect_fresh()
    except Exception as e:  # les cours récents ne doivent jamais bloquer la collecte officielle
        fresh = {}
        for k in FRESH_SOURCES:
            fresh_status.setdefault(k, {"ok": False, "detail": f"Source indisponible : {e}"})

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
    stats = {"nouveaux": 0, "revises": 0, "provisoires": 0}
    journal_path = os.path.join(DATA_DIR, "journal.json")
    journal = json.load(open(journal_path, encoding="utf8")) if os.path.exists(journal_path) else []
    # les taux de change d'abord : ils servent à convertir les cours en livres
    order = ["ecb_usd", "ecb_gbp"] + [k for k in SERIES if k not in ("ecb_usd", "ecb_gbp")]
    for sid in order:
        meta = SERIES[sid]
        obs = out.get(sid)
        prev = [o for o in old_series.get(sid, {}).get("obs", []) if not o.get("prov")]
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
        obs, n_prov = add_provisional(sid, obs or [], fresh, (series.get("ecb_gbp") or {}).get("obs"))
        stats["provisoires"] += n_prov
        m = {k: v for k, v in meta.items() if k not in ("col", "cur")}
        m["source"] = SOURCES[meta["src"]]["nom"]
        if sid in FRESH:
            m["source_prov"] = FRESH_SOURCES[FRESH[sid][0]]["nom"]
        series[sid] = dict(m, obs=obs)
    series = {k: series[k] for k in SERIES}

    result = {
        "genere_le": now,
        "sources": {k: dict(v, **status.get(k, {"ok": False, "detail": "non exécutée"})) for k, v in SOURCES.items()},
        "sources_recentes": {k: dict(v, **fresh_status.get(k, {"ok": False, "detail": "non exécutée"})) for k, v in FRESH_SOURCES.items()},
        "series": series,
        "matieres": [dict(m, drivers=[{"serie": s, "effet": e, "pourquoi": w} for s, e, w in m["drivers"]]) for m in MATERIALS],
        "bilan": stats,
        "seuil_tonnes": SEUIL_TONNES,
    }
    # ---- levier 1 : cotations quotidiennes en euros ; levier 2 : cours estimé du jour
    try:
        import marches, estimation
        marches.init(get)
        marches.HIST_DEBUT = HIST_DEBUT
        lecteurs = {"wm": daily_wm, "fred": daily_fred, "yf": daily_yf, "ecbd": daily_ecb, "lr": monthly_lr}
        ind = marches.construire(lecteurs, series, fresh_status)
        fx_usd_m = {o["p"]: o["v"] for o in series["ecb_usd"]["obs"]}
        noms = {m["id"]: m["nom"] for m in MATERIALS}
        liens = {}
        for mid, (_, ids) in estimation.MODELES.items():
            for k in ids:
                liens.setdefault(k, []).append(noms.get(mid, mid))
        result["marches"] = marches.pour_json(ind, liens)
        result["estimations"] = estimation.estimer(series, MATERIALS, ind, fx_usd_m)
        for k, v in marches.SOURCES_MARCHES.items():
            result["sources_recentes"][k] = dict(v, **fresh_status.get(k, {"ok": False, "detail": "non exécutée"}))
        for k in ("wm", "fred", "yf", "ecbd", "lr"):
            result["sources_recentes"][k].update(fresh_status.get(k, {}))
    except Exception as e:
        import traceback
        traceback.print_exc()
        result["marches"], result["estimations"] = {}, {}
        print("Cotations quotidiennes / estimations indisponibles :", e)
    if not any(st.get("ok") for st in status.values()) and old:
        print("Toutes les sources ont échoué : données précédentes conservées.")
        sys.exit(1)
    json.dump(result, open(path, "w", encoding="utf8"), ensure_ascii=False, separators=(",", ":"))
    json.dump(journal[-2000:], open(journal_path, "w", encoding="utf8"), ensure_ascii=False, indent=0)
    print(json.dumps({k: v.get("detail") for k, v in {**result["sources"], **result["sources_recentes"]}.items()}, ensure_ascii=False, indent=1))
    print("bilan", stats)
    for sid, s in series.items():
        o = s["obs"]
        print(f"{sid:14} {len(o):3} pts  dernier={o[-1]['p'] + ' ' + str(o[-1]['v']) + (' (provisoire)' if o[-1].get('prov') else '') if o else '—'}")
    print("\nCOTATIONS DU JOUR (en euros)")
    for k, m in result.get("marches", {}).items():
        print(f"{k:12} {m['dernier']['d']}  {m['dernier']['v']:>12,.2f} {m['unite']}")
    print("\nCOURS ESTIMÉS DU JOUR")
    for k, e in result.get("estimations", {}).items():
        c = e.get("controle", {})
        print(f"{k:15} {e['etat']:14} {str(e.get('valeur', '')):>10} {e.get('unite', '')} ±{e.get('bande_pct', '')}% "
              f"fiab={e.get('fiabilite', '-')} err={c.get('erreur_moy_pct', '-')}% vs inchangé {c.get('erreur_prix_inchange_pct', '-')}% "
              f"{e.get('raison', '')[:90]}")


if __name__ == "__main__":
    main()
