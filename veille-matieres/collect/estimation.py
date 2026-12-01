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

RIDGE = 1.0
FENETRE_JOURS = 20
TEST_MOIS = 24

# matière → (méthode, indicateurs)
MODELES = {  # indicateurs candidats ; le contrôle choisit lesquels garder (au plus 3)
    "papier": ("regression", ["cn_pate", "cn_offset", "ttf", "elec_be", "eurusd"]),
    "kraft": ("regression", ["cn_pate", "occ_uk", "ttf", "elec_be", "eurusd"]),
    "carton": ("regression", ["cn_pate", "occ_uk", "ttf", "elec_be"]),
    "carton_recycle": ("regression", ["occ_uk", "ttf", "elec_be", "cn_pate"]),
    "cellulose": ("regression", ["cn_pate", "brent", "eurusd", "ttf"]),
    "fibre_bois": ("regression", ["cn_pate", "elec_be", "ttf"]),
    "bois": ("regression", ["cn_pate", "brent", "eurusd"]),
    "bambou": ("regression", ["brent", "eurusd", "ttf"]),
    "osier": ("regression", ["brent", "eurusd", "ttf"]),
    "bagasse": ("regression", ["sucre", "brent", "eurusd"]),
    "amidon": ("regression", ["cn_amidon", "mais", "ttf", "eurusd"]),
    "pet": ("regression", ["cn_pet", "brent", "ttf", "eurusd"]),
    "pp": ("regression", ["cn_pp", "brent", "ttf", "eurusd"]),
    "ps": ("regression", ["cn_styrene", "brent", "ttf", "eurusd"]),
    "pebd": ("regression", ["cn_pe", "brent", "ttf", "eurusd"]),
    "pehd": ("regression", ["cn_pe", "brent", "ttf", "eurusd"]),
    "pla": ("regression", ["mais", "sucre", "eurusd"]),
    "verre": ("regression", ["cn_verre", "cn_soude", "ttf", "elec_be"]),
    "aluminium": ("direct", ["lme_al"]),
    "zinc": ("direct", ["lme_zn"]),
    "acier": ("regression", ["cn_hrc", "minerai", "ttf", "eurusd", "elec_be"]),
    "fer_blanc": ("regression", ["cn_hrc", "lme_sn", "minerai", "eurusd"]),
}


def _fr(x):
    return f"{x:.1f}".replace(".", ",")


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


def _lignes(tgt, ind_mois, ids, L, H):
    """(mois de départ, Δlog indicateurs décalés de L mois, Δlog cible sur H mois)."""
    rows = []
    for p in sorted(tgt):
        t0 = _mi(p); t1 = t0 + H
        if _pm(t1) not in tgt:
            continue
        x = []
        for k in ids:
            a, b = ind_mois[k].get(_pm(t1 - L)), ind_mois[k].get(_pm(t0 - L))
            if not (a and b):
                x = None; break
            x.append(math.log(a / b))
        if x is not None:
            rows.append((p, x, math.log(tgt[_pm(t1)] / tgt[p])))
    return rows


def _ajuste(rows):
    X = np.array([r[1] for r in rows]); Y = np.array([r[2] for r in rows])
    A = X.T @ X + RIDGE * 0.01 * len(Y) * np.eye(X.shape[1])
    return np.linalg.solve(A, X.T @ Y)


def _test(rows, H, debut, fin, w=1.0):
    """Rejoue l'estimation sur les cas [debut:fin] sans utiliser de donnée postérieure.
    w dose l'effet des indicateurs (1 = modèle plein, 0 = prix inchangé)."""
    errs, naive = [], []
    for i in range(max(0, len(rows) + debut), len(rows) + fin if fin else len(rows)):
        p0 = rows[i][0]
        train = [r for r in rows if _mi(r[0]) + H <= _mi(p0)]
        if len(train) < 18:
            continue
        b = _ajuste(train)
        pr, ac = w * float(np.array(rows[i][1]) @ b), rows[i][2]
        errs.append(abs(math.exp(pr) - math.exp(ac)) / math.exp(ac))
        naive.append(abs(1 - math.exp(ac)) / math.exp(ac))
    return errs, naive


DOSAGES = (0.25, 0.5, 0.75, 1.0)


