"""Assemblage du NOUVEAU pack nanos à partir des dossiers cuits : ne garde que les dossiers du pack, Assets.toml Forge, garde-fou shaders."""
import json
import os
import shutil

from . import config, toml_assets, ue
from .chemins import EXT_CUIT, Montages, lire_taille_cuite, norm, octets_lisibles

MARQUEUR = ".eco_cook_map"


def dx(p):
    with open(p, "rb") as f:
        b = f.read()
    return b.count(b"DXBC") + b.count(b"DXIL")


def _arbre(d):
    out = {}
    for r, _, fs in os.walk(d):
        for f in fs:
            p = norm(os.path.join(r, f))
            out[norm(os.path.relpath(p, d))] = p
    return out


def _sources_pack(cfg, mnt, dossier_cuit_lot):
    """[(dossier_cuit_absolu, prefixe_dans_pack, libelle)] pour les dossiers du pack + plugins moteur inclus."""
    L = []
    nom = mnt.nom_projet
    for f in cfg["dossiers_pack"]:
        if cfg["plugin"]:
            d = mnt.dossier_cuit(dossier_cuit_lot, "/" + f)
            L.append((d, f + "/Content", f))
        else:
            L.append((norm(dossier_cuit_lot) + "/" + nom + "/Content/" + f, f, f))
    for p in cfg["moteur_inclus"]:
        d = mnt.dossier_cuit(dossier_cuit_lot, "/" + p)
        L.append((d, p + "/Content", p))
    return L


