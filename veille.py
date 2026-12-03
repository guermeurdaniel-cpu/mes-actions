# -*- coding: utf-8 -*-
"""
veille.py — Controle quotidien de la strategie (regles.md, cibles.txt).

Lance chaque jour ouvre apres la cloture par .github/workflows/veille.yml.
Aucune IA ici : uniquement des mesures et des comparaisons a des seuils ecrits.

Ce que le script mesure :
  1. la repartition actions / defensif du patrimoine consolide (livrets compris)
     et son ecart a la cible ;
  2. la baisse du MSCI World (WPEA.PA) depuis son plus haut sur un an, et le
     palier de forte baisse correspondant ;
  3. la part d emergents dans la poche actions, la part d unites de compte de
     l assurance vie, le cumul des versements PEA ;
  4. les lignes individuelles : poids, mouvement du jour ;
  5. la liste des « bonnes affaires » candidates (univers de telemesure-zone-euro) ;
  6. les signaux de fond : ecart emergents / monde, euro-dollar, et l inflation
     zone euro a titre d information (matieres premieres abandonnees le 03/12/2026) ;
  7. le rappel du versement mensuel ;
  8. le journal des avis sur les bonnes affaires (suivi/journal-avis.csv) :
     performance de chaque valeur depuis l avis, comparee au MSCI World.

Ce qu il ecrit :
  rapports/derniere.md              le rapport du jour (lu par Claude chaque soir)
  rapports/veille-AAAA-MM-JJ.md     archive
  rapports/signaux.csv              historique des signaux (une ligne par jour)
  rapports/candidats.json           candidats du jour, pour reperer les nouveaux

Telegram : un message s il y a au moins une alerte ou une bonne affaire achetable
(delai atteint), avec un petit tableau PER / dividende.
Chaque bloc est protege : une source indisponible est signalee dans le rapport
sans arreter le reste.
"""

import csv
import datetime
import html
import json
import os
import re
import urllib.request
from zoneinfo import ZoneInfo

from curl_cffi import requests as creq

import supports as supports_mod
import patrimoine as pat

# Date de Paris, pas celle du serveur (UTC) : un lancement de GitHub retarde apres
# minuit UTC ne doit pas produire un rapport date du lendemain (incident du 24/11/2026).
AUJ = datetime.datetime.now(ZoneInfo("Europe/Paris")).date()
JOUR = AUJ.isoformat()
DOSSIER = "rapports"
URL_ZE = "https://raw.githubusercontent.com/guermeurdaniel-cpu/telemesure-zone-euro/main/"
CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval=1d"
# Inflation zone euro (IPCH, glissement annuel). Corrige le 02/12/2026 : depuis
# janvier 2026 (passage a la nomenclature ECOICOP 2 et entree de la Bulgarie),
# Eurostat ne met plus a jour prc_hicp_manr (arrete a 2025-12) ni la BCE son jeu
# ICP. Le script lisait ces series figees et voyait l inflation "perimee" depuis
# des mois. Depuis le 03/12/2026 (matieres premieres abandonnees), l inflation
# n est plus qu une information du rapport.
# Sources essayees dans l ordre ; on garde le mois le plus recent. Les deux
# anciennes restent en dernier recours, sans risque : elles sont figees en 2025.
EUROSTAT_API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
BCE_API = "https://data-api.ecb.europa.eu/service/data/"
SOURCES_INFLATION = [
    ("Eurostat", EUROSTAT_API + "prc_hicp_minr?format=JSON&geo=EA&coicop18=TOTAL&unit=RCH_A&lastTimePeriod=1"),
    ("Eurostat EA21", EUROSTAT_API + "prc_hicp_minr?format=JSON&geo=EA21&coicop18=TOTAL&unit=RCH_A&lastTimePeriod=1"),
    ("BCE", BCE_API + "HICP/M.U2.N.000000.4D0.ANR?lastNObservations=1&format=jsondata"),
    ("Eurostat ancien", EUROSTAT_API + "prc_hicp_manr?format=JSON&geo=EA&coicop=CP00&lastTimePeriod=1"),
    ("BCE ancien", BCE_API + "ICP/M.U2.N.000000.4.ANR?lastNObservations=1&format=jsondata"),
]
# Retard normal : le chiffre du mois M sort (estimation rapide) vers le 1er du
# mois M+1. Au-dela de 2 mois d ecart, la donnee est perimee : la source est cassee.
INFLATION_RETARD_MAX = 2
# Emergents : PAEEM (emergents larges, environ 24 pays) remplace PAASI (Asie
# emergente seule) le 03/12/2026, comme ETF de reference et de versement.
SYM_MONDE, SYM_EM, SYM_CHANGE = "WPEA.PA", "PAEEM.PA", "EURUSD=X"
SYM_EU = "PCEU.PA"
JOURNAL_AVIS = os.path.join("suivi", "journal-avis.csv")
PERSISTANCE = 20   # jours de bourse pour qu un signal de fond soit "confirme"


# ----------------------------------------------------------------------------
#  Lecture des cibles
# ----------------------------------------------------------------------------
def lire_cibles(chemin="cibles.txt"):
    c = {}
    with open(chemin, encoding="utf-8") as f:
        for brut in f:
            ligne = brut.split("#", 1)[0].strip()
            if "=" not in ligne:
                continue
            k, v = (x.strip() for x in ligne.split("=", 1))
            c[k] = float(v.replace(",", "."))
    return c


