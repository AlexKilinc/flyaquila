#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compare la base aerodromes d'AQUILA App a l'export officiel du SIA.

Usage :
    python3 outils/airac-diff.py export_xml_bd_sia_AAAA-MM-JJ-v01.zip index.html

L'archive du SIA (https://www.sia.aviation-civile.gouv.fr, rubrique « Bases de
donnees ») contient XML_SIA_<cycle>.xml : c'est un instantane COMPLET du cycle,
pas un differentiel. On peut donc sauter un cycle sans rien perdre, et le
differentiel se calcule ici en confrontant directement l'application a la
source, sans tableur ni liste de changements intermediaire.

Ce script ne modifie rien. Il imprime les ecarts a corriger a la main dans
index.html, puis sert de verification apres correction : un cycle correctement
applique ne laisse que la derogation LFOX ci-dessous.

Ne demande que la bibliotheque standard.

DEUX PIEGES DU FORMAT, qui donnent des champs vides si on les ignore
  1. Une meme balise sert d'enregistrement ET de reference : <Frequence>
     contient un enfant <Frequence>135.035</Frequence>, et <Service> un enfant
     <Service pk="..."/>. On ne traite donc que les elements qui ont des
     enfants, sinon on lit la reference a la place du contenu.
  2. clear() sur un enfant efface son texte avant que le parent ne soit lu.
     On ne vide donc que l'enregistrement complet.
Et une singularite : les designateurs (code OACI, numero de piste, type de
service) ne sont pas dans le texte mais dans l'attribut lk, sous la forme
[LF][PE][06L/24R].

