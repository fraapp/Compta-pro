"""Levier 2 : cours estimé du jour pour chaque matière.

Principe
--------
1. Calibrage (mensuel, 2021 → aujourd'hui) : on mesure comment la série officielle de la
   matière a réagi aux évolutions de ses indicateurs de marché (en euros), le mois même et le
   mois suivant. Régression sur les variations logarithmiques, avec un léger amortissement
   (ridge) pour éviter de sur-interpréter un historique court.
2. Estimation : en partant de la dernière valeur OFFICIELLE, on cumule l'effet des indicateurs
   mois après mois jusqu'à aujourd'hui (moyenne des 20 dernières séances pour le mois en cours).
3. Contrôle : le modèle est rejoué sur les 24 derniers mois, au même horizon qu'aujourd'hui,
   sans voir les données postérieures. On compare son erreur à celle de « prix inchangé ».
   Le résultat donne la fiabilité et la marge d'erreur affichées. Une matière dont
   l'estimation ne fait pas mieux que « prix inchangé » est déclarée non estimable.
"""
import datetime, math

import numpy as np

RIDGE = 0.5
FENETRE_JOURS = 20
TEST_MOIS = 24

# matière → (méthode, indicateurs)
MODELES = {
    "papier": ("regression", ["cn_pate", "cn_offset", "ttf"]),
    "kraft": ("regression", ["cn_pate", "occ_uk", "ttf"]),
    "carton": ("regression", ["cn_pate", "occ_uk", "ttf"]),
    "carton_recycle": ("regression", ["occ_uk", "ttf", "elec_be"]),
    "cellulose": ("regression", ["cn_pate", "brent"]),
    "fibre_bois": ("regression", ["cn_pate", "elec_be"]),
    "bois": ("regression", ["cn_pate", "brent"]),
    "bambou": ("regression", ["brent", "eurusd"]),
    "osier": ("regression", ["brent", "eurusd"]),
    "bagasse": ("regression", ["sucre", "brent"]),
    "amidon": ("regression", ["cn_amidon", "mais"]),
    "pet": ("regression", ["cn_pet", "brent"]),
    "pp": ("regression", ["cn_pp", "brent"]),
    "ps": ("regression", ["cn_styrene", "brent"]),
    "pebd": ("regression", ["cn_pe", "brent"]),
    "pehd": ("regression", ["cn_pe", "brent"]),
    "pla": ("regression", ["mais", "sucre"]),
    "verre": ("regression", ["cn_verre", "cn_soude", "ttf", "elec_be"]),
    "aluminium": ("direct", ["lme_al"]),
    "zinc": ("direct", ["lme_zn"]),
    "acier": ("regression", ["cn_hrc", "minerai", "charbon"]),
    "fer_blanc": ("regression", ["cn_hrc", "lme_sn"]),
}


def _mi(p):
    y, m = p.split("-")[:2]
    return int(y) * 12 + int(m) - 1


def _pm(i):
    return f"{i // 12}-{i % 12 + 1:02d}"


def _cible(serie, fx_usd_m):
    """Série mensuelle officielle (hors points provisoires), en euros si cotée en dollars.
    Valeurs d'importation : moyenne lissée 3 mois (plus stable que le mois brut)."""
    obs = [o for o in serie["obs"] if not o.get("prov") and not o.get("faible")]
    use_lisse = serie.get("kind") == "import" and sum(1 for o in obs if o.get("lisse")) >= 24
    res = {}
    for o in obs:
        v = o.get("lisse") if use_lisse else o["v"]
        if not v:
            continue
        if serie["unit"].startswith("USD"):
            r = fx_usd_m.get(o["p"])
            if not r:
                continue
            v = v / r
        res[o["p"]] = v
    return res, use_lisse


def _design(ind_mois, ids, months):
    """Lignes X pour chaque mois : Δlog du mois et du mois précédent, par indicateur."""
    rows = []
    for p in months:
        i = _mi(p)
        row = []
        for k in ids:
            m = ind_mois[k]
            a, b, c = m.get(_pm(i)), m.get(_pm(i - 1)), m.get(_pm(i - 2))
            if not (a and b and c):
                return None
            row += [math.log(a / b), math.log(b / c)]
        rows.append(row)
    return np.array(rows)


