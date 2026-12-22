"""Cherche les nouveaux arrêtés de vidéoprotection de la Préfecture de police et ajoute leurs caméras.

Usage : python tools/update_cameras.py          (mise à jour quotidienne, demande pypdf)
        python tools/update_cameras.py --check  (relit les arrêtés déjà connus et compare avec data/cameras.js)

Source : Bulletin officiel de la Ville de Paris, https://bovp.apps.paris.fr (arrêtés « DUPA » de la Préfecture).
Si l'adresse est déjà connue, l'autorisation est prolongée (rep = numéro de l'arrêté remplacé). Une caméra n'est ajoutée que si l'arrêté se lit sans ambiguïté : police, une seule adresse d'installation, une date
de fin, adresse trouvée au numéro près. Sinon l'arrêté est listé dans a_verifier.md, et rien n'est ajouté.
data/arretes.json : arrêtés déjà traités. data/nouvelles.js : caméras ajoutées ; fov_new.py calcule ensuite leur champ de vision.
"""
import datetime
import html
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DATA = os.path.join(ROOT, "data")
SITE = "https://bovp.apps.paris.fr/"
LIST = SITE + "index.php?id=212&l_typdoc=n%2Cs&lvl=concept_see&nb_per_page_custom=200&page="
PP_MAP = "videoprotection-implantation-des-cameras-kml-ods"
MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()


def get(url):
    for wait in (3, 10, None):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "paris-camera-map/1.0"}), timeout=60).read()
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def listing():
    """{n° du document: titre} ; les arrêtés DUPA sont groupés au début du classement."""
    out = {}
    for page in range(1, 6):
        t = get(LIST + str(page)).decode("utf-8", "replace")
        new = {int(a): re.sub(r"\s+", " ", html.unescape(b)).strip()
               for a, b in re.findall(r'sendToVisionneuse,\s*(\d+)\).{0,600}?tit1_notCourte">(.*?)</span>', t, flags=re.S)}
        if len(new) < 20:
            raise SystemExit(f"catalogue illisible (page {page} : {len(new)} titres) : la page a sans doute changé")
        out.update(new)
        if page > 1 and not any("DUPA" in x for x in new.values()):
            break
    return {k: v for k, v in out.items() if "DUPA" in v and re.search(r"vid[ée]o", v, re.I)}


def parse(text):
    """Lit un arrêté. Renvoie (caméra, None) ou (None, raison)."""
    text = re.sub(r"\s+", " ", text.replace("’", "'"))
    text = re.sub(r"(\d) ?- ?(\d)", r"\1-\2", text)
    m = re.search(r"Article 1(?:er)? ?:(.*?)Article 2 ?:", text)
    if not m:
        return None, "article 1 introuvable"
    art = m.group(1)
    if "est modifié" in art or "est remplacé" in art:
        return None, "modifie un arrêté précédent"
    if not re.search(r"DILT|direction de l'innovation|préfecture de police", art, re.I):
        return None, "installation privée, pas une caméra de la police"
    dates = re.findall(r"(\d{1,2})(?:er)? (" + "|".join(MONTHS) + r") (20\d\d)", art)
    if not dates:
        return None, "pas de date de fin"
    end = max(datetime.date(int(y), MONTHS.index(mo) + 1, int(d)) for d, mo, y in dates).isoformat()
    # une adresse après « sis » est celle du lieu protégé, sauf « depuis l'immeuble sis »
    art = re.sub(r"(immeuble|toit|bâtiment) sise? (?:au )?", r"\1 ", art)
    adr = {}
    for a in re.finditer(r"(\bsis(?:e|es)? (?:au )?)?\b(\d{1,3}(?:-\d{1,3})?(?: ?bis| ?ter)?,? (?:rue|avenue|boulevard|place|quai|square|passage|allée|impasse|cours|villa|cité|pont|route|voie|port|esplanade|parvis)\b[^;:•()]{2,60}?),? (?:à )?(?:PARIS )?(75\d{3})", art, re.I):
        if not a.group(1):
            adr[(re.sub(r"^(\d+)-\d+", r"\1", a.group(2)).replace(",", ""), a.group(3))] = 1
    if len(adr) != 1:
        return None, f"{len(adr)} adresses d'installation trouvées"
    (street, cp), = adr
    nb = re.search(r"\b(une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|\d+) caméras?\b", art)
    words = "une deux trois quatre cinq six sept huit neuf dix".split()
    nb = 1 if not nb else words.index(nb.group(1)) + 1 if nb.group(1) in words else int(nb.group(1))
    return {"n": street, "cp": cp, "e": end, "nb": nb, "pv": int(bool(re.search(r"vid[ée]o-?verbalis", art, re.I)))}, None


def locate(street, cp):
    q = urllib.parse.urlencode({"q": street + " Paris", "postcode": cp, "limit": 1})
    f = json.loads(get("https://data.geopf.fr/geocodage/search?" + q))["features"]
    if f and f[0]["properties"]["score"] >= 0.8 and f[0]["properties"]["type"] == "housenumber":
        lo, la = f[0]["geometry"]["coordinates"]
        return round(la, 6), round(lo, 6)


def read_pdf(k):
    import pypdf
    return " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(get(SITE + f"doc_num.php?explnum_id={k}"))).pages)


def number(title):
    m = re.search(r"(20\d\d)-(\d{3,5})", title)
    return m and m.group(0)


