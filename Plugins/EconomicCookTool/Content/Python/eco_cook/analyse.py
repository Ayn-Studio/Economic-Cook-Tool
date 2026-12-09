"""Analyse : ce dont les maps ont besoin (fermeture Asset Registry), liste blanche, Lua, tailles estimées, croisements."""
import json
import os
import re

from . import config, duree, toml_assets, ue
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


def fermeture_ue(cfg, mnt, uproject_travail, racines, dossier_travail, classes_de=()):
    ent = norm(dossier_travail + "/analyse_entree.json")
    sor = norm(dossier_travail + "/analyse_sortie.json")
    os.makedirs(dossier_travail, exist_ok=True)
    if os.path.exists(sor):
        os.remove(sor)
    json.dump({"racines": sorted(racines), "classes_de": sorted(set(classes_de))}, open(ent, "w", encoding="utf-8"))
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


def montages_fournis(cfg, packs):
    """({racine_minuscule: 'pack'}, {racine_minuscule: 'prérequis'}) : montages que le jeu aura au chargement, hors pack cuit."""
    packs = packs or {}
    fournis = {}
    for m in cfg.get("moteur_inclus", []):
        fournis["/" + m.lower()] = "moteur_inclus"
    for nom, info in packs.items():
        pref = "/" if info.get("plugin") else "/game/"
        for f in info.get("unreal_folders", []):
            fournis.setdefault((pref + f).lower(), nom)
    return fournis


def plugins_non_fournis(cfg, fermeture, packs):
    """Alertes : racines hors pack atteintes par au moins une référence DURE (hors /Engine, /Script) dont le montage n'est ni dans
    moteur_inclus, ni dans les unreal_folders d'un pack des dossiers Assets donnés, ni d'un prérequis.
    -> (alertes, {racine: nb_paquets_durs})"""
    P = fermeture["paquets"]
    fournis = montages_fournis(cfg, packs)
    requis = {r.lower() for r in (cfg.get("prerequis") or [])}
    durs = {}
    for nom, info in P.items():
        if nom.startswith(("/Script/", "/Engine/")) or nom == "/Engine" or config.dans_pack(cfg, nom) or not info.get("dur"):
            continue
        parts = nom.strip("/").split("/")
        k = ("/Game/" + parts[1]) if parts[0].lower() == "game" and len(parts) > 2 else "/" + parts[0]
        durs[k] = durs.get(k, 0) + 1
    alertes, manquants = [], {}
    for k, n in sorted(durs.items(), key=lambda kv: -kv[1]):
        al = alerte_montage(cfg, k, n, packs, "durs")
        if al:
            manquants[k] = n
            alertes.append(al)
    return alertes, manquants


def alerte_montage(cfg, racine, n, packs, genre="cuits"):
    """Texte d'alerte si le montage `racine` (/Water, /Game/Dossier) n'est fourni par rien (ni moteur_inclus, ni pack prérequis), sinon None."""
    fournis = montages_fournis(cfg, packs)
    requis = {r.lower() for r in (cfg.get("prerequis") or [])}
    four = fournis.get(racine.lower())
    if four == "moteur_inclus" or (four and four.lower() in requis):
        return None
    court = racine.rsplit("/", 1)[-1]
    if four:
        return ("PLUGIN/DOSSIER HORS PACK : %d paquets %s de %s sont fournis par le pack « %s », qui n'est PAS dans les prérequis du nouveau pack "
                "(l'ajouter aux prérequis, sinon le pack sera cassé au chargement)" % (n, genre, racine, four))
    if racine.lower().startswith("/game"):
        return ("DOSSIER HORS PACK : %d paquets %s de %s ne seront dans aucun pack (dossier du projet hors des dossiers du pack : "
                "l'ajouter aux dossiers du pack, ou à un pack prérequis)" % (n, genre, racine))
    return ("PLUGIN MOTEUR NON FOURNI : %d paquets %s de %s ne seront dans aucun pack : ajouter %s aux plugins du moteur (moteur_inclus) "
            "ou à un pack prérequis ?" % (n, genre, racine, court))


def estimer(cfg, mnt, fermeture, rac_extra, packs=None):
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
    R["alertes_plugins"], R["plugins_non_fournis"] = plugins_non_fournis(cfg, fermeture, packs)
    # tailles
    src_total = sum(mnt.taille_source(n) for n in dans)
    R["taille_source"] = src_total
    ancien = None
    if cfg.get("_ancien_pack_cuit"):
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


