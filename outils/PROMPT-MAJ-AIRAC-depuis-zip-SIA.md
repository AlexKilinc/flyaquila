# Prompt — Mise à jour AIRAC directement depuis le zip du SIA

Rédigé pour **LogNavAK**, qui partage la base aérodromes d'AQUILA App. Pour AQUILA
elle-même, le travail est déjà outillé : voir `outils/airac-diff.py`, qui applique la
même méthode et porte déjà les deux règles de la section 1.

> À coller dans une nouvelle conversation **en joignant deux fichiers** : l'application
> (`LogNavAK-*.jsx` ou `.html`) et l'archive du SIA
> (`export_xml_bd_sia_AAAA-MM-JJ-v01.zip`, téléchargeable sur
> https://www.sia.aviation-civile.gouv.fr, rubrique « Bases de données »).
>
> Ce prompt remplace la chaîne « tableur + liste de changements » : il n'y a plus
> d'intermédiaire entre la source officielle et l'application.

---

## Contexte

Mets à jour la base d'aérodromes de LogNavAK vers le cycle AIRAC contenu dans
l'archive jointe.

**N'applique aucune liste de changements rédigée ailleurs.** L'export du SIA est un
**instantané complet** du cycle, pas un différentiel : tu calcules toi-même les
écarts en confrontant l'application à la source. Conséquences directes :

- un cycle sauté ne fait rien perdre, l'instantané porte déjà tout ;
- aucune erreur de transcription ne peut s'introduire ;
- l'exhaustivité est vérifiable, au lieu d'être supposée.

---

## 1. DEUX RÈGLES ABSOLUES, à respecter avant toute autre chose

### 1.1 Altitudes de tour de piste — ne jamais recalculer ni écraser

Ce sont des **données saisies à la main**. Elles **ne figurent dans aucun champ** de
la base AIRAC : j'ai vérifié tout l'export, aucun élément ne les porte (`HorBdpTxt`
est l'horaire du bureau de piste, pas une altitude). Elles doivent donc **survivre
intactes** à la mise à jour.

Avant de modifier quoi que ce soit, relève la liste des aérodromes qui en portent
une, avec leur valeur. Après la mise à jour, vérifie que cette liste est
**identique**. Si une seule a bougé, la mise à jour est fausse.

### 1.2 LFOX (Étampes-Mondésir) — A/A = `119.055`

Le SIA publie **119.050**, et c'est une **erreur AIRAC qui n'est toujours pas
corrigée** dans le cycle joint. L'application corrige volontairement à **119.055**.

Cet écart est donc **attendu** : ton outil de comparaison doit le déclarer comme
dérogation et l'exclure du décompte, surtout pas le « corriger » vers la valeur du
SIA. Si LFOX est le seul écart qui subsiste à la fin, la mise à jour est bonne.

### 1.3 Et rien d'autre

Ne touche à aucun champ que l'application n'affiche pas. Ne reporte ni les arrondis
de QFU ou de coordonnées au millionième, ni les résistances PCN (bruit de
séparateur), ni les gestionnaires et adresses administratives — sauf si
l'application les affiche réellement.

---

## 2. Vérification préalable : base embarquée ou base distante ?

Avant d'éditer le fichier, détermine **d'où LogNavAK tire ses aérodromes** :

- **tableau embarqué** dans le `.jsx` / `.html` → ce prompt s'applique, édite le fichier ;
- **PocketBase** (`api.akila-flight.fr`) ou toute autre API → **éditer le fichier ne
  change rien**, il faut réimporter côté backend. Dis-le et arrête-toi là.

---

## 3. Lire l'export du SIA

L'archive contient `XML_SIA_<cycle>.xml` (~26 Mo) et un AIXM (~42 Mo, redondant pour
cet usage : ignore-le). Le XML porte environ 600 aérodromes, 778 pistes, 823 services
et 1 757 fréquences.

### Trois singularités du format, qui donnent des champs vides si on les ignore

Je les ai toutes rencontrées ; elles coûtent une bonne heure à redécouvrir.

1. **Une même balise sert d'enregistrement ET de référence.** `<Frequence>` contient
   un enfant `<Frequence>135.035</Frequence>`, et `<Service>` un enfant
   `<Service pk="..."/>`. Ne traite donc que les éléments **qui ont des enfants**,
   sinon tu lis la référence à la place du contenu.
2. **`clear()` sur un enfant efface son texte avant que le parent ne soit lu.** Ne
   vide **que** l'enregistrement complet, jamais un enfant.
3. **Les désignateurs ne sont pas dans le texte mais dans l'attribut `lk`**, sous la
   forme `[LF][PE][06L/24R]`. Le code OACI est la concaténation des deux premiers
   crochets ; `AdCode` seul ne porte que le suffixe (`PE`).

### Lecteur qui fonctionne (bibliothèque standard seule)

```python
import re, zipfile, xml.etree.ElementTree as ET

ENREGISTREMENTS = ("Ad", "Rwy", "Service", "Frequence")

def charge_sia(chemin_zip):
    with zipfile.ZipFile(chemin_zip) as z:
        nom = [n for n in z.namelist()
               if re.match(r"XML_SIA_.*\.xml$", n.split("/")[-1])][0]
        return _parse(z.open(nom))

def _parse(flux):
    out = {t: [] for t in ENREGISTREMENTS}
    for _, el in ET.iterparse(flux, events=("end",)):
        if el.tag in ENREGISTREMENTS and len(el):        # piège 1
            d = {"pk": el.get("pk"),
                 "cles": re.findall(r"\[([^\]]*)\]", el.get("lk") or "")}   # piège 3
            for c in el:
                if c.get("pk"):
                    d["ref_" + c.tag] = c.get("pk")
                if not len(c):
                    d[c.tag] = (c.text or "").strip()
            out[el.tag].append(d)
            el.clear()                                   # piège 2 : jamais sur un enfant
    return out

def vue_par_oaci(brut):
    """Réorganise par code OACI : pistes, fréquences, indicatifs radio."""
    oaci = {a["pk"]: a["cles"][0] + a["cles"][1]
            for a in brut["Ad"] if len(a["cles"]) >= 2}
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
            bouts = s["cles"][2].split(None, 1)          # « TWR MEAUX Tour »
            if len(bouts) == 2:
                vue[k]["radios"].add(bouts[1].strip(" ."))
    for f in brut["Frequence"]:
        k = services.get(f.get("ref_Service"))
        if k and f.get("Frequence"):
            vue[k]["freq"].add(f["Frequence"])
    return vue
```

Champs utiles d'un enregistrement `Ad` : `AdNomComplet`, `AdNomCarto`, `AdStatut`
(CAP/RST/PRV), `AdRefAltFt`, `AdSituation`, `AdMagVar`, `AdGestion`.
D'un `Rwy` : `Longueur`, `Largeur`, `Revetement`, `Principale`, `OrientationGeo`,
`Resistance`, `Lda1`/`Lda2`.
D'une `Frequence` : `Frequence`, `HorCode` (H24/HO/HX), `HorTxt`, `Espacement`.

Les types de service présents : `TWR`, `SOL`/`GND`, `ATIS`, `D-ATIS`, `APP`, `FIS`,
`AFIS`, `A/A`, `VDF`, `UDF`, `PAR`, `SRE`, `ACS`.

---

## 4. Méthode

1. **Relève la structure de LogNavAK** : où est le tableau d'aérodromes, quels champs
   porte-t-il, comment les fréquences et les pistes y sont-elles écrites (format
   exact, séparateurs, horaires, marqueur de piste principale), et où se trouve le
   libellé du cycle AIRAC affiché à l'utilisateur.
2. **Note les altitudes de tour de piste** présentes, avant toute modification.
3. **Écris un comparateur** app ↔ source qui confronte, pour **chaque** aérodrome de
   l'application : code OACI, nom, altitude, statut, indicatif radio, jeu de pistes
   (**y compris les pistes à sens unique** comme « 32 » : ne filtre pas sur un motif
   du type `\d{2}/\d{2}`, sinon tu fabriques de faux écarts), longueur et revêtement
   de chaque piste, cohérence du nombre de pistes, et chaque fréquence.
   Déclare la dérogation LFOX et exclus-la du décompte.
4. **Vérifie que ton comparateur détecte vraiment quelque chose** avant de lui faire
   confiance : injecte dans une copie du fichier une fausse altitude, une fausse
   renumérotation de piste et une fausse fréquence, et confirme que les trois
   remontent. Un « 0 écart » obtenu sans ce contrôle ne prouve rien.
5. **Applique les écarts** trouvés, un par un, avec pour chacun une assertion
   d'unicité de la chaîne remplacée (attention aux accents et aux espaces en fin de
   ligne, qui font échouer les remplacements silencieusement).
6. **Mets à jour le libellé du cycle** affiché dans l'application.
7. **Relance le comparateur** : il ne doit plus rester que la dérogation LFOX.
8. **Revérifie les altitudes de tour de piste** : identiques à l'étape 2.

---

## 5. Livrable attendu

- Le fichier de l'application mis à jour, avec le libellé de cycle à jour.
- Un récapitulatif court, **par aérodrome**, de ce qui a changé et pourquoi.
- La sortie du comparateur **après** mise à jour (elle doit être à zéro écart hors
  LFOX), et le résultat du test d'injection de l'étape 4.
- La confirmation explicite que les altitudes de tour de piste sont inchangées, avec
  leurs valeurs.
- La liste de ce que tu as **volontairement** laissé de côté, et pourquoi : champs non
  affichés par l'application, sous-ensembles de fréquences délibérément réduits (si
  l'application n'affiche que les principales d'un aérodrome qui en compte beaucoup),
  et tout écart que tu n'as pas su trancher.

---

## 6. Avertissement à conserver dans l'application

Les données restent sous la responsabilité du pilote : AIP et NOTAM en vigueur font
foi. Une base embarquée, même à jour du dernier cycle, ne remplace pas la
documentation officielle au moment du vol.