def _selection(tgt, ind_mois, ids, H):
    """1. Choix (indicateurs, décalage, dosage) sur les 12 cas les plus anciens de la fenêtre de test.
    2. Mesure de l'erreur sur les 12 cas les plus récents, jamais vus lors du choix.
    3. Si le choix fait moins bien que « prix inchangé » sur ces 12 cas, on retient « prix inchangé »."""
    import itertools
    best = None
    for n in range(1, min(3, len(ids)) + 1):
        for sub in itertools.combinations(ids, n):
            for L in (0, 1, 2, 3):
                rows = _lignes(tgt, ind_mois, sub, L, H)
                if len(rows) < 42:
                    continue
                for w in DOSAGES:
                    e, nv = _test(rows, H, -24, -12, w)
                    if len(e) < 10:
                        break
                    score = np.mean(e) / max(np.mean(nv), 1e-9)
                    if best is None or score < best[0]:
                        best = (score, sub, L, w, rows)
    # erreur de « prix inchangé » sur les 12 derniers cas (toujours calculable si la série est assez longue)
    months = sorted(tgt)
    inch = [abs(1 - tgt[_pm(_mi(p) + H)] / tgt[p]) / (tgt[_pm(_mi(p) + H)] / tgt[p])
            for p in months if _pm(_mi(p) + H) in tgt][-12:]
    if len(inch) < 10:
        return None
    inch_mae, inch_p80 = float(np.mean(inch)), float(np.percentile(inch, 80))
    if best:
        _, sub, L, w, rows = best
        e, nv = _test(rows, H, -12, None, w)
        if len(e) >= 10 and np.mean(e) < np.mean(nv):
            return dict(methode="indicateurs", sub=sub, L=L, w=w, mae=float(np.mean(e)), mae_n=float(np.mean(nv)),
                        p80=float(np.percentile(e, 80)), n=len(e))
    return dict(methode="inchange", sub=(), L=0, w=0.0, mae=inch_mae, mae_n=inch_mae, p80=inch_p80, n=len(inch))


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
        anchor = max(tgt)
        h = max(1, cur_i - _mi(anchor))
        r["base"] = {"p": anchor, "v": round(tgt[anchor], 4 if tgt[anchor] < 10 else 2), "lisse": lisse}
        choix = _selection(tgt, ind_mois, ids, h)
        if not choix:
            r["raison"] = "Historique trop court pour mesurer l'erreur d'une approximation"
            out[mid] = r
            continue
        sub, L, w, mae, mae_n, p80 = choix["sub"], choix["L"], choix["w"], choix["mae"], choix["mae_n"], choix["p80"]
        r["controle"] = {"horizon_mois": h, "erreur_moy_pct": round(100 * mae, 1), "erreur_prix_inchange_pct": round(100 * mae_n, 1),
                         "erreur_80_pct": round(100 * p80, 1), "mois_testes": choix["n"], "decalage_mois": L, "dosage": w}
        if choix["methode"] == "indicateurs" and mae <= 0.04 and mae <= 0.75 * mae_n:
            fia = "bonne"
        elif choix["methode"] == "indicateurs" and mae <= 0.08 and mae <= 0.9 * mae_n:
            fia = "moyenne"
        else:
            fia = "faible"
        r["approche"] = choix["methode"]
        if choix["methode"] == "inchange":
            v = tgt[anchor]
            r.update(etat="ok", fiabilite=fia, valeur=round(v, 4 if v < 10 else 2), date=today.isoformat(), bande_pct=round(100 * p80, 1),
                     var_base=0.0, histo=[], decalage_mois=0, indicateurs=list(ids),
                     explication=(f"Aucun indicateur de marché n'a fait mieux, sur les 12 derniers mois testés, que de supposer le prix inchangé "
                                  f"depuis la dernière valeur officielle. L'approximation retenue est donc cette valeur ; sur {h} mois, "
                                  f"le prix réel s'en est écarté de {_fr(100 * mae)} % en moyenne."))
            out[mid] = r
            continue
        modeles = {}
        for k in range(1, h + 1):
            rows = _lignes(tgt, ind_mois, sub, L, k)
            if len(rows) >= 18:
                modeles[k] = w * _ajuste(rows)
        b = modeles.get(h)
        if b is None:
            r["raison"] = "Calibrage impossible à cet horizon"
            out[mid] = r
            continue
        r["indicateurs"] = list(sub)
        r["sensibilites"] = [{"indicateur": k, "effet_10pct": round(100 * (math.exp(float(b[n_]) * math.log(1.1)) - 1), 2)} for n_, k in enumerate(sub)]

        def valeur_au(jour):
            k = _mi(jour) - _mi(anchor)
            if k < 1 or k not in modeles:
                return None
            t1 = _mi(jour)
            x = []
            for kk in sub:
                m = ind_mois[kk]
                a = _niveau_courant(ind_data[kk], jour) if L == 0 else m.get(_pm(t1 - L))
                b0 = m.get(_pm(_mi(anchor) - L))
                if not (a and b0):
                    return None
                x.append(math.log(a / b0))
            return tgt[anchor] * math.exp(float(np.array(x) @ modeles[k]))

        derniers = [max(ind_data[k]["jours"]) for k in sub if not ind_data[k].get("mensuel") and ind_data[k]["jours"]]
        jour = min(derniers) if derniers else today.isoformat()
        if _mi(jour) < cur_i:
            jour = today.isoformat() if L >= 1 else jour
        v = valeur_au(jour)
        if v is None:
            r["raison"] = "Indicateurs incomplets pour le mois en cours"
            out[mid] = r
            continue
        histo = []
        ref = [k for k in sub if not ind_data[k].get("mensuel")]
        jours_ref = sorted(d for d in ind_data[ref[0]]["jours"] if d <= jour)[-60:] if ref else []
        for d in jours_ref:
            hv = valeur_au(d)
            if hv:
                histo.append([d, round(hv, 4 if hv < 10 else 2)])
        if not histo or histo[-1][0] != jour:
            histo.append([jour, round(v, 4 if v < 10 else 2)])
        r.update(etat="ok", fiabilite=fia, valeur=round(v, 4 if v < 10 else 2), date=jour, bande_pct=round(100 * p80, 1),
                 var_base=round(100 * (v / tgt[anchor] - 1), 2), histo=histo, decalage_mois=L)
        out[mid] = r
    return out
