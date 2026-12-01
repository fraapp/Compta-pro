"""Levier 1 : cotations quotidiennes de marché, converties en euros.

Chaque indicateur est ramené en euros avec le taux de référence BCE du jour même
(ou du dernier jour connu). Les cotations chinoises sont publiées TVA comprise (13 %) :
elles sont ramenées hors TVA avant conversion.

Ce sont des INDICATEURS de marché (bourses, cotations au comptant), pas des prix d'achat
européens : ils servent à suivre l'évolution au jour le jour et à calibrer les estimations.
"""
import datetime, json, re, time

TVA_CHINE = 1.13
LB_PAR_T = 2204.62262
BOISSEAUX_MAIS_PAR_T = 39.3679

# id : définition
# src   : fournisseur (wm, fred, yf, ecbd, sina, ec, lr)
# conv  : usd_t (USD/t → €/t), usd (USD → €), eur (déjà en €), cny_tva (CNY TVA comprise → € HT),
#         cents_bu_mais (cents US/boisseau → €/t), cents_lb (cents US/livre → €/t), gbp (£ → €), fx (taux de change)
# hist  : série officielle mensuelle utilisée pour compléter l'historique ancien (calibrage)
INDICATEURS = {
    "lme_al": dict(nom="Aluminium – cours officiel LME au comptant", marche="Bourse des métaux de Londres (LME)", src="wm", param="LME_Al_cash", conv="usd_t", unite_orig="USD/t", unite="€/t", hist="wb_aluminium", famille="Métaux"),
    "lme_zn": dict(nom="Zinc – cours officiel LME au comptant", marche="Bourse des métaux de Londres (LME)", src="wm", param="LME_Zn_cash", conv="usd_t", unite_orig="USD/t", unite="€/t", hist="wb_zinc", famille="Métaux"),
    "lme_sn": dict(nom="Étain – cours officiel LME au comptant", marche="Bourse des métaux de Londres (LME)", src="wm", param="LME_Sn_cash", conv="usd_t", unite_orig="USD/t", unite="€/t", hist="wb_etain", famille="Métaux"),
    "cn_hrc": dict(nom="Acier laminé à chaud (HRC) – contrat à terme", marche="Bourse de Shanghai (SHFE), Chine", src="sina", param="HC0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Métaux"),
    "minerai": dict(nom="Minerai de fer 62 % Fe – contrat à terme", marche="SGX / CME, livré Chine", src="yf", param="TIO=F", conv="usd_t", unite_orig="USD/t", unite="€/t", hist="wb_minerai", famille="Métaux"),
    "brent": dict(nom="Pétrole Brent au comptant", marche="Mer du Nord (EIA, via FRED)", src="fred", param="DCOILBRENTEU", conv="usd", unite_orig="USD/baril", unite="€/baril", hist="wb_brent", famille="Énergie"),
    "ttf": dict(nom="Gaz naturel TTF – contrat à terme", marche="Pays-Bas (ICE Endex)", src="yf", param="TTF=F", conv="eur", unite_orig="€/MWh", unite="€/MWh", hist="wb_gaz", famille="Énergie"),
    "charbon": dict(nom="Charbon API2 Rotterdam – contrat à terme", marche="ICE, livré Europe du Nord-Ouest", src="yf", param="MTF=F", conv="usd_t", unite_orig="USD/t", unite="€/t", hist="wb_charbon", famille="Énergie"),
    "elec_be": dict(nom="Électricité Belgique – prix spot day-ahead (moyenne du jour)", marche="EPEX Spot, zone Belgique (Energy-Charts)", src="ec", param="BE", conv="eur", unite_orig="€/MWh", unite="€/MWh", famille="Énergie"),
    "cn_pe": dict(nom="Polyéthylène linéaire (LLDPE) – contrat à terme", marche="Bourse de Dalian (DCE), Chine", src="sina", param="L0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Plastiques"),
    "cn_pp": dict(nom="Polypropylène (PP) – contrat à terme", marche="Bourse de Dalian (DCE), Chine", src="sina", param="PP0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Plastiques"),
    "cn_styrene": dict(nom="Styrène (matière du PS) – contrat à terme", marche="Bourse de Dalian (DCE), Chine", src="sina", param="EB0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Plastiques"),
    "cn_pet": dict(nom="PET qualité bouteille – contrat à terme", marche="Bourse de Zhengzhou (ZCE), Chine", src="sina", param="PR0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Plastiques"),
    "cn_pate": dict(nom="Pâte kraft de résineux blanchie – contrat à terme", marche="Bourse de Shanghai (SHFE), Chine", src="sina", param="SP0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Fibres"),
    "cn_offset": dict(nom="Papier offset – contrat à terme", marche="Bourse de Shanghai (SHFE), Chine", src="sina", param="OP0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Fibres"),
    "occ_uk": dict(nom="Vieux cartons OCC 1.05 – prix sortie usine (mensuel)", marche="Royaume-Uni (letsrecycle.com)", src="lr", param="OCC 1.05", conv="gbp", unite_orig="£/t", unite="€/t", hist="cx_occ", famille="Fibres", mensuel=True),
    "cn_verre": dict(nom="Verre plat – contrat à terme", marche="Bourse de Zhengzhou (ZCE), Chine", src="sina", param="FG0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Verre"),
    "cn_soude": dict(nom="Carbonate de soude (matière du verre) – contrat à terme", marche="Bourse de Zhengzhou (ZCE), Chine", src="sina", param="SA0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Verre"),
    "cn_amidon": dict(nom="Amidon de maïs – contrat à terme", marche="Bourse de Dalian (DCE), Chine", src="sina", param="CS0", conv="cny_tva", unite_orig="CNY/t TVA 13 % incl.", unite="€/t HT", famille="Agricole"),
    "mais": dict(nom="Maïs – contrat à terme", marche="Bourse de Chicago (CBOT)", src="yf", param="ZC=F", conv="cents_bu_mais", unite_orig="cents US/boisseau", unite="€/t", hist="wb_mais", famille="Agricole"),
    "sucre": dict(nom="Sucre brut n° 11 – contrat à terme", marche="ICE New York", src="yf", param="SB=F", conv="cents_lb", unite_orig="cents US/livre", unite="€/t", hist="wb_sucre", famille="Agricole"),
    "eurusd": dict(nom="Euro / dollar – taux de référence BCE", marche="Banque centrale européenne", src="ecbd", param="USD", conv="fx", unite_orig="USD pour 1 €", unite="USD pour 1 €", famille="Change"),
}