def _fit(X, y):
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1
    Z = (X - mu) / sd
    A = Z.T @ Z + RIDGE * len(y) * 0.05 * np.eye(Z.shape[1])
    b = np.linalg.solve(A, Z.T @ (y - y.mean()))
    return dict(mu=mu, sd=sd, b=b, a=0.0)  # pas de dérive : on ne prolonge pas une tendance passée


def _pred(model, X):
    return ((X - model["mu"]) / model["sd"]) @ model["b"] + model["a"]


def _ind_x(ind_mois, ids, i, courant=None):
    """Ligne X pour le mois i ; `courant` remplace la moyenne du mois i (mois en cours)."""
    row = []
    for k in ids:
        m = ind_mois[k]
        a = (courant or {}).get(k) or m.get(_pm(i))
        b, c = m.get(_pm(i - 1)), m.get(_pm(i - 2))
        if not (a and b and c):
            return None
        row += [math.log(a / b), math.log(b / c)]
    return np.array(row)


def _niveau_courant(ind, jusqu):
    """Moyenne des FENETRE_JOURS dernières cotations ≤ jusqu (ou dernière valeur mensuelle)."""
    jours = sorted((d, v) for d, v in ind["jours"].items() if d <= jusqu)
    if ind.get("mensuel"):
        return jours[-1][1] if jours else None
    w = jours[-FENETRE_JOURS:]
    return sum(v for _, v in w) / len(w) if w else None