# ----------------------------------------------------------------------------
#  Sources de donnees
# ----------------------------------------------------------------------------
def serie_yahoo(sym, rng="1y"):
    """[(date, cloture), ...] tries, ou [] si echec."""
    try:
        r = creq.get(CHART.format(sym=sym, rng=rng), impersonate="chrome", timeout=25)
        res = r.json()["chart"]["result"][0]
        off = res["meta"].get("gmtoffset", 0) or 0
        ts = res.get("timestamp") or []
        cl = res["indicators"]["quote"][0]["close"]
        pts = []
        for t, v in zip(ts, cl):
            if v is not None:
                pts.append((datetime.datetime.utcfromtimestamp(t + off).date(), float(v)))
        return pts
    except Exception as e:
        print("  Yahoo KO %s : %s" % (sym, e))
        return []


def lire_json_url(url):
    req = urllib.request.Request(url, headers={"User-Agent": "mes-actions-veille"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read().decode("utf-8"))


def retard_mois(mois):
    """Ecart en mois entre aujourd hui et un mois 'AAAA-MM'."""
    return (AUJ.year - int(mois[:4])) * 12 + AUJ.month - int(mois[5:7])


def _lire_eurostat(d):
    """Derniere valeur d une reponse JSON-stat d Eurostat (une seule serie)."""
    idx = d["dimension"]["time"]["category"]["index"]
    for mois in sorted(idx, key=lambda k: idx[k], reverse=True):
        v = d["value"].get(str(idx[mois]))
        if v is not None:
            return mois.replace("M", "-"), float(v)   # "2026M11" ou "2026-11"
    raise ValueError("aucune valeur")


def _lire_bce(d):
    """Derniere valeur d une reponse SDMX-JSON de la BCE."""
    serie = list(d["dataSets"][0]["series"].values())[0]["observations"]
    cle = sorted(serie.keys(), key=int)[-1]
    mois = d["structure"]["dimensions"]["observation"][0]["values"][int(cle)]["id"]
    return mois, float(serie[cle][0])


def inflation_zone_euro(hist):
    """IPCH zone euro, glissement annuel. Renvoie un dict :
      valeur, mois, source  -> dernier chiffre utilisable (valeur None si aucun) ;
      direct                -> True si lu aujourd hui a une source a jour ;
      pannes                -> liste des sources en echec ou figees, pour le rapport.
    Si aucune source n est a jour, reprend le dernier chiffre de signaux.csv
    tant qu il n est pas perime."""
    trouves, pannes = [], []
    for nom, url in SOURCES_INFLATION:
        try:
            d = lire_json_url(url)
            mois, v = (_lire_eurostat if nom.startswith("Eurostat") else _lire_bce)(d)
            trouves.append((mois, v, nom))
            if retard_mois(mois) > INFLATION_RETARD_MAX and "ancien" not in nom:
                pannes.append("%s figee a %s" % (nom, mois))
        except Exception as e:
            print("  Inflation %s KO : %s" % (nom, e))
            if "ancien" not in nom:
                pannes.append("%s injoignable" % nom)
    if trouves:
        # Mois le plus recent ; a egalite, la premiere source de la liste.
        mois, v, src = max(trouves, key=lambda t: t[0])
        if retard_mois(mois) <= INFLATION_RETARD_MAX:
            return dict(valeur=v, mois=mois, source=src, direct=True, pannes=pannes)
        print("  Inflation perimee (%s, %s)" % (mois, src))
    # Repli : dernier chiffre connu de l historique, s il est encore a jour.
    for r in reversed(hist):
        m, v = r.get("inflation_mois") or "", r.get("inflation") or ""
        if m and v:
            if retard_mois(m) <= INFLATION_RETARD_MAX:
                return dict(valeur=float(v), mois=m, source="repris du %s" % r["date"],
                            direct=False, pannes=pannes)
            break
    return dict(valeur=None, mois=max(t[0] for t in trouves) if trouves else None, source=None,
                direct=False, pannes=pannes)


def perf(pts, jours_bourse):
    """Performance sur les n dernieres seances (ou depuis le debut si moins)."""
    if len(pts) < 2:
        return None
    i = max(0, len(pts) - 1 - jours_bourse)
    return pts[-1][1] / pts[i][1] - 1


# ----------------------------------------------------------------------------
#  Portefeuille
# ----------------------------------------------------------------------------
def valoriser(series):
    """Valeur du jour de chaque support : liste de dict, plus le fonds euros."""
    intit = supports_mod.par_intitule(pat.SUPPORTS)
    quant = pat.lire_apports(intit)
    mvts = pat.lire_mouvements(intit)
    with open("nav.json", encoding="utf-8") as f:
        nav = json.load(f)
    lignes, manquants = [], []
    for s in pat.SUPPORTS:
        cle, q = s["cle"], quant.get(s["cle"], 0.0)
        if not q:
            continue
        v, var_jour = None, None
        if s["source"] == "fixe":
            v = supports_mod.valeur_livret(s["taux"], mvts.get(cle, []), JOUR)
        elif s["source"] == "yahoo":
            pts = series.get(cle) or serie_yahoo(cle, "1mo")
            series[cle] = pts
            if pts:
                v = q * pts[-1][1]
                if len(pts) >= 2:
                    var_jour = pts[-1][1] / pts[-2][1] - 1
            elif nav.get(cle, {}).get("value") is not None:
                v = q * float(nav[cle]["value"])
        else:
            if nav.get(cle, {}).get("value") is not None:
                v = q * float(nav[cle]["value"])
        if v is None:
            manquants.append(s["nom"])
            continue
        individuelle = (s["source"] == "yahoo" and s["actions"] >= 1.0
                        and not s["nom"].upper().startswith("ETF"))
        lignes.append(dict(nom=s["nom"], cle=cle, env=s["enveloppe"], valeur=v,
                           actions=s["actions"], geo=s["geo"], var_jour=var_jour,
                           individuelle=individuelle, fixe=(s["source"] == "fixe")))
    return lignes, pat.lire_fonds_euros(), manquants, mvts


def cumul_versements_pea():
    """Somme des achats moins ventes au prix du journal, enveloppe PEA. Approximatif :
    les lignes d ancrage du 16/06/2026 sont des valorisations, pas des versements."""
    env = dict((s["nom"], s["enveloppe"]) for s in pat.SUPPORTS)
    total = 0.0
    with open("apports.csv", encoding="utf-8-sig") as f:
        for brut in f:
            l = brut.strip()
            if not l or l.startswith("#"):
                continue
            c = l.split(";")
            if len(c) < 4 or env.get(c[1].strip()) != "PEA":
                continue
            q, p = pat.nombre_fr(c[2]), pat.nombre_fr(c[3])
            if q is not None and p is not None:
                total += q * p
    return total


# ----------------------------------------------------------------------------
#  Bonnes affaires
# ----------------------------------------------------------------------------
def candidats(cib):
    """Valeurs saines en forte baisse, a partir de telemesure-zone-euro."""
    data = lire_json_url(URL_ZE + "data.json")
    fond = lire_json_url(URL_ZE + "analyse/fondamentaux.json")
    fiches = fond.get("fiches", {})
    date_fiches = (fond.get("generated") or "")[:10]
    out, sans_fiche = [], 0
    for a in data.get("series", []):
        if not a.get("mk") or a.get("src") != "yahoo":
            continue
        pts = [(datetime.datetime.utcfromtimestamp(x / 1000).date(), y)
               for x, y in zip(a["x"], a["y"]) if y is not None]
        if len(pts) < 20:
            continue
        i_max = max(range(len(pts)), key=lambda i: pts[i][1])
        baisse = 1 - pts[-1][1] / pts[i_max][1]
        if baisse < cib["ba_baisse_min"]:
            continue
        f = fiches.get(a["tk"])
        if not f:
            sans_fiche += 1
            continue
        if (f.get("sector") or "") == "Financial Services":
            continue
        ebitda = f.get("ebitda") or 0
        dette_nette = (f.get("totalDebt") or 0) - (f.get("totalCash") or 0)
        lev = dette_nette / ebitda if ebitda > 0 else None
        fcf, marge, roe = f.get("freeCashflow"), f.get("operatingMargins"), f.get("returnOnEquity")
        sain = (lev is not None and lev < cib["ba_dette_ebitda_max"]
                and fcf is not None and fcf > 0
                and marge is not None and marge > cib["ba_marge_op_min"]
                and roe is not None and roe > cib["ba_rentabilite_min"])
        if not sain:
            continue
        # Choc = derniere seance ou le titre a perdu 10 % ou plus sur 5 seances ;
        # a defaut, la date du plus haut. Le delai d un mois court depuis ce choc.
        choc = pts[i_max][0]
        for i in range(max(i_max, 5), len(pts)):
            if pts[i][1] / pts[i - 5][1] - 1 <= -0.10:
                choc = pts[i][0]
        jours = (pts[-1][0] - choc).days
        # Cours du jour : cours de la fiche (date de l analyse mensuelle) corrige de
        # la variation de la courbe depuis (la courbe de data.json est en base 100).
        prix = f.get("regularMarketPrice")
        if prix and date_fiches:
            avant = [y for d, y in pts if d.isoformat() <= date_fiches]
            if avant and avant[-1]:
                prix = prix * pts[-1][1] / avant[-1]
        def ratio(num, den):
            return num / den if (num and den and den > 0) else None
        per = ratio(prix, f.get("trailingEps"))
        per_att = ratio(prix, f.get("forwardEps"))
        rdt = ratio(f.get("dividendRate"), prix) if f.get("dividendRate") else 0.0
        out.append(dict(tk=a["tk"], nom=a["name"], baisse=baisse, jours=jours, choc=choc.isoformat(),
                        delai_ok=jours >= cib["ba_delai_jours"],
                        lev=lev, marge=marge, roe=roe, pf=a.get("pf"),
                        per=per, per_att=per_att, rdt=rdt, prix=prix))
    out.sort(key=lambda c: -c["baisse"])
    return out, sans_fiche


# ----------------------------------------------------------------------------
#  Journal des avis sur les bonnes affaires (regles.md §5)
# ----------------------------------------------------------------------------
def _cours_au(pts, jour):
    """Premier cours a la date donnee ou apres (None si aucun)."""
    for d, v in pts:
        if d >= jour:
            return v
    return None


def bilan_journal(monde):
    """Section du rapport : pour chaque avis note par Claude dans
    suivi/journal-avis.csv (date;valeur;ticker;avis;cours;catalyseur), la
    performance de la valeur depuis l avis et celle du MSCI World (WPEA) sur la
    meme periode, puis la moyenne de l ecart par type d avis. Un avis « acheter »
    est utile si la valeur bat le MSCI World ; un avis « eviter » si elle fait
    moins bien. Bilan a lire a la revue mensuelle, sans conclusion avant 12 mois."""
    r = ["## Journal des avis (bonnes affaires)"]
    if not os.path.exists(JOURNAL_AVIS):
        return r + ["- Journal vide."]
    try:
        with open(JOURNAL_AVIS, encoding="utf-8") as f:
            avis = [a for a in csv.DictReader(f, delimiter=";") if a.get("date") and a.get("ticker")]
    except Exception as e:
        return r + ["- Journal illisible (%s)." % e]
    if not avis:
        return r + ["- Journal vide."]
    monde_long = serie_yahoo(SYM_MONDE, "2y") or monde
    series, ecarts, lignes = {}, {}, []
    for a in avis:
        tk = a["ticker"].strip()
        if tk not in series:
            series[tk] = serie_yahoo(tk, "2y")
        try:
            jour = datetime.date.fromisoformat(a["date"].strip())
        except ValueError:
            continue
        pts = series[tk]
        v0, m0 = _cours_au(pts, jour), _cours_au(monde_long, jour)
        if not pts or not v0 or not m0 or not monde_long:
            lignes.append("- %s %s (%s) : cours indisponible" % (a["date"], a.get("valeur", tk), a.get("avis", "")))
            continue
        pv, pm = pts[-1][1] / v0 - 1, monde_long[-1][1] / m0 - 1
        nature = (a.get("avis") or "").strip().lower().split(" ")[0]
        ecarts.setdefault(nature, []).append(pv - pm)
        lignes.append("- %s %s : %s ; depuis %s, MSCI World %s, ecart %s (%d jours)"
                      % (a["date"], a.get("valeur", tk), a.get("avis", ""), pc(pv, True), pc(pm, True),
                         pts_txt(pv - pm), (AUJ - jour).days))
    moyennes = ["- Moyenne des avis « %s » (%d) : ecart au MSCI World %s"
                % (nature, len(e), pts_txt(sum(e) / len(e))) for nature, e in sorted(ecarts.items())]
    return r + moyennes + lignes[-20:]   # les 20 avis les plus recents


# ----------------------------------------------------------------------------
#  Temoin de la poche bonnes affaires (regles.md §5)
# ----------------------------------------------------------------------------
TEMOIN_SEUIL = -0.10     # fermeture de la poche si elle fait 10 points de moins que WPEA
TEMOIN_FENETRE = 1095    # 3 ans glissants, en jours


def temoin_poche(lignes_indiv):
    """Compare la poche d actions individuelles a un portefeuille temoin qui
    aurait achete (ou vendu) le meme montant de WPEA aux memes dates.

    lignes_indiv : supports individuels [dict(nom, cle, env)] ; la poche compte
    les lignes hors PEG (Airbus du PEG est de l actionnariat salarie, montre a
    part). Mouvements lus dans apports.csv (les lignes sans prix sont ignorees ;
    les ancrages du 16/06/2026 valent achat a la valeur du jour).
    Fenetre : 3 ans glissants. Les mouvements anterieurs au debut de la fenetre
    sont remplaces par la valeur de la ligne a cette date, le temoin partant du
    meme montant.
    Renvoie (lignes du rapport, ecart de la poche en fraction, debut de mesure)."""
    debut_fenetre = AUJ - datetime.timedelta(days=TEMOIN_FENETRE)
    noms = dict((s["nom"], s) for s in lignes_indiv)
    flux = {}
    with open("apports.csv", encoding="utf-8-sig") as f:
        for brut in f:
            l = brut.strip()
            if not l or l.startswith("#"):
                continue
            c = l.split(";")
            if len(c) < 4 or c[1].strip() not in noms:
                continue
            q, p = pat.nombre_fr(c[2]), pat.nombre_fr(c[3])
            if q is None or p is None:
                continue
            try:
                d = datetime.date.fromisoformat(c[0].strip())
            except ValueError:
                continue
            flux.setdefault(c[1].strip(), []).append((d, q, p))
    r = ["## Temoin de la poche bonnes affaires (contre WPEA, 3 ans glissants)"]
    if not flux:
        return r + ["- Aucun achat d action individuelle dans apports.csv."], None, None
    monde = serie_yahoo(SYM_MONDE, "5y")
    if not monde:
        return r + ["- Serie WPEA indisponible : temoin non calcule."], None, None
    tot = dict(reel=0.0, tem=0.0, base=0.0)
    debut_mesure = None
    for nom, mv in sorted(flux.items()):
        s = noms[nom]
        pts = serie_yahoo(s["cle"], "5y")
        if not pts:
            r.append("- %s : cours indisponible" % nom)
            continue
        mv.sort()
        qte, tem, base = 0.0, 0.0, 0.0   # parts reelles, parts de WPEA du temoin, capital engage
        anciens = [m for m in mv if m[0] <= debut_fenetre]
        if anciens:
            qte = sum(m[1] for m in anciens)
            v0 = qte * (_cours_au(pts, debut_fenetre) or anciens[-1][2])
            tem = v0 / _cours_au(monde, debut_fenetre)
            base = v0
            debut = debut_fenetre
        else:
            debut = mv[0][0]
        for d, q, p in mv:
            if d <= debut_fenetre:
                continue
            m = _cours_au(monde, d) or monde[-1][1]
            qte += q
            tem += q * p / m
            if q > 0:
                base += q * p
        v_reel, v_tem = qte * pts[-1][1], tem * monde[-1][1]
        if base <= 0:
            continue
        ecart = (v_reel - v_tem) / base
        r.append("- %s (%s) : %s, temoin WPEA %s, ecart %s depuis le %s%s"
                 % (nom, s["env"], eur(v_reel), eur(v_tem), pts_txt(ecart),
                    debut.strftime("%d/%m/%Y"), " (hors poche)" if s["env"] == "PEG" else ""))
        if s["env"] != "PEG":
            tot["reel"] += v_reel
            tot["tem"] += v_tem
            tot["base"] += base
            debut_mesure = min(debut_mesure or debut, debut)
    if tot["base"] <= 0:
        return r, None, None
    ecart = (tot["reel"] - tot["tem"]) / tot["base"]
    r.insert(1, "- Poche (hors PEG) : %s, temoin WPEA %s, ecart %s sur %s engages, depuis le %s "
                "(fermeture si ecart sous %s sur 3 ans glissants)"
             % (eur(tot["reel"]), eur(tot["tem"]), pts_txt(ecart), eur(tot["base"]),
                debut_mesure.strftime("%d/%m/%Y"), pts_txt(TEMOIN_SEUIL)))
    return r, ecart, debut_mesure


# ----------------------------------------------------------------------------
#  Historique des signaux
# ----------------------------------------------------------------------------
CHAMPS = ["date", "part_actions", "cible", "palier", "baisse_monde", "part_em",
          "uc_av", "sig_em", "inflation", "nb_candidats", "inflation_mois",
          "inflation_src", "temoin"]


def lire_historique():
    chemin = os.path.join(DOSSIER, "signaux.csv")
    if not os.path.exists(chemin):
        return []
    with open(chemin, encoding="utf-8") as f:
        return [r for r in csv.DictReader(f, delimiter=";") if r.get("date") != JOUR]


def ecrire_historique(hist, ligne):
    chemin = os.path.join(DOSSIER, "signaux.csv")
    hist = hist + [ligne]
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CHAMPS, delimiter=";")
        w.writeheader()
        for r in hist:
            w.writerow(dict((k, r.get(k, "")) for k in CHAMPS))