SOURCES_MARCHES = {
    "sina": dict(nom="Bourses chinoises (Shanghai, Dalian, Zhengzhou) – cours de clôture du contrat principal, via Sina Finance / AKShare", url="https://finance.sina.com.cn/futuremarket/", acces="Accès public non officiel, sans garantie", cadence="Quotidienne (jours de bourse en Chine)", droits="Indicatif, usage interne uniquement"),
    "ec": dict(nom="Energy-Charts (Fraunhofer ISE) – prix spot de l'électricité day-ahead", url="https://www.energy-charts.info/", acces="API publique gratuite, sans inscription", cadence="Quotidienne (enchère de la veille)", droits="CC BY 4.0 – mention « energy-charts.info »"),
}

_get = None


def init(get_fn):
    global _get
    _get = get_fn


# --------------------------------------------------------------------------- lecteurs
def lire_sina(symbole):
    """Cours quotidiens du contrat principal (clôture). Essai direct, puis AKShare si installé."""
    out = {}
    try:
        url = ("https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_" + symbole +
               "=/InnerFuturesNewService.getDailyKLine?symbol=" + symbole)
        txt = _get(url).decode("utf8", "ignore")
        m = re.search(r"\((\[.*\])\)", txt, re.S)
        for row in json.loads(m.group(1)) if m else []:
            d, c = row.get("d"), row.get("c")
            if d and c and float(c) > 0:
                out[d[:10]] = float(c)
    except Exception:
        out = {}
    if not out:
        try:
            import akshare as ak  # repli : même source, autre chemin d'accès
            df = ak.futures_zh_daily_sina(symbol=symbole)
            for _, r in df.iterrows():
                v = float(r["close"])
                if v > 0:
                    out[str(r["date"])[:10]] = v
        except Exception as e:
            raise RuntimeError(f"aucune cotation ({str(e)[:80]})")
    if not out:
        raise RuntimeError("aucune cotation")
    return out


