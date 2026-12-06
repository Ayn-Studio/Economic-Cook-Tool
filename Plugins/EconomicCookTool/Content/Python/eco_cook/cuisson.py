"""Cuisson ciblée : UnrealEditor-Cmd -run=Cook -map=<cartes> + -PACKAGE=<liste blanche / Lua>, en lots, sortie sur D:."""
import json
import os
import re
import shutil
import time

from . import duree, ue
from .chemins import norm

REGLAGES = ["-ini:Game:[/Script/UnrealEd.ProjectPackagingSettings]:bShareMaterialShaderCode=False",  # sinon matériaux gris dans nanos
            "-ini:Editor:[CookSettings]:PackagesPerGC=500"]


def decouper_lots(cfg, racines_extra):
    """Lot 1 = cartes + les premières racines ; lots suivants = racines seules (limite de longueur de ligne ~16 000 car.)."""
    lots, cour, n = [], [], 0
    for r in sorted(racines_extra):
        l = len(r) + 11
        if cour and n + l > cfg["lot_max_caracteres"]:
            lots.append(cour)
            cour, n = [], 0
        cour.append(r)
        n += l
    if cour:
        lots.append(cour)
    if not lots:
        lots = [[]]
    return [{"maps": cfg["maps"] if i == 0 else [], "paquets": p} for i, p in enumerate(lots)]


def commande(cfg, mnt, uproject_travail, lot, sortie_lot):
    c = [ue.exe_cmd(mnt), uproject_travail, "-run=Cook", "-TargetPlatform=Windows", "-unversioned", "-unattended", "-nopause",
         "-nosplash", "-NullRHI", "-NoGameAlwaysCook", "-OutputDir=" + norm(sortie_lot)] + REGLAGES
    if cfg["threads_shaders_inutilises"]:
        c.append("-ini:Engine:[DevOptions.Shaders]:NumUnusedShaderCompilingThreads=%d" % cfg["threads_shaders_inutilises"])
    if cfg["sans_ddc_materiaux"]:
        c.append("-nomaterialtranslationddc")
    if lot["maps"]:
        c.append("-map=" + "+".join(lot["maps"]))
    for p in lot["paquets"]:
        c.append("-PACKAGE=" + p)
    c += ["-stdout", "-FullStdOutLogOutput"]
    return c


def dossier_projet_cuit(sortie_lot, nom_projet):
    return norm(sortie_lot) + "/" + nom_projet


def cuire(cfg, mnt, uproject_travail, racines_extra, dossier_travail):
    """Lance les lots. -> {'lots': [{'sortie','journal','code','racines','cuits','erreurs'}], 'manquantes': [...]}"""
    lots = decouper_lots(cfg, racines_extra)
    R = {"lots": [], "manquantes": []}
    for i, lot in enumerate(lots, 1):
        sortie = norm(dossier_travail + "/cuit_lot%d" % i)
        if os.path.exists(sortie):
            shutil.rmtree(sortie)
        journal = dossier_travail + "/cuisson_lot%d.log" % i
        cmd = commande(cfg, mnt, uproject_travail, lot, sortie)
        long = sum(len(x) + 1 for x in cmd)
        print("cuisson lot %d/%d : %d carte(s), %d racines, ligne de commande %d caractères" % (i, len(lots), len(lot["maps"]), len(lot["paquets"]), long), flush=True)
        if long > 15500:
            raise SystemExit("ligne de commande trop longue (%d) : baisser lot_max_caracteres" % long)
        with duree.etape("cuisson lot %d/%d" % (i, len(lots))):
            code = ue.lancer(cmd, journal)
        txt = open(journal, "r", encoding="utf-8", errors="replace").read()
        cuits = re.findall(r"Packages Cooked: (\d+)", txt)
        erreurs = [l for l in txt.splitlines() if "Error: " in l and "LogCook" in l or "Error: " in l and "LogShader" in l]
        info = {"lot": i, "sortie": sortie, "journal": journal, "code": code, "maps": lot["maps"], "n_racines": len(lot["paquets"]),
                "cuits": int(cuits[-1]) if cuits else None, "n_erreurs": len(erreurs), "erreurs": erreurs[:20],
                "dossier_projet": dossier_projet_cuit(sortie, mnt.nom_projet)}
        if code != 0 or not os.path.isdir(info["dossier_projet"]):
            info["echec"] = True
            R["lots"].append(info)
            raise SystemExit("cuisson du lot %d en échec (code %d, dossier %s présent=%s) : voir %s" % (i, code, info["dossier_projet"], os.path.isdir(info["dossier_projet"]), journal))
        R["lots"].append(info)
    # piège C2 : une racine demandée mais non cuite (ex. -COOKDIR) -> comparer aux fichiers cuits de tous les lots
    _t_ctl = time.time()
    cuits = set()
    for info in R["lots"]:
        for d, _, fs in os.walk(info["sortie"]):
            for f in fs:
                if f.endswith((".uasset", ".umap")):
                    cuits.add(norm(os.path.join(d, f)).lower().rsplit(".", 1)[0])
    for r in racines_extra:
        parts = r.strip("/").split("/", 1)
        m = mnt.montage(parts[0])
        if not m:
            R["manquantes"].append(r)
            continue
        rel = parts[1] if len(parts) > 1 else ""
        ok = False
        for info in R["lots"]:
            base = mnt.dossier_cuit(info["sortie"], "/" + parts[0]) if m["genre"] != "game" else info["dossier_projet"] + "/Content"
            if base and (norm(base) + "/" + rel).lower() in cuits:
                ok = True
                break
        if not ok:
            R["manquantes"].append(r)
    d_ctl = time.time() - _t_ctl
    duree._ETAPES["cuisson : contrôle des racines cuites"] = round(d_ctl, 1)
    print("  [durée] cuisson : contrôle des racines cuites : %s" % duree.lisible(d_ctl), flush=True)
    if R["manquantes"]:
        print("ALERTE : %d racine(s) demandée(s) NON cuites (ex. %s)" % (len(R["manquantes"]), R["manquantes"][:3]), flush=True)
    json.dump(R, open(dossier_travail + "/cuisson.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return R