def estimer(series, matieres, ind_data, fx_usd_m, today=None):
    today = today or datetime.date.today()
    cur_i = _mi(today.isoformat())
    out = {}
    for mat in matieres:
        mid = mat["id"]
        meth, ids = MODELES.get(mid, (None, []))
        s = series[mat["main"]]
        base_unit = "€" + s["unit"][3:] if s["unit"].startswith("USD") else s["unit"]
        r = {"methode": meth, "indicateurs": ids, "unite": base_unit, "etat": "indisponible"}
        manquants = [k for k in ids if k not in ind_data]
        if not meth or manquants:
            r["raison"] = "Indicateurs indisponibles : " + ", ".join(manquants) if manquants else "Aucun modèle"
            out[mid] = r
            continue
        if meth == "direct":
            ind = ind_data[ids[0]]
            j = sorted(ind["jours"].items())
            if not j:
                out[mid] = r; continue
            r.update(etat="ok", fiabilite="directe", valeur=round(j[-1][1], 2), date=j[-1][0], bande_pct=0.0,
                     histo=[[d, round(v, 2)] for d, v in j[-60:]],
                     explication=f"Cotation du jour de « {ind['nom']} », {ind['marche']}, convertie en euros. Ce n'est pas une estimation.")
            tgt, _ = _cible(s, fx_usd_m)
            if tgt:
                bp = max(tgt)
                r["base"] = {"p": bp, "v": round(tgt[bp], 2)}
                r["var_base"] = round(100 * (r["valeur"] / tgt[bp] - 1), 2)
            out[mid] = r
            continue

        tgt, lisse = _cible(s, fx_usd_m)
        ind_mois = {k: ind_data[k]["mois"] for k in ids}
        months = sorted(p for p in tgt if _pm(_mi(p) - 1) in tgt)
        rows, ys, used = [], [], []
        for p in months:
            x = _ind_x(ind_mois, ids, _mi(p))
            if x is None:
                continue
            rows.append(x); ys.append(math.log(tgt[p] / tgt[_pm(_mi(p) - 1)])); used.append(p)
        if len(used) < 24:
            r["raison"] = f"Historique commun trop court ({len(used)} mois)"
            out[mid] = r
            continue
        X, Y = np.array(rows), np.array(ys)
        anchor = max(tgt)
        h = max(1, cur_i - _mi(anchor))
        # ---- contrôle rétrospectif au même horizon h
        errs, naive = [], []
        idx = {p: k for k, p in enumerate(used)}
        for t0 in used[-TEST_MOIS - h:-h] if len(used) > h else []:
            train = [k for k, p in enumerate(used) if _mi(p) <= _mi(t0)]
            if len(train) < 18:
                continue
            mdl = _fit(X[train], Y[train])
            pred, actual, ok = 0.0, 0.0, True
            for step in range(1, h + 1):
                p = _pm(_mi(t0) + step)
                if p not in idx:
                    ok = False; break
                pred += float(_pred(mdl, X[idx[p]][None, :])[0]); actual += Y[idx[p]]
            if ok:
                errs.append(abs(math.exp(pred) - math.exp(actual)) / math.exp(actual))
                naive.append(abs(1 - math.exp(actual)) / math.exp(actual))
        if len(errs) < 8:
            r["raison"] = "Pas assez de mois pour contrôler l'estimation"
            out[mid] = r
            continue
        mae, mae_n = float(np.mean(errs)), float(np.mean(naive))
        p80 = float(np.percentile(errs, 80))
        if mae <= 0.04 and mae <= 0.75 * mae_n:
            fia = "bonne"
        elif mae <= 0.08 and mae < 0.9 * mae_n:
            fia = "moyenne"
        else:
            fia = None
        r["controle"] = {"horizon_mois": h, "erreur_moy_pct": round(100 * mae, 1), "erreur_prix_inchange_pct": round(100 * mae_n, 1), "erreur_80_pct": round(100 * p80, 1), "mois_testes": len(errs)}
        r["base"] = {"p": anchor, "v": round(tgt[anchor], 4 if tgt[anchor] < 10 else 2), "lisse": lisse}
        if not fia:
            r["etat"] = "non_estimable"
            r["raison"] = (f"Au même horizon ({h} mois), l'estimation se serait trompée de {100 * mae:.1f} % en moyenne, "
                           f"contre {100 * mae_n:.1f} % en supposant le prix inchangé : pas assez fiable pour être affichée.")
            out[mid] = r
            continue
        mdl = _fit(X, Y)
        poids = mdl["b"] / mdl["sd"]  # élasticités (mois même, mois suivant)
        r["sensibilites"] = [{"indicateur": k, "mois_meme": round(float(poids[2 * n]), 3), "mois_suivant": round(float(poids[2 * n + 1]), 3)} for n, k in enumerate(ids)]

        def valeur_au(jour):
            ji = _mi(jour)
            cum = 0.0
            for i in range(_mi(anchor) + 1, ji + 1):
                courant = {k: _niveau_courant(ind_data[k], jour) for k in ids} if i == ji else None
                x = _ind_x(ind_mois, ids, i, courant)
                if x is None:
                    return None
                cum += float(_pred(mdl, x[None, :])[0])
            return tgt[anchor] * math.exp(cum)

        # dernier jour de cotation commun à tous les indicateurs quotidiens
        derniers = [max(ind_data[k]["jours"]) for k in ids if not ind_data[k].get("mensuel") and ind_data[k]["jours"]]
        jour = min(derniers) if derniers else today.isoformat()
        v = valeur_au(jour)
        if v is None:
            r["raison"] = "Indicateurs incomplets pour le mois en cours"
            out[mid] = r
            continue
        histo = []
        jours_ref = sorted(d for d in ind_data[[k for k in ids if not ind_data[k].get("mensuel")][0]]["jours"] if d <= jour)[-60:] if derniers else []
        for d in jours_ref:
            if _mi(d) > _mi(anchor):
                hv = valeur_au(d)
                if hv:
                    histo.append([d, round(hv, 4 if hv < 10 else 2)])
        r.update(etat="ok", fiabilite=fia, valeur=round(v, 4 if v < 10 else 2), date=jour, bande_pct=round(100 * p80, 1),
                 var_base=round(100 * (v / tgt[anchor] - 1), 2), histo=histo)
        out[mid] = r
    return out
