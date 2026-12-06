"""Analyse : ce dont les maps ont besoin (fermeture Asset Registry), liste blanche, Lua, tailles estimées, croisements."""
import json
import os
import re

from . import config, toml_assets, ue
from .chemins import Montages, lire_taille_cuite, norm, octets_lisibles

SCRIPT_UE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyse_ue.py")


def racines_cartes(cfg, mnt):
    """Cartes + acteurs externes World Partition (disque). -> ({paquet: raison}, [alertes])"""
    rac, al = {}, []
    for m in cfg["maps"]:
        if not mnt.fichier_source(m):
            al.append("carte introuvable dans le projet : " + m)
            continue
        rac[m] = "carte"
        ext = mnt.acteurs_externes(m)
        for q in ext:
            rac[q] = "acteur externe de " + m.rsplit("/", 1)[-1]
    return rac, al


def fermeture_ue(cfg, mnt, uproject_travail, racines, dossier_travail):
    ent = norm(dossier_travail + "/analyse_entree.json")
    sor = norm(dossier_travail + "/analyse_sortie.json")
    os.makedirs(dossier_travail, exist_ok=True)
    if os.path.exists(sor):
        os.remove(sor)
    json.dump({"racines": sorted(racines)}, open(ent, "w", encoding="utf-8"))
    cmd = [ue.exe_cmd(mnt), uproject_travail, "-run=pythonscript", "-script=" + norm(SCRIPT_UE), "-unattended", "-nopause",
           "-nosplash", "-NullRHI", "-stdout", "-FullStdOutLogOutput"]
    print("analyse : fermeture par l'Asset Registry (%d racines)" % len(racines), flush=True)
    ue.lancer(cmd, dossier_travail + "/analyse_ue.log", env={"ECOCOOK_ENTREE": ent, "ECOCOOK_SORTIE": sor})
    if not os.path.exists(sor):
        raise SystemExit("l'analyse Unreal n'a rien écrit : voir " + dossier_travail + "/analyse_ue.log")
    return json.load(open(sor, encoding="utf-8"))


def cle_ancien(cfg, paquet):
    """Paquet du pack -> clé relative dans l'ancien pack (sans extension)."""
    p = paquet.strip("/")
    if cfg["plugin"]:
        a, b = p.split("/", 1)
        return a + "/Content/" + b
    return p.split("/", 1)[1]


def estimer(cfg, mnt, fermeture, rac_extra):
    """Classe la fermeture, estime les tailles. -> dict"""
    P = fermeture["paquets"]
    dans, hors, manquants, generes = {}, {}, [], 0
    for nom, info in P.items():
        if nom.startswith(("/Script/",)):
            continue
        if config.dans_pack(cfg, nom):
            dans[nom] = info
        else:
            parts = nom.strip("/").split("/")
            if parts[0].lower() == "game" and len(parts) > 2:
                k = "/Game/" + parts[1]
            else:
                k = "/" + parts[0]
            hors.setdefault(k, []).append(nom)
    for nom in dans:
        if not mnt.fichier_source(nom):
            manquants.append(nom)
    for k, lst in hors.items():
        if k == "/Engine" or k.startswith("/Engine"):
            continue
        for nom in lst:
            if not mnt.fichier_source(nom):
                manquants.append(nom)
    R = {"paquets_total": len(P), "paquets_dans_pack": len(dans), "durs": sum(1 for i in dans.values() if i["dur"]),
         "souples_seuls": sum(1 for i in dans.values() if not i["dur"]),
         "hors_pack": {k: len(v) for k, v in sorted(hors.items(), key=lambda kv: -len(kv[1]))},
         "hors_pack_exemples": {k: v[:5] for k, v in hors.items()},
         "manquants": sorted(set(manquants))[:200], "n_manquants": len(set(manquants)),
         "absents_du_registre": fermeture.get("absents_du_registre", [])[:50]}
    # tailles
    src_total = sum(mnt.taille_source(n) for n in dans)
    R["taille_source"] = src_total
    ancien = None
    if cfg["ancien_pack"]:
        ancien = lire_taille_cuite(cfg["ancien_pack"])
        avant = sum(ancien.values())
        gardes, utilises = 0, set()
        inconnus_src = 0
        idx = {x.lower(): x for x in ancien}
        for n in dans:
            k = idx.get(cle_ancien(cfg, n).lower())
            if k:
                gardes += ancien[k]
                utilises.add(k)
            else:
                inconnus_src += mnt.taille_source(n)
        generes_octets = sum(v for k, v in ancien.items() if "_generated_" in k.lower() and k not in utilises)
        # paquets cuits par le cooker lui-même (cellules WP générées) : conservés
        for k in list(ancien):
            if "_generated_" in k.lower():
                utilises.add(k)
        retires = {}
        for k, v in ancien.items():
            if k not in utilises:
                parts = k.split("/")
                d = "/".join(parts[:4] if cfg["plugin"] else parts[:2])
                retires[d] = retires.get(d, 0) + v
        R["avant_octets"] = avant
        R["estimation_apres_octets"] = gardes + generes_octets + inconnus_src
        R["retire_estime_octets"] = sum(retires.values())
        R["retire_par_dossier"] = dict(sorted(retires.items(), key=lambda kv: -kv[1])[:40])
        R["inconnus_ancien_taille_source"] = inconnus_src
        R["_ancien_cles_retirees"] = [k for k in ancien if k not in utilises]
    return R


