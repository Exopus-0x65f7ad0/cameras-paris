"""Extrait les sites de l'arrêté DUPA n° 2023-0727 du 18 juillet 2023 (vidéoprotection, préfecture de Police).

Usage : python tools/parse_arrete.py <arrete.pdf> <sites.json>      (nécessite pypdf)

Annexe 1 : tous les sites déployés. Annexe 2 : sites visibles par les agents de la Ville de Paris.
Chaque ligne du tableau est reconstituée d'après la position exacte du texte dans la page.
Sortie : [{"id", "cp", "n", "a1": bool, "a2": bool, "alt": autres libellés}]
"""
import json
import re
import sys

import pypdf


def main():
    sites, annex, odd = {}, 0, []
    for pno, page in enumerate(pypdf.PdfReader(sys.argv[1]).pages, 1):
        items = []
        page.extract_text(visitor_text=lambda t, cm, tm, f, s: items.append((tm[4] * cm[0] + cm[4], tm[5] * cm[3] + cm[5], t.replace("\n", ""))) if t.strip() else None)
        rows = {}
        for x, y, t in items:
            k = next((q for q in rows if abs(q - y) < 2.5), y)
            rows.setdefault(k, []).append((x, t))
        cx = cy = None
        for y in sorted(rows, reverse=True):
            r = sorted(rows[y])
            line = re.sub(r"\s+", " ", "".join(t if t.endswith(" ") or t.startswith((" ", ",")) else t for _, t in r)).strip()
            m = re.match(r"Annexe (\d)", line)
            if m:
                annex = int(m[1])
            if line.startswith("Date de mise") or not annex:
                continue
            hd = {t.strip(): x for x, t in r}
            if "Implantation" in hd:
                cx, cy = hd.get("Numéro"), hd["Implantation"]
                continue
            if cx is None:
                continue
            cell = lambda a, b: re.sub(r"\s+", " ", "".join(t for x, t in r if a <= x < b)).strip()
            cp, num, name = cell(0, cx - 4), cell(cx - 4, cy - 4), cell(cy - 4, 1e9)
            if not num and not name or cp.startswith(("Code", "postal")):
                continue
            if not num or not name:
                odd.append((pno, cp, num, name))
                continue
            num = num.replace(" ", "")
            s = sites.setdefault(num, {"id": num, "cp": cp, "n": name, "a1": False, "a2": False, "alt": []})
            if s["n"] != name:
                s["alt"].append(name)
            s["a%d" % annex] = True
    out = list(sites.values())
    print("lignes incomplètes:", odd)
    print("sites:", len(out), "| annexe 1:", sum(s["a1"] for s in out), "| annexe 2:", sum(s["a2"] for s in out),
          "| libellés multiples:", sum(bool(s["alt"]) for s in out))
    json.dump(out, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