def lire_energy_charts(zone):
    out = {}
    y0 = int(HIST_DEBUT[:4])
    today = datetime.date.today()
    for y in range(y0, today.year + 1):
        start, end = f"{y}-01-01", (f"{y}-12-31" if y < today.year else today.isoformat())
        try:
            d = json.loads(_get(f"https://api.energy-charts.info/price?bzn={zone}&start={start}&end={end}"))
        except Exception:
            continue
        acc = {}
        for ts, v in zip(d.get("unix_seconds") or [], d.get("price") or []):
            if v is None:
                continue
            day = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).date().isoformat()
            a = acc.setdefault(day, [0.0, 0])
            a[0] += v; a[1] += 1
        out.update({k: s / n for k, (s, n) in acc.items() if n})
        time.sleep(0.5)
    if not out:
        raise RuntimeError("aucune donnée")
    return out


HIST_DEBUT = "2020-12-01"


# --------------------------------------------------------------------------- conversion
def _fx_lookup(fx):
    """Renvoie une fonction date → taux du jour ou du dernier jour connu."""
    days = sorted(fx)
    import bisect

    def f(d):
        i = bisect.bisect_right(days, d) - 1
        return fx[days[i]] if i >= 0 else (fx[days[0]] if days else None)
    return f


def convertir(conv, d, v, usd, cny, gbp):
    if conv in ("eur", "fx"):
        return v
    if conv in ("usd_t", "usd"):
        r = usd(d); return v / r if r else None
    if conv == "cents_bu_mais":
        r = usd(d); return v / 100 * BOISSEAUX_MAIS_PAR_T / r if r else None
    if conv == "cents_lb":
        r = usd(d); return v / 100 * LB_PAR_T / r if r else None
    if conv == "cny_tva":
        r = cny(d); return v / TVA_CHINE / r if r else None
    if conv == "gbp":
        r = gbp(d); return v / r if r else None
    return None


TEXTE_CONV = {
    "usd_t": "converti en euros au taux BCE euro/dollar du jour",
    "usd": "converti en euros au taux BCE euro/dollar du jour",
    "eur": "coté directement en euros",
    "fx": "taux de change, sans conversion",
    "cny_tva": "ramené hors TVA chinoise (÷ 1,13) puis converti au taux BCE euro/yuan du jour",
    "cents_bu_mais": "cents par boisseau × 39,37 boisseaux par tonne ÷ 100, converti au taux BCE euro/dollar",
    "cents_lb": "cents par livre × 2 204,6 livres par tonne ÷ 100, converti au taux BCE euro/dollar",
    "gbp": "milieu de la fourchette, converti au taux BCE euro/livre moyen du mois",
}


def mensualiser(daily):
    acc = {}
    for d, v in daily.items():
        a = acc.setdefault(d[:7], [0.0, 0])
        a[0] += v; a[1] += 1
    return {p: s / n for p, (s, n) in acc.items()}