def assembler(cfg, mnt, cuisson, analyse, dossier_travail):
    """-> rapport dict. Écrit sortie/<nom_pack>/ (jamais l'ancien pack)."""
    sortie = norm(os.path.abspath(cfg["sortie"]))
    pack = sortie + "/" + cfg["nom_pack"]
    if cfg["ancien_pack"] and os.path.realpath(pack).lower() == os.path.realpath(cfg["ancien_pack"]).lower():
        raise SystemExit("refus : le nouveau pack serait écrit PAR-DESSUS l'ancien (%s)" % pack)
    if os.path.exists(pack):
        if not os.path.exists(pack + "/" + MARQUEUR):
            raise SystemExit("refus : %s existe et n'a pas été créé par cet outil (pas de %s)" % (pack, MARQUEUR))
        shutil.rmtree(pack)
    os.makedirs(pack)
    R = {"erreurs": [], "alertes": [], "fichiers": 0, "octets": 0}

    # ---- 1. copie des fichiers cuits des dossiers du pack (premier lot qui a le fichier ; doublons comparés par taille)
    vus = {}
    hors = {}
    for lot in cuisson["lots"]:
        for src, pref, libelle in _sources_pack(cfg, mnt, lot["sortie"]):
            if not src or not os.path.isdir(src):
                if libelle in cfg["moteur_inclus"]:
                    R["alertes"].append("plugin moteur %s : rien de cuit dans le lot %d" % (libelle, lot["lot"]))
                continue
            for rel, p in _arbre(src).items():
                if not rel.endswith(EXT_CUIT):
                    continue
                dst = pref + "/" + rel
                t = os.path.getsize(p)
                if dst in vus:
                    if vus[dst] != t:
                        R["alertes"].append("fichier cuit différent entre deux lots : " + dst)
                    continue
                vus[dst] = t
                q = pack + "/" + dst
                os.makedirs(os.path.dirname(q), exist_ok=True)
                shutil.copy2(p, q)
        # ce que le cooker a produit hors des dossiers du pack (information)
        base = lot["dossier_projet"]
        gardes = {os.path.normcase(s[0]) for s in _sources_pack(cfg, mnt, lot["sortie"]) if s[0]}
        for r, ds, fs in os.walk(lot["sortie"]):
            if os.path.normcase(norm(r)) in gardes:
                ds[:] = []
                continue
            for f in fs:
                if f.endswith(EXT_CUIT):
                    k = "/".join(norm(os.path.relpath(r, lot["sortie"])).split("/")[:5])
                    hors[k] = hors.get(k, 0) + os.path.getsize(os.path.join(r, f))
    R["fichiers"] = len(vus)
    R["octets"] = sum(vus.values())
    R["cuit_hors_pack"] = dict(sorted(hors.items(), key=lambda kv: -kv[1])[:20])

    # ---- 2. garde-fou shaders
    archives = [r for lot in cuisson["lots"] for r in _arbre(lot["sortie"]) if r.endswith(".ushaderbytecode")]
    R["archives_shader"] = archives
    if archives:
        raise SystemExit("garde-fou : %d fichier(s) .ushaderbytecode séparés (bShareMaterialShaderCode ?) : %s" % (len(archives), archives[:3]))
    nouveaux = {k: pack + "/" + k for k in vus if k.endswith(".uexp")}
    avec_dx = sum(1 for p in nouveaux.values() if dx(p) > 0)
    sans = []
    comparés = 0
    if cfg["ancien_pack"]:
        for k, p in nouveaux.items():
            o = cfg["ancien_pack"] + "/" + k
            if os.path.exists(o):
                if dx(o) > 0:
                    comparés += 1
                    if dx(p) == 0:
                        sans.append(k)
        R["shaders"] = {"uexp": len(nouveaux), "uexp_avec_shaders": avec_dx, "compares_a_l_ancien_pack": comparés, "perdus": len(sans)}
        if sans:
            raise SystemExit("garde-fou shaders : %d matériaux cuits SANS code de shader alors que l'ancien pack en avait (ex. %s)" % (len(sans), sans[:3]))
        if comparés == 0 and avec_dx == 0 and len(nouveaux) > 0:
            R["alertes"].append("aucun matériau avec code de shader trouvé : contrôle sans valeur, vérifier la cuisson")
    else:
        R["shaders"] = {"uexp": len(nouveaux), "uexp_avec_shaders": avec_dx, "compares_a_l_ancien_pack": 0, "perdus": None}
        if avec_dx == 0 and len(nouveaux) > 0:
            raise SystemExit("garde-fou shaders : aucun fichier cuit ne porte de code de shader (DXBC/DXIL) : matériaux gris à prévoir")

    # ---- 3. Assets.toml
    entrees = {s: [] for s in toml_assets.SECTIONS}
    rapport_cles = {"gardees": 0, "retirees": [], "ajoutees_lua": 0, "ajoutees_cartes": 0, "doublons": []}
    existe_pack = {k.rsplit(".", 1)[0].lower() for k in vus if k.endswith((".uasset", ".umap"))}

    def fichier_present(chemin):
        # `chemin` d'Assets.toml : plugin -> Plug/sous/Asset ; /Game -> Dossier/sous/Asset
        parts = chemin.split("/")
        k = (parts[0] + "/Content/" + "/".join(parts[1:])) if cfg["plugin"] else chemin
        return k.lower() in existe_pack

    deja = set()
    if cfg["ancien_pack"]:
        a = toml_assets.lire(cfg["ancien_pack"] + "/Assets.toml")
        for cle, (section, brut, chemin) in a["entrees"].items():
            if fichier_present(chemin):
                entrees[section].append((cle, brut))
                deja.add(cle)
                rapport_cles["gardees"] += 1
            else:
                rapport_cles["retirees"].append("%s::%s -> %s" % (cfg["nom_pack"], cle, chemin))
    for r in (analyse.get("lua") or {}).get("resolues", []):
        pass  # les clés Lua déjà dans l'ancien pack sont déjà gardées ; sans ancien pack, voir plus bas
    if not cfg["ancien_pack"]:
        packs = toml_assets.inventaire_packs(cfg["packs_assets"]) if cfg["packs_assets"] else {}
        for r in (analyse.get("lua") or {}).get("resolues", []):
            if not config.dans_pack(cfg, r["paquet"]):
                continue
            e = packs.get(r["pack"], {}).get("entrees", {}).get(r["cle"])
            if not e:
                continue
            section, brut, chemin = e
            if r["cle"] in deja:
                rapport_cles["doublons"].append(r["cle"])
                continue
            if fichier_present(chemin):
                entrees[section].append((r["cle"], brut))
                deja.add(r["cle"])
                rapport_cles["ajoutees_lua"] += 1
            else:
                rapport_cles["retirees"].append("%s::%s -> %s (fichier non cuit)" % (r["pack"], r["cle"], chemin))
    for m in cfg["maps"]:
        if not config.dans_pack(cfg, m):
            continue
        nom = m.rsplit("/", 1)[-1]
        chemin = toml_assets.paquet_vers_chemin(m, cfg["plugin"])
        if nom not in deja and fichier_present(chemin):
            entrees["maps"].append((nom, '"%s"' % chemin))
            deja.add(nom)
            rapport_cles["ajoutees_cartes"] += 1
    R["cles"] = rapport_cles
    dossiers_toml = list(cfg["dossiers_pack"]) + list(cfg["moteur_inclus"])
    version = cfg["version_pack"] or "0.0.1"
    if not version.endswith("-cible"):
        version += "-cible"
    toml_assets.ecrire(pack + "/Assets.toml",
                       {"title": cfg["titre_pack"] or cfg["nom_pack"], "author": cfg["auteur_pack"] or "economic-cook-tool", "version": version},
                       cfg["prerequis"], dossiers_toml, ue.version_moteur(mnt), cfg["plugin"], entrees)
    open(pack + "/" + MARQUEUR, "w").write("pack écrit par economic-cook-tool ; peut être régénéré\n")

    # ---- 4. contrôle des clés (fichier présent) sur le toml écrit
    nouveau = toml_assets.lire(pack + "/Assets.toml")
    manque = [c for c, (s, b, ch) in nouveau["entrees"].items() if not fichier_present(ch)]
    R["cles_sans_fichier"] = manque
    if manque:
        raise SystemExit("clés sans fichier dans le nouveau pack : %s" % manque[:5])
    if cfg["packs_assets"]:
        connus = {p.lower() for b in cfg["packs_assets"] if os.path.isdir(b) for p in os.listdir(b)}
        introuvables = [r for r in cfg["prerequis"] if r.lower() not in connus]
        R["prerequis_introuvables"] = introuvables
        for r in introuvables:
            R["alertes"].append("prérequis « %s » introuvable dans les dossiers Assets donnés (le pack le demandera au chargement)" % r)
    R["pack"] = pack
    R["pack_octets"] = sum(os.path.getsize(p) for p in _arbre(pack).values())
    R["pack_fichiers"] = len(_arbre(pack))
    json.dump(R, open(dossier_travail + "/assemblage.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return R