VERSION_ANALYSE = "0.7.2"   # change quand le contenu de analyse.json change : invalide les analyses mises de côté
CLES_EMPREINTE = ("uproject", "moteur", "maps", "liste_blanche", "lua", "packs_assets", "ancien_pack", "assets_toml_reference", "nom_pack", "dossiers_pack", "plugin",
                  "moteur_inclus", "avant_packs", "dossiers_plugins_en_plus", "prerequis")


def _stat_fichier(p):
    try:
        s = os.stat(p)
        return [s.st_mtime_ns, s.st_size]
    except OSError:
        return None


def empreinte(cfg, mnt, racines):
    """Résumé de ce dont dépend l'analyse : réglages utiles + date/taille des .uasset/.umap des cartes et des racines
    + liste blanche en fichier + Assets.toml de l'ancien pack. Deux analyses de même empreinte donnent le même résultat."""
    cles = {k: cfg.get(k) for k in CLES_EMPREINTE}
    if cfg.get("cuits_repris"):          # seulement si utilisée : les empreintes des configs sans cette option ne changent pas
        cles["cuits_repris"] = cfg["cuits_repris"]
    fich = {}
    for r in sorted(racines):
        src = mnt.fichier_source(r)
        fich[r] = _stat_fichier(src) if src else None
    aux = {}
    lbf = (cfg.get("liste_blanche") or {}).get("fichier")
    if lbf:
        aux["liste_blanche_fichier"] = _stat_fichier(lbf)
    if cfg.get("_toml_reference"):
        aux["toml_reference"] = _stat_fichier(cfg["_toml_reference"])
    for b in cfg.get("packs_assets") or []:
        aux["assets:" + b] = _stat_fichier(b)
    if cfg.get("lua") and os.path.isdir(cfg["lua"]):
        aux["lua"] = _stat_fichier(cfg["lua"])
    import hashlib
    brut = json.dumps({"v": VERSION_ANALYSE, "cfg": cles, "racines": fich, "aux": aux}, sort_keys=True, default=str)
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()


def analyse_fraiche(dossier_travail, emp):
    """analyse.json déjà écrite pour la même empreinte ? -> dict ou None."""
    try:
        with open(dossier_travail + "/analyse_empreinte.json", encoding="utf-8") as f:
            e = json.load(f)
        if e.get("empreinte") != emp:
            return None
        for n in ("analyse.json", "fermeture_paquets.json"):
            if not os.path.isfile(dossier_travail + "/" + n):
                return None
        with open(dossier_travail + "/analyse.json", encoding="utf-8") as f:
            R = json.load(f)
        R["_reutilisee_depuis"] = e.get("heure", "")
        return R
    except (OSError, ValueError):
        return None