def croisements(cfg, retirees, dossiers_assets, exclus):
    """Parmi les paquets retirés du pack, lesquels sont cités par les .uasset d'autres packs ? -> {pack: {paquet: n}}"""
    if not retirees:
        return {}
    pref = [re.escape(f) for f in cfg["dossiers_pack"]]
    if not cfg["plugin"]:
        pat = re.compile(rb"/Game/(?:" + "|".join(pref).encode() + rb")/[A-Za-z0-9_\-\./]+")
    else:
        pat = re.compile(rb"/(?:" + "|".join(pref).encode() + rb")/[A-Za-z0-9_\-\./]+")
    ret = set()
    for k in retirees:
        if cfg["plugin"]:
            a, b = k.split("/Content/", 1) if "/Content/" in k else (k.split("/", 1)[0], k.split("/", 1)[-1])
            ret.add(("/" + a + "/" + b).lower())
        else:
            ret.add(("/Game/" + k).lower())
    out = {}
    for base in dossiers_assets:
        if not os.path.isdir(base):
            continue
        for pack in os.listdir(base):
            if pack in exclus or pack in out:
                continue
            d = os.path.join(base, pack)
            trouves = {}
            for r, _, fs in os.walk(d):
                for f in fs:
                    if f.endswith((".uasset", ".umap")):
                        try:
                            b = open(os.path.join(r, f), "rb").read()
                        except OSError:
                            continue
                        for m in pat.finditer(b):
                            nom = m.group(0).decode("ascii", "ignore").split(".")[0].lower().rstrip("/")
                            if nom in ret:
                                trouves[nom] = trouves.get(nom, 0) + 1
            if trouves:
                out[pack] = dict(sorted(trouves.items(), key=lambda kv: -kv[1])[:30])
                out[pack]["_total"] = len(trouves)
    return out


def analyser(cfg, dossier_travail, uproject_travail, lancer_ue=True):
    """Analyse complète. Écrit analyse.json dans dossier_travail. Renvoie le dict."""
    cfg = config.completer(cfg)
    mnt = Montages(cfg["uproject"], cfg["moteur"] or None, cfg["dossiers_plugins_en_plus"])
    packs = toml_assets.inventaire_packs(cfg["packs_assets"]) if cfg["packs_assets"] else {}
    alertes = []
    rc, al = racines_cartes(cfg, mnt)
    alertes += al
    extra = config.racines_supplementaires(cfg, mnt, packs)
    alertes += extra["alertes"]
    racines = dict(rc)
    for k, v in extra["paquets"].items():
        racines.setdefault(k, v)
    R = {"cartes": cfg["maps"], "racines": {"cartes_et_externes": len(rc), "liste_blanche_et_lua": len(extra["paquets"])},
         "liste_blanche_lua": extra["paquets"],
         "lua": None if not extra["lua"] else {k: v for k, v in extra["lua"].items() if k != "resolues"} |
         {"resolues": [{"pack": r["pack"], "cle": r["cle"], "paquet": r["paquet"]} for r in extra["lua"]["resolues"]]}}
    if lancer_ue:
        fer = fermeture_ue(cfg, mnt, uproject_travail, list(racines), dossier_travail)
        R["fermeture"] = estimer(cfg, mnt, fer, extra)
        retirees = R["fermeture"].pop("_ancien_cles_retirees", [])
        R["fermeture"]["paquets_noms"] = None
        os.makedirs(dossier_travail, exist_ok=True)
        json.dump(sorted(fer["paquets"]), open(dossier_travail + "/fermeture_paquets.json", "w", encoding="utf-8"))
        if cfg["ancien_pack"] and cfg.get("croiser", True) and retirees:
            R["croisements"] = croisements(cfg, retirees, cfg["packs_assets"], {cfg["nom_pack"], os.path.basename(norm(cfg["ancien_pack"]).rstrip("/"))})
    R["alertes"] = alertes
    json.dump(R, open(dossier_travail + "/analyse.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return R


def resume(R):
    f = R.get("fermeture")
    L = ["Cartes : " + ", ".join(R["cartes"]),
         "Racines : %(cartes_et_externes)d carte(s)+acteurs externes, %(liste_blanche_et_lua)d liste blanche/Lua" % R["racines"]]
    if f:
        L.append("Fermeture : %d paquets (%d dans le pack : %d durs, %d souples seuls)" % (f["paquets_total"], f["paquets_dans_pack"], f["durs"], f["souples_seuls"]))
        L.append("Hors pack : " + ", ".join("%s %d" % kv for kv in list(f["hors_pack"].items())[:6]))
        if "avant_octets" in f:
            L.append("Avant %s -> après estimé %s (retiré ~%s)" % (octets_lisibles(f["avant_octets"]), octets_lisibles(f["estimation_apres_octets"]), octets_lisibles(f["retire_estime_octets"])))
        L.append("Estimation : %s source ; cuit attendu ≈ %s à %s (1,05 à 1,45 × l'estimation, écart mesuré sur trois projets de test)" % (
            octets_lisibles(f["taille_source"]), octets_lisibles(int(f["taille_source"] * 1.05)), octets_lisibles(int(f["taille_source"] * 1.45))))
        if f["n_manquants"]:
            L.append("ALERTE %d paquets cités mais sans fichier source" % f["n_manquants"])
    for a in R["alertes"][:15]:
        L.append("ALERTE " + a)
    return "\n".join(L)
