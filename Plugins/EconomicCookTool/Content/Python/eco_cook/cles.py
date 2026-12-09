"""Clés de l'Assets.toml du nouveau pack : union de la référence, du Lua, de la liste blanche et des cartes (Python standard seul).

Règles (README, « Les clés de l'Assets.toml ») :
1. clés de la référence (Assets.toml en ligne ou de l'ancien pack) dont le fichier est cuit -> gardées ;
   en mode superposition, aussi celles dont le fichier est présent en ligne ; les autres -> retirées, avec la raison ;
2. clés citées par le Lua et connues d'un Assets.toml (paquet dans les dossiers du pack) -> ajoutées si absentes ;
3. clés citées par le Lua pour ce pack, inconnues de toute référence, dont l'asset existe dans le projet -> créées sous le nom cité ;
4. assets de la liste blanche (paquets et dossiers) qu'aucune clé ne désigne encore -> clé créée = nom de l'asset ;
5. cartes -> clé = nom de la carte.
Collision (nom déjà pris par un autre chemin) : la clé neuve devient `<Nom>_<DossierParent>`, puis `<Nom>_<DossierParent>_2`, `_3`…,
dans l'ordre alphabétique des chemins (stable d'une cuisson à l'autre) ; alerte au rapport. Une clé citée par le Lua garde son nom.
Section : d'après la classe lue dans l'Asset Registry pendant l'analyse ; sans classe, devinée par le préfixe du nom (alerte).
"""
import re

from . import toml_assets

SECTION_PAR_CLASSE = {
    "World": "maps",
    "StaticMesh": "static_meshes",
    "SkeletalMesh": "skeletal_meshes",
    "SoundWave": "sounds", "SoundCue": "sounds", "MetaSoundSource": "sounds",
    "AnimSequence": "animations", "AnimMontage": "animations", "AnimComposite": "animations", "AnimStreamable": "animations",
    "BlendSpace": "animations", "BlendSpace1D": "animations", "AimOffsetBlendSpace": "animations", "AimOffsetBlendSpace1D": "animations",
    "NiagaraSystem": "particles", "ParticleSystem": "particles",
    "Material": "materials", "MaterialInstanceConstant": "materials",
}
PREFIXES = (("ABP_", "blueprints"), ("WBP_", "blueprints"), ("BP_", "blueprints"), ("SKM_", "skeletal_meshes"), ("SK_", "skeletal_meshes"),
            ("SM_", "static_meshes"), ("NS_", "particles"), ("PS_", "particles"), ("MI_", "materials"), ("M_", "materials"),
            ("AM_", "animations"), ("BS_", "animations"), ("A_", "animations"), ("SC_", "sounds"), ("SW_", "sounds"), ("S_", "sounds"))


def section_de(classe, nom):
    """-> (section, devinee). `classe` = nom court de la classe d'asset (Blueprint, StaticMesh…) ou ''."""
    if classe:
        c = classe.rsplit(".", 1)[-1]
        if c in SECTION_PAR_CLASSE:
            return SECTION_PAR_CLASSE[c], False
        if c.endswith("Blueprint"):          # Blueprint, AnimBlueprint, WidgetBlueprint…
            return "blueprints", False
        return "others", False
    for p, s in PREFIXES:
        if nom.startswith(p):
            return s, True
    return "others", True


def _valeur(chemin):
    return '"%s"' % chemin          # format Forge : Cle = "Dossier/sous/Asset" (chemin du paquet, pas la classe _C)


