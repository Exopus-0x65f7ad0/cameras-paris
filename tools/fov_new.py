"""Calcule le champ de vision des caméras ajoutées par update_cameras.py (data/nouvelles.js).

Usage : python -I tools/fov_new.py                                (chaque jour : caméras sans zone)
        python -I tools/fov_new.py --all <buildings.json> <walls.json>  (chaque mois : toutes, avec le terrain déjà téléchargé)

Même calcul que build_fov.py, mais avec les hauteurs et le relief des seuls environs de chaque caméra. Le résultat est
rangé avec la caméra (f). En cas d'échec, la caméra reste affichée sans zone et le calcul est retenté le lendemain,
trois fois au plus (champ try) ; ensuite elle est signalée dans a_verifier.md. Pour relancer : retirer try.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PATH = os.path.join(HERE, "..", "data", "nouvelles.js")
REPORT = os.path.join(HERE, "..", "a_verifier.md")
MAX_TRY = 3
D_LA, D_LO = 0.0024, 0.0036            # environ 265 m autour de la caméra (portée : 150 m)


def script(name, *args, zone=None):
    env = {**os.environ, "ZONE": zone} if zone else None
    subprocess.run([sys.executable, "-I", os.path.join(HERE, name), *args], check=True, timeout=1500, env=env)


def compute(cam, buildings, walls):
    zone = f"{cam['la'] - D_LA},{cam['la'] + D_LA},{cam['lo'] - D_LO},{cam['lo'] + D_LO}"
    with tempfile.TemporaryDirectory() as tmp:
        p = lambda n: os.path.join(tmp, n)
        with open(p("cam.js"), "w", encoding="utf-8") as f:
            f.write("window.CAMERAS=" + json.dumps([cam], ensure_ascii=False) + ";")
        script("fetch_heights.py", p("h.json"), zone=zone)
        script("fetch_relief.py", p("cam.js"), p("relief"), zone=zone)
        script("build_fov.py", p("cam.js"), buildings, p("fov.js"), walls, p("h.json"), p("relief"))
        s = open(p("fov.js"), encoding="utf-8").read()
        return json.loads(s[s.index("{"):s.rindex("}") + 1])["d"][0]


def main():
    s = open(PATH, encoding="utf-8").read()
    cams, failed = json.loads(s[s.index("["):s.rindex("]") + 1]), 0
    every = "--all" in sys.argv
    todo = [c for c in cams if not c.get("rep") and (every or c.get("nz") and c.get("try", 0) < MAX_TRY)]
    if not todo:
        return print("aucune nouvelle caméra à calculer")
    with tempfile.TemporaryDirectory() as tmp:
        b, w = os.path.join(tmp, "b.json"), os.path.join(tmp, "w.json")
        if every:
            b, w = sys.argv[-2:]
        else:
            script("fetch_osm.py", b, w, os.path.join(tmp, "idf.osm.pbf"))
        for c in todo:
            try:
                c["f"] = compute({k: v for k, v in c.items() if k not in ("nz", "try", "f")}, b, w)
                c.pop("nz", None)
                c.pop("try", None)
                print("champ de vision calculé :", c["id"], c["n"], c["f"][2], "m²")
            except (subprocess.SubprocessError, OSError, ValueError, IndexError) as ex:
                if every:                       # la zone précédente, s'il y en a une, est conservée
                    print("échec :", c["id"], ex)
                    continue
                failed += 1
                c["try"] = c.get("try", 0) + 1
                print("échec", c["try"], "sur", MAX_TRY, ":", c["id"], ex)
                if c["try"] == MAX_TRY:
                    first = not os.path.exists(REPORT)
                    with open(REPORT, "a", encoding="utf-8") as f:
                        if first:
                            f.write("Caméras dont la zone visible n'a pas pu être calculée :\n")
                        f.write(f"\nZone visible impossible à calculer après {MAX_TRY} essais : {c['id']}, {c['n']} ({c['cp']})\n")
    with open(PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write("window.CAMERAS_NEW=" + json.dumps(cams, ensure_ascii=False, separators=(",", ":")) + ";\n")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
