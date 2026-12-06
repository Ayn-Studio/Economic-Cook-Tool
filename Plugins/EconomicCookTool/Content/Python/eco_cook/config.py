"""Configuration d'une cuisson ciblée (dictionnaire JSON) et résolution des racines."""
import json
import os

from . import lua, toml_assets
from .chemins import Montages, norm

DEFAUT = {
    "uproject": "",
    "moteur": "",                 # racine du moteur ; vide = d'après EngineAssociation
    "maps": [],                   # paquets : /Game/Maps/MaCarte
    "liste_blanche": {"paquets": [], "dossiers": [], "fichier": ""},
    "lua": "",                    # dossier Packages/ d'un serveur nanos (relevé pack::Asset)
    "packs_assets": [],           # dossiers « Assets » de serveurs (résolution des clés par les Assets.toml)
    "ancien_pack": "",            # dossier d'un pack existant (en-tête, clés, tailles « avant »)
    "sortie": "",                 # dossier où écrire le NOUVEAU pack (jamais l'ancien)
    "travail": "",                # dossier des cuissons intermédiaires (D:)
    "nom_pack": "",
    "dossiers_pack": [],          # unreal_folders du pack ; vide = repris de l'ancien pack
    "plugin": None,               # is_plugin_content ; None = repris de l'ancien pack
    "moteur_inclus": [],          # plugins du moteur à embarquer (Water, Landmass...)
    "version_pack": "",
    "titre_pack": "",
    "auteur_pack": "",
    "prerequis": None,            # assets_requirements ; None = repris de l'ancien pack
    "lot_max_caracteres": 11000,  # longueur cumulée des -PACKAGE d'un lot (limite ~16 000 de la ligne de commande)
    "sans_ddc_materiaux": False,  # -nomaterialtranslationddc (après un renommage de masse)
    "threads_shaders_inutilises": 3,   # défaut du moteur ; 0 = ne pas toucher au réglage (12 ralentissait : mesuré par OP1)
    "copie_legere": "",           # dossier d'une copie légère du projet (jonctions) où cuire ; vide = cuire dans le projet
    "dossiers_plugins_en_plus": [],
}


def charger(chemin=None, surcharges=None):
    cfg = json.loads(json.dumps(DEFAUT))
    if chemin:
        with open(chemin, "r", encoding="utf-8-sig") as f:
            cfg.update(json.load(f))
    for k, v in (surcharges or {}).items():
        if v is not None and v != [] and v != "":
            cfg[k] = v
    return cfg


def completer(cfg):
    """Dérive dossiers_pack/plugin/prerequis de l'ancien pack, normalise les chemins. Modifie et renvoie cfg."""
    if cfg["ancien_pack"]:
        t = os.path.join(cfg["ancien_pack"], "Assets.toml")
        if not os.path.isfile(t):
            raise SystemExit("ancien pack sans Assets.toml : " + cfg["ancien_pack"])
        a = toml_assets.lire(t)
        if not cfg["dossiers_pack"]:
            cfg["dossiers_pack"] = a["unreal_folders"]
        if cfg["plugin"] is None:
            cfg["plugin"] = a["plugin"]
        if cfg["prerequis"] is None:
            cfg["prerequis"] = a["requirements"]
        for k, v in (("version_pack", a["version"]), ("titre_pack", a["title"]), ("auteur_pack", a["author"])):
            if not cfg[k]:
                cfg[k] = v
        cfg["_version_unreal_ancien"] = a["version_unreal"]
        if not cfg["nom_pack"]:
            cfg["nom_pack"] = os.path.basename(norm(cfg["ancien_pack"]).rstrip("/"))
    if cfg["plugin"] is None:
        cfg["plugin"] = False
    if cfg["prerequis"] is None:
        cfg["prerequis"] = []
    if not cfg["dossiers_pack"]:
        raise SystemExit("dossiers_pack vide : donner --dossiers (ex. MonDossier) ou --ancien-pack")
    if not cfg["nom_pack"]:
        raise SystemExit("nom_pack vide : donner --nom-pack")
    if not cfg["uproject"]:
        raise SystemExit("uproject manquant")
    cfg["uproject"] = norm(os.path.abspath(cfg["uproject"]))
    return cfg


def prefixes_pack(cfg):
    """Préfixes de paquets appartenant au pack, en minuscules : plugin -> /Dossier ; sinon /Game/Dossier."""
    return [("/" + f if cfg["plugin"] else "/Game/" + f).lower() for f in cfg["dossiers_pack"]]


def dans_pack(cfg, paquet):
    p = paquet.lower()
    return any(p == x or p.startswith(x + "/") for x in prefixes_pack(cfg))


def racines_supplementaires(cfg, mnt, packs):
    """Liste blanche + Lua -> {'paquets': {paquet: raison}, 'lua': {...}, 'alertes': [...]}"""
    rac, alertes = {}, []
    lb = cfg["liste_blanche"]
    entrees = list(lb.get("paquets", [])) + list(lb.get("dossiers", []))
    f = lb.get("fichier")
    if f:
        for ligne in open(f, "r", encoding="utf-8-sig").read().splitlines():
            ligne = ligne.split("#")[0].strip()
            if ligne:
                entrees.append(ligne)
    for e in entrees:
        e = e.strip().rstrip("/")
        if e.endswith("/*"):
            e = e[:-2]
        if mnt.fichier_source(e):
            rac[e] = "liste blanche (asset)"
            continue
        lot = mnt.paquets_du_dossier(e)
        if lot:
            for q in lot:
                rac[q] = "liste blanche (dossier %s)" % e
        else:
            alertes.append("liste blanche : « %s » n'existe pas (ni asset ni dossier)" % e)
    res_lua = None
    if cfg["lua"]:
        rel = lua.scanner(cfg["lua"])
        res_lua = lua.resoudre(rel, packs)
        res_lua["concat"] = rel["concat"]
        res_lua["fichiers"] = rel["fichiers"]
        res_lua["clefs_trouvees"] = len(rel["cles"])
        autres = {}
        for r in res_lua["resolues"]:
            if dans_pack(cfg, r["paquet"]):
                if mnt.fichier_source(r["paquet"]):
                    rac[r["paquet"]] = "Lua %s::%s" % (r["pack"], r["cle"])
                else:
                    alertes.append("Lua cite %s::%s -> %s : fichier source absent du projet" % (r["pack"], r["cle"], r["paquet"]))
            else:
                autres[r["pack"]] = autres.get(r["pack"], 0) + 1
        res_lua["vers_autres_packs"] = autres
        for fch, n, txt in rel["concat"]:
            alertes.append("clé construite par concaténation (à vérifier à la main) : %s:%d  %s" % (fch, n, txt))
    return {"paquets": rac, "lua": res_lua, "alertes": alertes}