def analyser(cfg, dossier_travail, uproject_travail, lancer_ue=True, reutiliser=False):
    """Analyse complète. Écrit analyse.json dans dossier_travail. Renvoie le dict.
    reutiliser=True : si une analyse de même empreinte existe déjà dans dossier_travail, elle est reprise sans relancer Unreal."""
    cfg = config.completer(cfg)
    mnt = Montages(cfg["uproject"], cfg["moteur"] or None, cfg["dossiers_plugins_en_plus"])
    packs = config.inventaire(cfg)
    alertes = list(cfg.get("_notes", []))
    rc, al = racines_cartes(cfg, mnt)
    alertes += al
    extra = config.racines_supplementaires(cfg, mnt, packs)
    alertes += extra["alertes"]
    racines = dict(rc)
    for k, v in extra["paquets"].items():
        racines.setdefault(k, v)
    R = {"cartes": cfg["maps"], "racines": {"cartes_et_externes": len(rc), "liste_blanche_et_lua": len(extra["paquets"])},
         "liste_blanche_lua": extra["paquets"], "liste_blanche": extra["liste_blanche"],
         "lua": None if not extra["lua"] else {k: v for k, v in extra["lua"].items() if k != "resolues"} |
         {"resolues": [{k: r[k] for k in ("pack", "cle", "paquet", "section", "brut", "chemin", "origine", "sources")}
                       for r in extra["lua"]["resolues"]]}}
    classes_de = list(extra["liste_blanche"]) + [n["paquet"] for n in ((extra["lua"] or {}).get("neuves") or [])]
    emp = empreinte(cfg, mnt, list(racines)) if lancer_ue else ""
    if lancer_ue and reutiliser:
        R0 = analyse_fraiche(dossier_travail, emp)
        if R0:
            # le relevé Lua et la liste blanche sont refaits (rapides, sans Unreal) : seule la fermeture d'Unreal est reprise
            for k in ("lua", "liste_blanche_lua", "liste_blanche", "racines", "cartes"):
                R0[k] = R[k]
            R0["alertes"] = alertes + [a for a in R0.get("alertes", []) if a not in alertes and "concaténation" not in a and not a.startswith("Lua cite")]
            print("analyse : réutilisée (même config, mêmes cartes et racines, faite à %s) : Unreal n'est pas relancé ; --reanalyser pour la refaire"
                  % R0["_reutilisee_depuis"], flush=True)
            return R0
    if lancer_ue:
        with duree.etape("analyse : fermeture Asset Registry (Unreal)"):
            fer = fermeture_ue(cfg, mnt, uproject_travail, list(racines), dossier_travail, classes_de)
        R["classes"] = fer.get("classes", {})
        with duree.etape("analyse : estimation", afficher=False):
            R["fermeture"] = estimer(cfg, mnt, fer, extra, packs)
        retirees = R["fermeture"].pop("_ancien_cles_retirees", [])
        R["fermeture"]["paquets_noms"] = None
        os.makedirs(dossier_travail, exist_ok=True)
        with open(dossier_travail + "/fermeture_paquets.json", "w", encoding="utf-8") as f:
            json.dump(sorted(fer["paquets"]), f)
        for a in R["fermeture"].get("alertes_plugins", []):
            alertes.append(a)
        if cfg.get("_ancien_pack_cuit") and cfg.get("croiser", True) and retirees:
            with duree.etape("analyse : croisements avec les autres packs"):
                R["croisements"] = croisements(cfg, retirees, cfg["packs_assets"], {cfg["nom_pack"], os.path.basename(norm(cfg["ancien_pack"]).rstrip("/"))})
    R["alertes"] = alertes
    with open(dossier_travail + "/analyse.json", "w", encoding="utf-8") as f:
        json.dump(R, f, indent=1, ensure_ascii=False)
    if lancer_ue:
        import time
        with open(dossier_travail + "/analyse_empreinte.json", "w", encoding="utf-8") as f:
            json.dump({"empreinte": emp, "heure": time.strftime("%d/%m %H:%M"), "version": VERSION_ANALYSE}, f)
    return R


def recharger(cfg, dossier_travail, mnt):
    """analyse.json d'un travail déjà cuit (action « assembler ») ; relevé Lua et liste blanche refaits (rapides, sans Unreal)."""
    cfg = config.completer(cfg)
    try:
        with open(dossier_travail + "/analyse.json", encoding="utf-8") as f:
            R = json.load(f)
    except OSError:
        raise SystemExit("assembler : pas d'analyse.json dans " + dossier_travail)
    packs = config.inventaire(cfg)
    extra = config.racines_supplementaires(cfg, mnt, packs)
    anciennes = set(R.get("liste_blanche_lua", {}))
    nouvelles = set(extra["paquets"])
    R["liste_blanche_lua"] = extra["paquets"]
    R["liste_blanche"] = extra["liste_blanche"]
    R["lua"] = None if not extra["lua"] else {k: v for k, v in extra["lua"].items() if k != "resolues"} | {
        "resolues": [{k: r[k] for k in ("pack", "cle", "paquet", "section", "brut", "chemin", "origine", "sources")} for r in extra["lua"]["resolues"]]}
    R["alertes"] = list(cfg.get("_notes", [])) + extra["alertes"] + [a for a in R.get("alertes", []) if a.startswith(("PLUGIN", "DOSSIER"))]
    # les imports des cuits repris ne sont pas signalés ici : le contrôle des imports de l'assemblage dit lesquels manquent vraiment
    nouvelles = {q for q in nouvelles if not str(extra["paquets"][q]).startswith("cuits repris")}
    if nouvelles - anciennes:
        R["alertes"].append("assembler : %d racine(s) de la liste blanche/Lua n'étaient pas dans la cuisson reprise (ex. %s) : relancer « cuire »"
                            % (len(nouvelles - anciennes), sorted(nouvelles - anciennes)[:3]))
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
    plug = (f or {}).get("alertes_plugins", [])
    for a in plug:                       # les alertes de plugins non fournis d'abord : elles cassent le pack
        L.append("ALERTE " + a)
    for a in [x for x in R["alertes"] if x not in plug][:15]:
        L.append("ALERTE " + a)
    return "\n".join(L)