def rd(p, default):
    if not os.path.exists(p):
        return default
    s = open(p, encoding="utf-8").read()
    return json.loads(s[s.index("["):s.rindex("]") + 1])


def renew(cams, known, num, cam, pos):
    """Prolonge la caméra déjà connue à cet endroit. Renvoie False s'il n'y en a pas."""
    def here(c):
        return c.get("c") == "tmp" and c["cp"] == cam["cp"] and abs(c["la"] - pos[0]) < 5e-5 and abs(c["lo"] - pos[1]) < 5e-5
    entry = next((c for c in cams if here(c)), None)                     # caméra ajoutée par ce script
    if entry is None:
        old = next((k for k, c in known.items() if here(c)), None)       # caméra de la base
        if old is None:
            return False
        entry = next((c for c in cams if c.get("rep") == old), None)       # déjà prolongée une fois
        if entry is None:
            entry = {"rep": old}
            cams.append(entry)
    entry.update(id=num, e=cam["e"])
    entry.pop("pv", None)
    if cam["pv"]:
        entry["pv"] = 1
    return True


def check_map(todo):
    """Carte de la Préfecture (data.gouv.fr), figée depuis 2018 : si elle change un jour, il faudra la relire."""
    path = os.path.join(DATA, "sources.json")
    old = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    res = json.loads(get("https://www.data.gouv.fr/api/1/datasets/" + PP_MAP + "/"))["resources"]
    now = {r["title"]: r["last_modified"][:10] for r in res}
    if old and now != old:
        todo.append((None, "Carte des caméras de la Préfecture (data.gouv.fr)", "nouvelle version publiée"))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(now, f, ensure_ascii=False, indent=1)


def main():
    known = {c["id"]: c for c in rd(os.path.join(DATA, "cameras.js"), [])}
    titles = listing()
    if "--check" in sys.argv:
        for c in rd(os.path.join(DATA, "nouvelles.js"), []):
            known[c["id"]] = {**known.get(c.get("rep"), {}), **c}
        bad = 0
        for k, t in titles.items():
            if "'autorisation d" in " '" + t.replace("’", "'").replace(" autorisation", "'autorisation"):
                cam, why = parse(read_pdf(k))
                ref = known.get(number(t))
                ok = bool(ref) == bool(cam) and (not cam or (cam["cp"], cam["e"], cam["pv"]) == (ref["cp"], ref["e"], ref.get("pv", 0)))
                print("ok   " if ok else "ÉCART", number(t), cam or why, "|", ref and (ref["n"], ref["e"], ref.get("nb", 1)))
                bad += not ok
        print(bad, "écart(s)")
        return
    seen_path = os.path.join(DATA, "arretes.json")
    seen = set(rd(seen_path, []))
    new_path = os.path.join(DATA, "nouvelles.js")
    cams = [c for c in rd(new_path, []) if c["id"] not in known]     # intégrée depuis à la base : plus besoin ici
    todo = []
    for k in sorted(set(titles) - seen):
        title, num = titles[k], number(titles[k])
        if num in known:
            pass
        elif "autorisation d'installer" in title.replace("’", "'"):
            cam, why = parse(read_pdf(k))
            pos = cam and locate(cam["n"], cam["cp"])
            if cam and not pos:
                why = "adresse introuvable au numéro près : " + cam["n"]
            if pos and renew(cams, known, num, cam, pos):
                print("renouvelée :", num, cam)
            elif pos:
                cams.append({"la": pos[0], "lo": pos[1], "c": "tmp", "e": cam["e"], "n": cam["n"], "id": num, "cp": cam["cp"], "d": "",
                             "s": "tp", "nz": 1,
                             **({"nb": cam["nb"]} if cam["nb"] > 1 else {}), **({"pv": 1} if cam["pv"] else {})})
                print("ajoutée :", num, cam)
            elif why.startswith("installation privée"):
                print("ignorée :", num, why)
            else:
                todo.append((k, title, why))
        elif not re.search(r"composition de la commission|portant communication", title):
            todo.append((k, title, "pas un arrêté d'installation simple"))
        seen.add(k)
    try:
        check_map(todo)
        map_error = None
    except (OSError, ValueError, KeyError, TypeError) as ex:     # signalé à la fin, sans perdre les arrêtés lus
        map_error = ex
    if todo:
        with open(os.path.join(ROOT, "a_verifier.md"), "w", encoding="utf-8") as f:
            f.write("Ces arrêtés n'ont pas pu être ajoutés automatiquement :\n\n")
            # « @ » suivi d'un espace invisible : GitHub ne prévient personne
            f.writelines(f"- [{t}]({SITE + 'doc_num.php?explnum_id=' + str(k) if k else 'https://www.data.gouv.fr/datasets/' + PP_MAP}) : {why}\n" for k, t, why in ((k, t.replace("@", "@\u200b"), why.replace("@", "@\u200b")) for k, t, why in todo))
    with open(seen_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(sorted(seen), f)
    with open(new_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("window.CAMERAS_NEW=" + json.dumps(cams, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(len(titles), "arrêtés suivis |", len(cams), "caméras ajoutées ou prolongées automatiquement |", len(todo), "à vérifier")
    if map_error:
        sys.exit(f"carte de la Préfecture : vérification impossible ({map_error!r}) ; les arrêtés sont bien enregistrés")


if __name__ == "__main__":
    main()