def planifier(reference, plugin, present, en_ligne=None, dans_pack=None, source_existe=None, lua_resolues=(), lua_neuves=(),
              liste_blanche=(), cartes=(), classes=None, montages_repris=()):
    """Calcule les entrées de l'Assets.toml.

    reference     : {cle: (section, brut, chemin)} (toml_assets.lire(...)['entrees']) ou {}
    present(ch)   : fichier du chemin d'Assets.toml cuit dans le nouveau pack ?
    en_ligne(ch)  : None (pas de superposition) ou fonction -> fichier présent en ligne ?
    dans_pack(pq) : paquet monté (/Plug/... ou /Game/...) dans les dossiers du pack ?
    source_existe(pq) : le paquet a-t-il un fichier source dans le projet ?
    lua_resolues  : [{'pack','cle','section','brut','chemin','paquet','sources','origine'}]
    lua_neuves    : [{'cle','paquet','sources'}]   (clé citée pour ce pack, inconnue des références, asset trouvé dans le projet)
    liste_blanche : [paquet]   cartes : [paquet]   classes : {paquet: classe}
    montages_repris : montages des fichiers cuits repris sans source (raison de retrait propre)
    -> (entrees {section: [(cle, brut)]}, rapport)"""
    classes = classes or {}
    dans_pack = dans_pack or (lambda p: True)
    entrees = {s: [] for s in toml_assets.SECTIONS}
    par_cle = {}                     # cle -> chemin (minuscules)
    par_chemin = {}                  # chemin minuscule -> cle
    R = {"gardees": 0, "gardees_en_ligne": [], "retirees": [], "retirees_detail": [], "ajoutees_lua": 0, "ajoutees_cartes": 0,
         "ajoutees": {"lua": [], "lua_neuves": [], "liste_blanche": [], "cartes": []}, "citees_lua_deja_la": 0,
         "collisions": [], "sections_devinees": [], "doublons": [], "reference": len(reference)}

    def poser(cle, section, brut, chemin):
        entrees[section].append((cle, brut))
        par_cle[cle] = chemin.lower()
        par_chemin.setdefault(chemin.lower(), cle)

    def retirer(cle, chemin, raison, origine="référence"):
        R["retirees"].append("%s -> %s (%s)" % (cle, chemin, raison))
        R["retirees_detail"].append({"cle": cle, "chemin": chemin, "raison": raison, "origine": origine})

    def raison_absent(chemin):
        pq = toml_assets.chemin_vers_paquet(chemin, plugin)
        if pq.strip("/").split("/")[0 if plugin else 1].lower() in {m.lower() for m in montages_repris}:
            return "montage des cuits repris, fichier absent des dossiers repris"
        if not dans_pack(pq):
            return "hors des dossiers du pack"
        if source_existe and not source_existe(pq):
            return "asset absent du projet"
        return "fichier non cuit (hors de cette cuisson)"

    # 1. référence
    for cle, (section, brut, chemin) in reference.items():
        if present(chemin):
            poser(cle, section, brut, chemin)
            R["gardees"] += 1
        elif en_ligne is not None and en_ligne(chemin):
            poser(cle, section, brut, chemin)
            R["gardees"] += 1
            R["gardees_en_ligne"].append(cle)
        else:
            retirer(cle, chemin, raison_absent(chemin))

    def nom_libre(nom, paquet):
        if nom not in par_cle:
            return nom, None
        parent = paquet.strip("/").split("/")[-2] if paquet.count("/") >= 2 else "x"
        base = "%s_%s" % (nom, re.sub(r"[^A-Za-z0-9_]", "_", parent))
        cand, i = base, 2
        while cand in par_cle:
            cand = "%s_%d" % (base, i)
            i += 1
        return cand, "clé « %s » déjà prise par %s : %s reçoit la clé « %s »" % (nom, par_cle[nom], paquet, cand)

    # 2. Lua, clés connues d'un Assets.toml
    for r in sorted(lua_resolues, key=lambda r: (r["cle"], r["pack"])):
        if not dans_pack(r["paquet"]):
            continue
        cle, chemin = r["cle"], r["chemin"]
        if cle in par_cle:
            if par_cle[cle] == chemin.lower():
                R["citees_lua_deja_la"] += 1
            else:
                R["doublons"].append(cle)
                R["collisions"].append("Lua %s::%s -> %s, mais la clé « %s » désigne déjà %s : gardée telle quelle" % (
                    r["pack"], cle, chemin, cle, par_cle[cle]))
            continue
        if present(chemin) or (en_ligne is not None and en_ligne(chemin)):
            poser(cle, r["section"], r["brut"], chemin)
            R["ajoutees_lua"] += 1
            R["ajoutees"]["lua"].append({"cle": cle, "chemin": chemin, "sources": r.get("sources", [])[:3], "origine": r.get("origine", "")})
        else:
            retirer(cle, chemin, "citée par le Lua, " + raison_absent(chemin), "Lua")

    # 3. Lua, clés neuves (nom cité par le Lua)
    for n in sorted(lua_neuves, key=lambda n: (n["cle"], n["paquet"])):
        chemin = toml_assets.paquet_vers_chemin(n["paquet"], plugin)
        if n["cle"] in par_cle:
            if par_cle[n["cle"]] != chemin.lower():
                R["collisions"].append("Lua cite la clé neuve « %s » (%s) mais elle désigne déjà %s : non ajoutée" % (n["cle"], chemin, par_cle[n["cle"]]))
            continue
        if not present(chemin):
            retirer(n["cle"], chemin, "clé neuve citée par le Lua, fichier non cuit", "Lua")
            continue
        section, dev = section_de(classes.get(n["paquet"], ""), n["paquet"].rsplit("/", 1)[-1])
        if dev:
            R["sections_devinees"].append("%s -> %s (classe inconnue, section devinée par le préfixe)" % (n["paquet"], section))
        poser(n["cle"], section, _valeur(chemin), chemin)
        R["ajoutees"]["lua_neuves"].append({"cle": n["cle"], "section": section, "chemin": chemin, "sources": n.get("sources", [])[:3]})

    # 4. liste blanche : asset qu'aucune clé ne désigne encore
    for pq in sorted(set(liste_blanche), key=str.lower):
        if not dans_pack(pq):
            continue
        chemin = toml_assets.paquet_vers_chemin(pq, plugin)
        if chemin.lower() in par_chemin or not present(chemin):
            continue
        nom = pq.rsplit("/", 1)[-1]
        cle, coll = nom_libre(nom, pq)
        if coll:
            R["collisions"].append("liste blanche : " + coll)
        section, dev = section_de(classes.get(pq, ""), nom)
        if dev:
            R["sections_devinees"].append("%s -> %s (classe inconnue, section devinée par le préfixe)" % (pq, section))
        poser(cle, section, _valeur(chemin), chemin)
        R["ajoutees"]["liste_blanche"].append({"cle": cle, "section": section, "chemin": chemin, "classe": classes.get(pq, "")})

    # 5. cartes
    for m in cartes:
        if not dans_pack(m):
            continue
        chemin = toml_assets.paquet_vers_chemin(m, plugin)
        if chemin.lower() in par_chemin or not present(chemin):
            continue
        cle, coll = nom_libre(m.rsplit("/", 1)[-1], m)
        if coll:
            R["collisions"].append("carte : " + coll)
        poser(cle, "maps", _valeur(chemin), chemin)
        R["ajoutees_cartes"] += 1
        R["ajoutees"]["cartes"].append({"cle": cle, "chemin": chemin})
    R["total"] = len(par_cle)
    return entrees, R


def diff(avant, apres):
    """Diff clé à clé de deux dicts d'entrées (toml_assets.lire(...)['entrees']) -> {'ajoutees','retirees','changees'}."""
    a, b = set(avant), set(apres)
    ch = sorted(k for k in a & b if (avant[k][0], avant[k][2].lower()) != (apres[k][0], apres[k][2].lower()))
    return {"ajoutees": sorted(b - a), "retirees": sorted(a - b), "changees": ch}