def jours_consecutifs(hist, champ, valeur_du_jour):
    """Nombre de seances consecutives (aujourd hui compris) ou le signal vaut la meme
    chose, non nulle."""
    if not valeur_du_jour or valeur_du_jour == "0":
        return 0
    n = 1
    for r in reversed(hist):
        if r.get(champ) == str(valeur_du_jour):
            n += 1
        else:
            break
    return n


# ----------------------------------------------------------------------------
#  Utilitaires d affichage
# ----------------------------------------------------------------------------
def pc(x, signe=False):
    if x is None:
        return "n.d."
    s = ("%+.1f %%" if signe else "%.1f %%") % (100 * x)
    return s.replace(".", ",")


def pts_txt(x):
    return "n.d." if x is None else ("%+.1f points" % (100 * x)).replace(".", ",")


def levier_txt(lev):
    return "tresorerie nette" if lev < 0 else ("dette/EBITDA %.1f" % lev).replace(".", ",")


def eur(x):
    return ("{:,.0f} EUR".format(x)).replace(",", " ")


def per_txt(x):
    return "n.d." if x is None else ("%.1f" % x).replace(".", ",")


def tableau_achetables(cand):
    """Petit tableau a chasse fixe des candidates dont le delai est atteint."""
    lignes = ["%-12s %6s %5s %5s %5s" % ("Valeur", "Baisse", "PER", "PERa", "Div")]
    for c in cand:
        if not c["delai_ok"]:
            continue
        lignes.append("%-12s %6s %5s %5s %5s" % (
            c["nom"][:12], ("%.0f%%" % (-100 * c["baisse"])),
            per_txt(c["per"])[:5], per_txt(c["per_att"])[:5],
            ("n.d." if c["rdt"] is None else ("%.1f%%" % (100 * c["rdt"])).replace(".", ","))))
    return lignes if len(lignes) > 1 else []