def construire(lecteurs, series, status_out):
    """lecteurs : {src: fonction(param) → {date: valeur}} (pour 'lr' : {AAAA-MM: {v}}).
    series : séries officielles mensuelles (pour l'historique ancien et la conversion de change).
    Renvoie {id: {meta…, jours: {date: €}, mois: {AAAA-MM: €}, orig: {date: valeur d'origine}}}."""
    lecteurs = dict(lecteurs, sina=lire_sina, ec=lire_energy_charts)
    errs, brut = {}, {}
    for iid, ind in INDICATEURS.items():
        try:
            brut[iid] = lecteurs[ind["src"]](ind["param"])
            if not brut[iid]:
                raise RuntimeError("aucune cotation")
        except Exception as e:
            errs.setdefault(ind["src"], []).append(f"{ind['param']}: {str(e)[:100]}")
        time.sleep(0.3)
    # taux de change quotidiens (BCE)
    usd_d = brut.get("eurusd") or {}
    try:
        cny_d = lecteurs["ecbd"]("CNY")
    except Exception as e:
        cny_d = {}
        errs.setdefault("ecbd", []).append(f"CNY: {e}")
    usd, cny = _fx_lookup(usd_d), _fx_lookup(cny_d)
    gbp_m = {o["p"]: o["v"] for o in (series.get("ecb_gbp") or {}).get("obs", [])}
    usd_m = {o["p"]: o["v"] for o in (series.get("ecb_usd") or {}).get("obs", [])}

    def gbp(d):
        return gbp_m.get(d[:7]) or (gbp_m[max(gbp_m)] if gbp_m else None)

    out = {}
    for iid, ind in INDICATEURS.items():
        raw = brut.get(iid)
        if not raw:
            continue
        jours, orig = {}, {}
        if ind.get("mensuel"):
            for p, x in raw.items():
                v = convertir(ind["conv"], p + "-15", x["v"], usd, cny, gbp)
                if v:
                    jours[p + "-15"] = v; orig[p + "-15"] = x["v"]
            mois = {d[:7]: v for d, v in jours.items()}
        else:
            for d, x in sorted(raw.items()):
                if d < HIST_DEBUT:
                    continue
                v = convertir(ind["conv"], d, x, usd, cny, gbp)
                if v:
                    jours[d] = v; orig[d] = x
            mois = mensualiser(jours)
        # historique ancien : série officielle mensuelle (en €) raccordée au premier mois commun
        h = ind.get("hist")
        if h and series.get(h):
            hm = {}
            for o in series[h]["obs"]:
                if o.get("prov"):
                    continue
                r = usd_m.get(o["p"]) if series[h]["unit"].startswith("USD") else 1.0
                if r:
                    hm[o["p"]] = o["v"] / r
            commun = sorted(set(hm) & set(mois))
            if commun:
                k = mois[commun[0]] / hm[commun[0]]
                for p, v in hm.items():
                    if p not in mois:
                        mois[p] = v * k
        out[iid] = dict(ind, jours=jours, mois=dict(sorted(mois.items())), orig=orig)
    for src in {i["src"] for i in INDICATEURS.values()}:
        lus = [i for i, ind in INDICATEURS.items() if ind["src"] == src and i in out]
        if errs.get(src):
            status_out[src] = {"ok": bool(lus), "detail": ("Partiellement lue. " if lus else "Source indisponible : ") + "; ".join(errs[src])}
        elif lus:
            dern = max(max(out[i]["jours"]) for i in lus if out[i]["jours"])
            status_out.setdefault(src, {"ok": True, "detail": f"Dernière cotation lue : {dern}"})
    return out


def pour_json(ind_data, liens):
    """Version allégée pour l'application : 400 derniers jours, dernier cours, variations."""
    res = {}
    for iid, x in ind_data.items():
        j = sorted(x["jours"].items())
        if not j:
            continue
        d_last, v_last = j[-1]

        def avant(jours_avant):
            lim = (datetime.date.fromisoformat(d_last) - datetime.timedelta(days=jours_avant)).isoformat()
            prev = [v for d, v in j if d <= lim]
            return prev[-1] if prev else None
        v1 = j[-2][1] if len(j) >= 2 else None
        pct = lambda a, b: None if not b else round(100 * (a / b - 1), 2)
        res[iid] = {
            "nom": x["nom"], "marche": x["marche"], "famille": x["famille"], "src": x["src"],
            "unite": x["unite"], "unite_orig": x["unite_orig"], "conversion": TEXTE_CONV[x["conv"]],
            "mensuel": bool(x.get("mensuel")),
            "dernier": {"d": d_last, "v": round(v_last, 4), "orig": x["orig"].get(d_last)},
            "var_veille": None if x.get("mensuel") else pct(v_last, v1),
            "var_1m": pct(v_last, avant(30)), "var_12m": pct(v_last, avant(365)),
            "obs": [[d, round(v, 4)] for d, v in j[-400:]],
            "lie_a": liens.get(iid, []),
        }
    return res
