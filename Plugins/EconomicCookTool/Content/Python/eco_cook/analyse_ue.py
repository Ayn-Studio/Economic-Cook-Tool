"""Exécuté DANS Unreal (-run=pythonscript ou éditeur) : fermeture des dépendances par l'Asset Registry.

Entrée  : fichier JSON dont le chemin est dans la variable d'environnement ECOCOOK_ENTREE
          {"racines": ["/Mount/Paquet", ...], "ignorer_prefixes": ["/Engine/", "/Script/"]}
          "classes_de": ["/Mount/Paquet", ...] (facultatif : paquets dont on veut la classe d'asset)
Sortie  : fichier JSON ECOCOOK_SORTIE
          {"paquets": {nom: {"dur": bool, "parent": nom}}, "absents_du_registre": [...], "classes": {paquet: "Blueprint"}, "stats": {...}}
`dur` = atteint par au moins une référence dure (sinon uniquement par des références souples).
"""
import json
import os
import time

import unreal


def _options(dur, souple):
    o = unreal.AssetRegistryDependencyOptions()
    for k, v in (("include_hard_package_references", dur), ("include_soft_package_references", souple),
                 ("include_searchable_names", False), ("include_soft_management_references", False),
                 ("include_hard_management_references", False)):
        try:
            o.set_editor_property(k, v)
        except Exception as e:  # noqa
            unreal.log_warning("option %s : %s" % (k, e))
    return o


def main():
    entree = json.load(open(os.environ["ECOCOOK_ENTREE"], encoding="utf-8"))
    sortie = os.environ["ECOCOOK_SORTIE"]
    ignorer = tuple(entree.get("ignorer_prefixes", ["/Script/", "/Engine/"]))
    t0 = time.time()
    ar = unreal.AssetRegistryHelpers.get_asset_registry()
    ar.search_all_assets(True)
    unreal.log("ECOCOOK registre pret en %.0f s" % (time.time() - t0))
    opt_dur = _options(True, False)
    opt_tout = _options(True, True)

    paquets = {}
    pile = []
    for r in entree["racines"]:
        paquets[r] = {"dur": True, "parent": ""}
        pile.append(r)
    absents = []
    n = 0
    while pile:
        p = pile.pop()
        n += 1
        if p.startswith(ignorer):
            continue
        try:
            deps_tout = [str(d) for d in ar.get_dependencies(p, opt_tout)]
            deps_dur = {str(d) for d in ar.get_dependencies(p, opt_dur)}
        except Exception as e:  # noqa
            absents.append(p)
            unreal.log_warning("dependances %s : %s" % (p, e))
            continue
        # le parent dur l'emporte : un paquet marqué souple devient dur s'il est atteint dur plus tard
        courant_dur = paquets[p]["dur"]
        for d in deps_tout:
            if d.startswith("/Script/"):
                continue
            est_dur = courant_dur and d in deps_dur
            if d not in paquets:
                paquets[d] = {"dur": est_dur, "parent": p}
                pile.append(d)
            elif est_dur and not paquets[d]["dur"]:
                paquets[d]["dur"] = True
                pile.append(d)  # ses propres dépendances deviennent « dures » aussi
        if n % 5000 == 0:
            unreal.log("ECOCOOK %d paquets visites, %d trouves" % (n, len(paquets)))
    # classe des assets dont l'outil peut créer la clé (liste blanche, clés neuves du Lua) : section de l'Assets.toml
    classes = {}
    for p in entree.get("classes_de", []):
        try:
            donnees = ar.get_assets_by_package_name(p)
        except Exception as e:  # noqa
            unreal.log_warning("classe %s : %s" % (p, e))
            continue
        nom = p.rsplit("/", 1)[-1]
        choix = [d for d in donnees if str(d.asset_name) == nom] or list(donnees)
        if choix:
            d = choix[0]
            c = ""
            try:
                c = str(d.asset_class_path.get_editor_property("asset_name"))
            except Exception:  # noqa
                try:
                    c = str(d.asset_class_path.asset_name)
                except Exception:  # noqa
                    c = str(getattr(d, "asset_class", "") or "")
            classes[p] = c
    json.dump({"paquets": paquets, "absents_du_registre": absents, "classes": classes,
               "stats": {"visites": n, "total": len(paquets), "secondes": round(time.time() - t0, 1)}},
              open(sortie, "w", encoding="utf-8"))
    unreal.log("ECOCOOK fin : %d paquets en %.0f s -> %s" % (len(paquets), time.time() - t0, sortie))


main()
