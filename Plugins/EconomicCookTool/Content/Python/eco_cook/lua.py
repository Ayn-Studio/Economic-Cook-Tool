"""Relevé des clés `pack::Asset` citées par le Lua (et .toml) d'un dossier Packages/ nanos."""
import os
import re

from . import toml_assets
from .chemins import norm

CLE = re.compile(r"""["']([A-Za-z0-9_\-]+)::([A-Za-z0-9_\-\.]+)["']""")
CONCAT = re.compile(r"""["']([A-Za-z0-9_\-]+)::["']\s*\.\.""")
CONCAT_INV = re.compile(r"""\.\.\s*["']::["']""")
EXT = (".lua", ".toml", ".json", ".js")
IGNORER = ("node_modules", ".git")


def scanner(dossier_packages):
    """-> {'cles': {(pack, cle): [fichier:ligne,...]}, 'concat': [(fichier, ligne, texte)], 'fichiers': n}"""
    cles, concat, n = {}, [], 0
    for d, sous, fs in os.walk(dossier_packages):
        sous[:] = [s for s in sous if s not in IGNORER]
        for f in fs:
            if not f.endswith(EXT):
                continue
            p = norm(os.path.join(d, f))
            try:
                t = open(p, "rb").read().decode("utf-8", errors="replace")
            except OSError:
                continue
            n += 1
            for i, ligne in enumerate(t.splitlines(), 1):
                for m in CLE.finditer(ligne):
                    cles.setdefault((m.group(1), m.group(2)), []).append("%s:%d" % (os.path.relpath(p, dossier_packages).replace("\\", "/"), i))
                if CONCAT.search(ligne) or CONCAT_INV.search(ligne):
                    concat.append((os.path.relpath(p, dossier_packages).replace("\\", "/"), i, ligne.strip()[:160]))
    return {"cles": cles, "concat": concat, "fichiers": n}


def resoudre(releve, packs, mounts_pack_cible=None):
    """Résout les clés par les Assets.toml des packs (`packs` = toml_assets.inventaire_packs).

    -> {'resolues': [{'pack','cle','section','paquet','sources'}], 'inconnues': [(pack, cle, sources)],
        'packs_absents': {pack: n}}  (nanos-world et autres packs natifs : comptés, non résolus)."""
    res, inc, absents = [], [], {}
    for (pack, cle), src in sorted(releve["cles"].items()):
        info = packs.get(pack)
        if not info:
            absents[pack] = absents.get(pack, 0) + 1
            continue
        e = info["entrees"].get(cle)
        if not e:
            inc.append((pack, cle, src[:3]))
            continue
        section, brut, chemin = e
        res.append({"pack": pack, "cle": cle, "section": section, "brut": brut, "chemin": chemin,
                    "paquet": toml_assets.chemin_vers_paquet(chemin, info["plugin"]), "sources": src[:5]})
    return {"resolues": res, "inconnues": inc, "packs_absents": absents}