def est_jour_versement(cib):
    """Le 5 du mois, ou le premier jour ouvre suivant si le 5 tombe un week-end."""
    j = int(cib["jour_versement"])
    d = AUJ.replace(day=j)
    while d.weekday() >= 5:
        d += datetime.timedelta(days=1)
    return AUJ == d


def lancement_du_soir():
    """Vrai si le workflow a ete declenche par la demande de la tache du soir
    (commit de rapports/demande.txt, message « demande de veille ... »)."""
    try:
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
            ev = json.load(f)
        return (ev.get("head_commit") or {}).get("message", "").startswith("demande de veille")
    except Exception:
        return False


def telegram(texte, html_mode=False):
    """Envoi en morceaux de 3 800 caracteres. En mode HTML, le texte doit deja etre
    echappe, et les morceaux sont coupes entre deux blocs (jamais dans un <pre>)."""
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("  Telegram : secrets absents, message non envoye")
        return
    blocs, courant = [], ""
    for bloc in texte.split("\n\n"):
        if courant and len(courant) + len(bloc) + 2 > 3800:
            blocs.append(courant)
            courant = ""
        courant = (courant + "\n\n" + bloc) if courant else bloc
    if courant:
        blocs.append(courant)
    for morceau in blocs:
        donnees = {"chat_id": chat, "text": morceau[:4000]}
        if html_mode:
            donnees["parse_mode"] = "HTML"
        try:
            r = creq.post("https://api.telegram.org/bot%s/sendMessage" % tok,
                          data=donnees, timeout=20)
            print("  Telegram : HTTP %s" % r.status_code)
        except Exception as e:
            print("  Telegram KO : %s" % e)