CE QUE LA SOURCE NE CONTIENT PAS
  Les altitudes de tour de piste. Aucun champ de l'export ne les porte
  (HorBdpTxt est l'horaire du bureau de piste, pas une altitude). Celles de
  l'application sont saisies a la main : ne jamais les recalculer ni les
  ecraser lors d'une mise a jour.
"""

import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

# Fréquence que l'application maintient volontairement differente de la source :
# le SIA publie 119.050 pour l'A/A d'Etampes-Mondesir, qui est une erreur AIRAC.
DEROGATIONS = {("LFOX", "119.055"): "A/A d'Etampes : le SIA publie 119.050, erreur AIRAC connue"}

ENREGISTREMENTS = ("Ad", "Rwy", "Service", "Frequence")


def charge_sia(chemin):
    """Lit l'XML du SIA (ou le zip qui le contient) et rend ses enregistrements."""
    if chemin.lower().endswith(".zip"):
        with zipfile.ZipFile(chemin) as z:
            noms = [n for n in z.namelist() if re.match(r"XML_SIA_.*\.xml$", n.split("/")[-1])]
            if not noms:
                sys.exit("Aucun XML_SIA_*.xml dans %s" % chemin)
            flux = z.open(noms[0])
            print("source : %s (%s)" % (noms[0], chemin))
            return _parse(flux)
    print("source : %s" % chemin)
    return _parse(chemin)


def _parse(flux):
    out = {t: [] for t in ENREGISTREMENTS}
    for _, el in ET.iterparse(flux, events=("end",)):
        if el.tag in ENREGISTREMENTS and len(el):      # piege 1
            d = {"pk": el.get("pk"), "cles": re.findall(r"\[([^\]]*)\]", el.get("lk") or "")}
            for c in el:
                if c.get("pk"):
                    d["ref_" + c.tag] = c.get("pk")
                if not len(c):
                    d[c.tag] = (c.text or "").strip()
            out[el.tag].append(d)
            el.clear()                                  # piege 2 : jamais sur un enfant
    return out


def vue_sia(brut):
    """Reorganise les enregistrements par code OACI."""
    oaci = {}
    for a in brut["Ad"]:
        if len(a["cles"]) >= 2:
            oaci[a["pk"]] = a["cles"][0] + a["cles"][1]
    vue = {k: {"ad": a, "pistes": {}, "freq": set(), "radios": set()}
           for a in brut["Ad"] for k in [oaci.get(a["pk"])] if k}
    for r in brut["Rwy"]:
        k = oaci.get(r.get("ref_Ad"))
        if k and len(r["cles"]) >= 3:
            vue[k]["pistes"][r["cles"][2]] = (r.get("Longueur"), r.get("Revetement"))
    services = {}
    for s in brut["Service"]:
        k = oaci.get(s.get("ref_Ad"))
        if k and len(s["cles"]) >= 3:
            services[s["pk"]] = k
            morceaux = s["cles"][2].split(None, 1)
            if len(morceaux) == 2:
                vue[k]["radios"].add(morceaux[1].strip(" ."))
    for f in brut["Frequence"]:
        k = services.get(f.get("ref_Service"))
        if k and f.get("Frequence"):
            vue[k]["freq"].add(f["Frequence"])
    return vue


def charge_app(chemin):
    texte = open(chemin, encoding="utf-8").read()
    i = texte.index("const FR_AERODROMES = [")
    j = texte.index("\n];", i)
    cycle = re.search(r'airac-val">([^<]*)<', texte)
    return json.loads(texte[i + len("const FR_AERODROMES = "):j + 2]), (cycle.group(1) if cycle else "?")


def pistes_app(dp):
    """« 10L/28R* (785m, non revêtue) ; 32 (650m, non revêtue) » -> dictionnaire.

    Accepte les pistes a sens unique comme « 32 » : les ignorer produit de faux
    ecarts (c'est arrive sur Fayence).
    """
    out = {}
    for bloc in (dp or "").split(" ; "):
        m = re.match(r"\s*([0-9A-Z/]+?)\*?\s*\((\d+)m,\s*([^)]*)\)\s*$", bloc)
        if m:
            out[m.group(1)] = (m.group(2), m.group(3).strip())
    return out


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__.strip().splitlines()[2].strip())
    vue = vue_sia(charge_sia(sys.argv[1]))
    app, cycle = charge_app(sys.argv[2])
    print("application : %d aerodromes, cycle affiche « %s »\n" % (len(app), cycle))

    ecarts = {"absents": [], "nom": [], "altitude": [], "statut": [], "radio": [],
              "pistes": [], "piste_detail": [], "np": [], "frequence": []}
    for a in app:
        k = a["i"]
        if k not in vue:
            ecarts["absents"].append(k)
            continue
        S = vue[k]
        ad = S["ad"]
        if str(ad.get("AdNomComplet", "")).strip().upper() != a["n"].strip().upper():
            ecarts["nom"].append((k, a["n"], ad.get("AdNomComplet")))
        try:
            if int(ad.get("AdRefAltFt") or 0) != int(a.get("e", 0)):
                ecarts["altitude"].append((k, a.get("e"), ad.get("AdRefAltFt")))
        except ValueError:
            pass
        if a.get("s") and ad.get("AdStatut") and a["s"] != ad["AdStatut"]:
            ecarts["statut"].append((k, a["s"], ad["AdStatut"]))
        if a.get("r") and S["radios"]:
            hauts = {n.upper() for n in S["radios"]}
            if a["r"].strip().upper() not in hauts:
                ecarts["radio"].append((k, a["r"], sorted(S["radios"])))
        pa = pistes_app(a.get("dp", ""))
        if set(pa) != set(S["pistes"]):
            ecarts["pistes"].append((k, sorted(pa), sorted(S["pistes"])))
        else:
            for p in pa:
                if pa[p] != S["pistes"][p]:
                    ecarts["piste_detail"].append((k, p, pa[p], S["pistes"][p]))
        if a.get("np") is not None and S["pistes"] and a["np"] != len(S["pistes"]):
            ecarts["np"].append((k, a["np"], len(S["pistes"])))
        for fr in sorted(set(re.findall(r"\d{3}\.\d{2,3}", a.get("f", "")))):
            if fr not in S["freq"] and (k, fr) not in DEROGATIONS:
                ecarts["frequence"].append((k, fr, sorted(S["freq"])))

    titres = [("absents", "codes OACI introuvables dans l'export"),
              ("nom", "noms"), ("altitude", "altitudes"), ("statut", "statuts"),
              ("radio", "indicatifs radio"), ("pistes", "jeux de pistes"),
              ("piste_detail", "longueurs ou revetements de piste"),
              ("np", "champs np incoherents"),
              ("frequence", "frequences de l'app absentes de la source")]
    total = 0
    for cle, titre in titres:
        n = len(ecarts[cle])
        total += n
        print("%-46s %d" % (titre, n))
        for x in ecarts[cle][:20]:
            print("    ", x)
    print("\nderogations volontaires, non comptees comme ecarts :")
    for (k, fr), motif in DEROGATIONS.items():
        print("    %-5s %-9s %s" % (k, fr, motif))
    print("\nALTITUDES DE TOUR DE PISTE presentes dans l'app (a ne jamais ecraser) :",
          {a["i"]: a["tdp"] for a in app if "tdp" in a})
    print("\n=> %d ecart(s) a traiter." % total)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