# ----------------------------------------------------------------------------
#  Programme principal
# ----------------------------------------------------------------------------
def main():
    cib = lire_cibles()
    os.makedirs(DOSSIER, exist_ok=True)
    hist = lire_historique()
    veille = hist[-1] if hist else {}
    alertes, sections, ko = [], [], []
    # Rapport du jour deja ecrit par un lancement planifie (qui a envoye le message) ?
    rapport_deja_fait = os.path.exists(os.path.join(DOSSIER, "veille-%s.md" % JOUR))

    # --- Series de reference
    series = {}
    for sym in (SYM_MONDE, SYM_EM, SYM_CHANGE, SYM_EU):
        series[sym] = serie_yahoo(sym, "1y")

    # --- Fraicheur des cours : la derniere seance de WPEA doit etre celle du jour.
    # Sinon (lancement retarde dans la nuit, jour ferie, Yahoo en retard), les
    # variations du jour sont fausses : pas d alerte de mouvement, pas de Telegram.
    date_cours = series[SYM_MONDE][-1][0] if series[SYM_MONDE] else None
    cours_du_jour = date_cours == AUJ
    if not cours_du_jour:
        ko.append("cours Yahoo du %s, pas du jour : variations du jour non fiables, "
                  "alertes de mouvement et Telegram suspendus"
                  % (date_cours.strftime("%d/%m/%Y") if date_cours else "inconnu"))

    # --- 1. Repartition
    lignes, fonds_euros, manquants, _ = valoriser(series)
    if manquants:
        ko.append("supports sans valeur : " + ", ".join(manquants))
    total = sum(l["valeur"] for l in lignes) + fonds_euros
    actions = sum(l["valeur"] * l["actions"] for l in lignes)
    part_act = actions / total if total else 0

    # --- 2. Forte baisse
    monde = series[SYM_MONDE]
    baisse_monde, palier = None, 0
    if monde:
        haut = max(v for _, v in monde)
        baisse_monde = 1 - monde[-1][1] / haut
        for k in (3, 2, 1):
            if baisse_monde >= cib["baisse_palier_%d" % k]:
                palier = k
                break
    else:
        ko.append("serie WPEA indisponible : paliers de baisse non evalues")
    cible = cib["cible_palier_%d" % palier] if palier else cib["actions"]
    ecart = part_act - cible
    palier_veille = int(veille.get("palier") or 0)
    if palier > palier_veille:
        alertes.append("FORTE BAISSE : MSCI World a %s de son plus haut 1 an -> palier %d, "
                       "nouvelle cible actions %s. A appliquer maintenant (regles §2)."
                       % (pc(-baisse_monde, True), palier, pc(cible)))
    elif palier < palier_veille:
        alertes.append("Le MSCI World est remonte : palier %d -> %d (baisse %s). Retour vers "
                       "65/35 par les versements, sans vente." % (palier_veille, palier, pc(-baisse_monde, True)))
    if abs(ecart) > cib["bande"]:
        alertes.append("Repartition hors bande : actions %s pour une cible de %s (%s). "
                       "Reorienter les prochains versements." % (pc(part_act), pc(cible), pts_txt(ecart)))

    # --- 3. Emergents, Europe, assurance vie, PEA
    em = sum(l["valeur"] * l["actions"] * l["geo"].get("em", 0) for l in lignes)
    part_em = em / actions if actions else 0
    # Comme pour l Europe : un retard sur la cible se rattrape par les versements et
    # figure dans le rapport ; alerte seulement si la cible est depassee de plus de
    # la bande (il faut alors reduire PAEEM dans les versements).
    if part_em > cib["emergents"] + cib["emergents_bande"]:
        alertes.append("Emergents a %s de la poche actions, au-dessus de la cible %s : "
                       "reduire la part de PAEEM dans les versements." % (pc(part_em), pc(cib["emergents"])))
    eu_tot = sum(l["valeur"] * l["actions"] * l["geo"].get("euro", 0) for l in lignes)
    part_eu_tot = eu_tot / actions if actions else 0
    eu = sum(l["valeur"] for l in lignes if l["cle"] == "PCEU.PA")
    part_eu = eu / actions if actions else 0
    if part_eu_tot > cib["europe"] + cib["europe_bande"]:
        alertes.append("Europe a %s de la poche actions, au-dessus de la cible %s : "
                       "reduire la part de PCEU dans les versements." % (pc(part_eu_tot), pc(cib["europe"])))
    av_uc = sum(l["valeur"] for l in lignes if l["env"] == "AV" and not l["fixe"])
    av_tot = sum(l["valeur"] for l in lignes if l["env"] == "AV") + fonds_euros
    uc_av = av_uc / av_tot if av_tot else 0
    if uc_av < cib["uc_av_min"] or uc_av > cib["uc_av_max"] + 0.02:
        alertes.append("Assurance vie : unites de compte a %s (fourchette %s - %s)."
                       % (pc(uc_av), pc(cib["uc_av_min"]), pc(cib["uc_av_max"])))
    pea_verse = cumul_versements_pea()
    if pea_verse >= cib["alerte_plafond_pea"] * cib["plafond_pea"]:
        alertes.append("PEA : environ %s verses, plus de 90 %% du plafond." % eur(pea_verse))

    # --- 4. Lignes individuelles
    indiv = [l for l in lignes if l["individuelle"]]
    poids_indiv = sum(l["valeur"] for l in indiv) / actions if actions else 0
    if poids_indiv > cib["poche_bonnes_affaires_max"]:
        alertes.append("Actions individuelles : %s de la poche actions (plafond %s)."
                       % (pc(poids_indiv), pc(cib["poche_bonnes_affaires_max"])))
    lignes_txt = []
    for l in sorted(indiv, key=lambda x: -x["valeur"]):
        poids = l["valeur"] / total if total else 0
        lignes_txt.append("- %s (%s) : %s, %s du patrimoine, jour %s"
                          % (l["nom"], l["env"], eur(l["valeur"]), pc(poids), pc(l["var_jour"], True)))
        if (cours_du_jour and l["var_jour"] is not None
                and abs(l["var_jour"]) >= cib["ligne_mouvement_jour"]):
            alertes.append("%s a bouge de %s aujourd hui : analyse a faire ce soir."
                           % (l["nom"], pc(l["var_jour"], True)))
        if poids > cib["ligne_individuelle_max"]:
            alertes.append("%s pese %s du patrimoine (plafond %s)."
                           % (l["nom"], pc(poids), pc(cib["ligne_individuelle_max"])))

    # Temoin de la poche (regles.md §5) : alerte le jour ou l ecart passe sous le
    # seuil, puis a chaque jour de versement tant qu il y reste.
    temoin_txt, temoin_ecart = [], None
    try:
        supports_indiv = [dict(nom=s["nom"], cle=s["cle"], env=s["enveloppe"]) for s in pat.SUPPORTS
                          if s["source"] == "yahoo" and s["actions"] >= 1.0
                          and not s["nom"].upper().startswith("ETF")]
        temoin_txt, temoin_ecart, temoin_debut = temoin_poche(supports_indiv)
    except Exception as e:
        ko.append("temoin de la poche bonnes affaires non calcule (%s)" % e)
    if temoin_ecart is not None and temoin_ecart <= TEMOIN_SEUIL:
        hier = veille.get("temoin") or ""
        passage = not hier or float(hier) > TEMOIN_SEUIL
        if passage or est_jour_versement(cib):
            trois_ans = (AUJ - temoin_debut).days >= TEMOIN_FENETRE
            alertes.append("Temoin : la poche bonnes affaires fait %s de moins que WPEA. %s (regles §5)."
                           % (pts_txt(-temoin_ecart).lstrip("+"),
                              "Sur 3 ans glissants : fermer la poche et reverser dans le coeur"
                              if trois_ans else
                              "Mesure depuis le %s, moins de 3 ans : pas encore de fermeture, a examiner"
                              % temoin_debut.strftime("%d/%m/%Y")))

    # --- 5. Bonnes affaires
    cand, sans_fiche = [], 0
    try:
        cand, sans_fiche = candidats(cib)
    except Exception as e:
        ko.append("liste des bonnes affaires indisponible (%s)" % e)
    try:
        with open(os.path.join(DOSSIER, "candidats.json"), encoding="utf-8") as f:
            anciens = json.load(f)
    except Exception:
        anciens = {}
    nouveaux = [c for c in cand if c["tk"] not in anciens]
    mures = [c for c in cand if c["delai_ok"] and not anciens.get(c["tk"], {}).get("delai_ok")]
    for c in nouveaux:
        alertes.append("Nouvelle candidate : %s, %s depuis son plus haut 6 mois, saine "
                       "(%s, marge %s). Delai d un mois apres le dernier choc : %s."
                       % (c["nom"], pc(-c["baisse"], True), levier_txt(c["lev"]), pc(c["marge"]),
                          "atteint" if c["delai_ok"] else "encore %d jours" % (int(cib["ba_delai_jours"]) - c["jours"])))
    for c in mures:
        if c not in nouveaux:
            alertes.append("%s : delai d un mois atteint, analyse avant achat possible." % c["nom"])
    with open(os.path.join(DOSSIER, "candidats.json"), "w", encoding="utf-8") as f:
        json.dump(dict((c["tk"], dict(nom=c["nom"], delai_ok=c["delai_ok"])) for c in cand),
                  f, ensure_ascii=False, indent=1)

    # --- 6. Signaux de fond
    # Inflation : information seulement. Une panne de source est signalee dans le
    # rapport, sans alerte Telegram (elle ne commande plus aucune decision).
    inf = inflation_zone_euro(hist)
    infl = inf["valeur"]
    em12, monde12 = perf(series[SYM_EM], 250), perf(monde, 250)
    ecart_em = (em12 - monde12) if (em12 is not None and monde12 is not None) else None
    sig_em = 0 if ecart_em is None else (1 if ecart_em > 0.10 else (-1 if ecart_em < -0.10 else 0))
    chg6 = perf(series[SYM_CHANGE], 126)
    n_em = jours_consecutifs(hist, "sig_em", sig_em)
    if sig_em and n_em == PERSISTANCE:
        alertes.append("Signal emergents (%s) allume depuis %d seances : a examiner a la "
                       "prochaine revue mensuelle." % ("surperformance" if sig_em > 0 else "sous-performance", n_em))

    # --- 7. Versement
    if est_jour_versement(cib):
        alertes.append("Jour de versement (%s). Repartition par defaut : WPEA %d, PCEU %d, "
                       "PAEEM %d, defensif %d - ajustee par la revue mensuelle de Claude."
                       % (eur(cib["montant_versement"]), cib["versement_wpea"], cib["versement_pceu"],
                          cib["versement_paeem"], cib["versement_defensif"]))

    # --- Historique
    ecrire_historique(hist, dict(
        date=JOUR, part_actions="%.4f" % part_act, cible="%.2f" % cible, palier=palier,
        baisse_monde="" if baisse_monde is None else "%.4f" % baisse_monde,
        part_em="%.4f" % part_em, uc_av="%.4f" % uc_av, sig_em=sig_em,
        inflation="" if infl is None else "%.2f" % infl, nb_candidats=len(cand),
        inflation_mois=inf["mois"] if infl is not None else "",
        inflation_src="" if infl is None else ("direct" if inf["direct"] else "repris"),
        temoin="" if temoin_ecart is None else "%.4f" % temoin_ecart))

    # --- Rapport
    env_tot = {}
    for l in lignes:
        env_tot[l["env"]] = env_tot.get(l["env"], 0) + l["valeur"]
    env_tot["AV"] = env_tot.get("AV", 0) + fonds_euros
    r = []
    r.append("# Veille du %s" % AUJ.strftime("%d/%m/%Y"))
    r.append("")
    r.append("Cours du %s%s. Calcule le %s (heure de Paris)."
             % (date_cours.strftime("%d/%m/%Y") if date_cours else "inconnu",
                "" if cours_du_jour else " (perimes)",
                datetime.datetime.now(ZoneInfo("Europe/Paris")).strftime("%d/%m/%Y a %H:%M")))
    r.append("")
    r.append("## Alertes")
    r += (["- " + a for a in alertes] if alertes else ["- Aucune."])
    r.append("")
    r.append("## Repartition")
    r.append("- Patrimoine consolide : %s (%s)" % (eur(total), ", ".join(
        "%s %s" % (k, eur(v)) for k, v in sorted(env_tot.items()))))
    r.append("- Actions %s / defensif %s ; cible %s%s ; ecart %s"
             % (pc(part_act), pc(1 - part_act), pc(cible),
                (" (palier %d)" % palier) if palier else "", pts_txt(ecart)))
    r.append("- MSCI World (WPEA) : %s depuis son plus haut 1 an" % pc(-baisse_monde if baisse_monde is not None else None, True))
    def depuis_haut(pts):
        return (pts[-1][1] / max(v for _, v in pts) - 1) if pts else None
    def sur_un_an(pts):
        return perf(pts, 250) if pts else None
    r.append("- Les trois ETF du versement, ecart au plus haut 1 an / performance 1 an : "
             "MSCI World (WPEA) %s / %s ; MSCI Europe (PCEU) %s / %s ; Emergents (PAEEM) %s / %s"
             % (pc(depuis_haut(series[SYM_MONDE]), True), pc(sur_un_an(series[SYM_MONDE]), True),
                pc(depuis_haut(series[SYM_EU]), True), pc(sur_un_an(series[SYM_EU]), True),
                pc(depuis_haut(series[SYM_EM]), True), pc(sur_un_an(series[SYM_EM]), True)))
    r.append("- Emergents : %s de la poche actions (cible %s)" % (pc(part_em), pc(cib["emergents"])))
    r.append("- Europe, toutes sources (MSCI World compris) : %s de la poche actions, %s "
             "(cible %s, atteinte par les versements sur PCEU)"
             % (pc(part_eu_tot), eur(eu_tot), pc(cib["europe"])))
    r.append("- dont ETF Europe (PCEU) : %s de la poche actions (%s)" % (pc(part_eu), eur(eu)))
    r.append("- Assurance vie : unites de compte %s (fourchette %s - %s)"
             % (pc(uc_av), pc(cib["uc_av_min"]), pc(cib["uc_av_max"])))
    r.append("- PEA : environ %s verses sur %s (approximatif : ancrages du 16/06/2026)"
             % (eur(pea_verse), eur(cib["plafond_pea"])))
    r.append("")
    r.append("## Lignes individuelles (%s de la poche actions)" % pc(poids_indiv))
    r += lignes_txt or ["- Aucune."]
    r.append("")
    if temoin_txt:
        r += temoin_txt
        r.append("")
    r.append("## Bonnes affaires candidates (%d)" % len(cand))
    if cand:
        for c in cand[:15]:
            r.append("- %s (%s) : cours %s ; %s depuis le plus haut 6 mois ; dernier choc le %s (%d jours) ; "
                     "%s, marge %s, rentabilite %s ; PER %s, PER attendu %s, dividende %s ; delai %s%s"
                     % (c["nom"], c["tk"], per_txt(c["prix"]), pc(-c["baisse"], True), c["choc"], c["jours"],
                        levier_txt(c["lev"]), pc(c["marge"]), pc(c["roe"]),
                        per_txt(c["per"]), per_txt(c["per_att"]), pc(c["rdt"]),
                        "atteint" if c["delai_ok"] else "non atteint",
                        " ; deja en portefeuille" if c["pf"] else ""))
    else:
        r.append("- Aucune valeur ne remplit tous les criteres.")
    if sans_fiche:
        r.append("- %d valeurs en forte baisse sans fondamentaux (relancer « Analyse historique » "
                 "dans telemesure-zone-euro)." % sans_fiche)
    r.append("")
    r.append("## Signaux de fond")
    if infl is not None:
        r.append("- Inflation zone euro (information) : %s (%s, %s)" % (("%.1f %%" % infl).replace(".", ","),
                                                         inf["mois"], inf["source"]))
    else:
        r.append("- Inflation zone euro : n.d. (%s)" % (("derniere donnee %s, perimee" % inf["mois"])
                                                       if inf["mois"] else "aucune source lisible"))
    if inf["pannes"]:
        r.append("- Sources d inflation en defaut : %s" % "; ".join(inf["pannes"]))
    r.append("- Emergents (PAEEM) moins monde, 12 mois : %s -> signal %s (%d seances)"
             % (pc(ecart_em, True), {1: "surperformance", -1: "sous-performance", 0: "neutre"}[sig_em], n_em))
    r.append("- Euro / dollar, 6 mois : %s" % pc(chg6, True))
    r.append("")
    r += bilan_journal(series[SYM_MONDE])
    if ko:
        r.append("")
        r.append("## Donnees manquantes")
        r += ["- " + k for k in ko]
    texte = "\n".join(r) + "\n"
    for nom in ("derniere.md", "veille-%s.md" % JOUR):
        with open(os.path.join(DOSSIER, nom), "w", encoding="utf-8") as f:
            f.write(texte)
    print(texte)

    # Telegram : chaque jour s il y a une alerte ou au moins une candidate achetable.
    # Pas de Telegram si les cours sont perimes, ni pour un lancement declenche par un
    # commit (demande de Claude via rapports/demande.txt, ou modification du script) :
    # dans ce cas la note du soir porte l information.
    tab = tableau_achetables(cand)
    if os.environ.get("GITHUB_EVENT_NAME") == "push":
        if not lancement_du_soir():
            print("  Telegram : lancement par modification du depot, pas de message")
            return
        if rapport_deja_fait:
            print("  Telegram : deja envoye par le lancement planifie du jour")
            return
    if not cours_du_jour:
        print("  Telegram : cours perimes, pas de message")
        return
    if alertes or tab:
        e = html.escape
        blocs = ["<b>\U0001F4CB Veille du %s</b>" % AUJ.strftime("%d/%m/%Y")]
        blocs.append(e("Actions %s / cible %s\nMSCI World %s du plus haut"
                       % (pc(part_act), pc(cible),
                          pc(-baisse_monde if baisse_monde is not None else None, True))))
        if alertes:
            blocs.append("<b>Alertes</b>\n" + "\n".join("• " + e(a) for a in alertes))
        if tab:
            blocs.append("<b>\U0001F50E Bonnes affaires achetables</b>\n<pre>"
                         + e("\n".join(tab)) + "</pre>\n"
                         "<i>Baisse sur 6 mois, PER, PER attendu, dividende</i>")
        telegram("\n\n".join(blocs), html_mode=True)


if __name__ == "__main__":
    main()
