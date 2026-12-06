"""rapport.json + rapport.md (tailles avant/après, retiré par dossier, ajouts liste blanche et Lua, alertes)."""
import json
import os

from . import duree
from .chemins import lire_taille_cuite, norm, octets_lisibles


def _taille_dossier(d):
    t = 0
    for r, _, fs in os.walk(d):
        for f in fs:
            try:
                t += os.path.getsize(os.path.join(r, f))
            except OSError:
                pass
    return t


def ecrire(cfg, analyse, cuisson, assemblage, duree_s, sortie):
    R = {"nom_pack": cfg["nom_pack"], "cartes": cfg["maps"], "duree_secondes": round(duree_s),
         "pack": assemblage["pack"], "pack_octets": assemblage["pack_octets"], "pack_fichiers": assemblage["pack_fichiers"]}
    avant = {}
    for p in ([cfg["ancien_pack"]] if cfg["ancien_pack"] else []) + list(cfg.get("avant_packs", [])):
        if p and os.path.isdir(p):
            avant[os.path.basename(norm(p).rstrip("/"))] = _taille_dossier(p)
    R["avant"] = avant
    R["avant_total_octets"] = sum(avant.values())
    f = analyse.get("fermeture", {})
    R["estimation_analyse"] = {k: f.get(k) for k in ("avant_octets", "estimation_apres_octets", "retire_estime_octets", "retire_par_dossier")}
    R["ajoutes"] = {"liste_blanche_et_lua": analyse.get("liste_blanche_lua", {})}
    R["lua"] = {k: v for k, v in (analyse.get("lua") or {}).items() if k != "resolues"}
    R["verification_imports"] = assemblage.get("verification_imports")
    R["cles"] = assemblage["cles"]
    R["cuit_hors_pack"] = assemblage["cuit_hors_pack"]
    R["croisements"] = analyse.get("croisements", {})
    R["shaders"] = assemblage["shaders"]
    R["cuisson"] = [{k: l[k] for k in ("lot", "code", "cuits", "n_erreurs", "n_racines")} for l in cuisson["lots"]]
    R["alertes"] = analyse.get("alertes", []) + assemblage["alertes"]
    if f.get("n_manquants"):
        R["alertes"].append("%d paquets de la fermeture n'ont pas de fichier source (exemples : %s)" % (f["n_manquants"], f["manquants"][:3]))
    for pk, d in R["croisements"].items():
        R["alertes"].append("CROISEMENT : %d paquet(s) retiré(s) du pack sont cités par le pack « %s »" % (d.get("_total", 0), pk))
    if R["cles"]["retirees"]:
        R["alertes"].append("%d clé(s) de l'ancien pack non écrites (fichier retiré)" % len(R["cles"]["retirees"]))
    if cuisson.get("manquantes"):
        R["alertes"].append("%d racine(s) de la liste blanche/Lua demandée(s) mais NON cuites : %s" % (len(cuisson["manquantes"]), cuisson["manquantes"][:5]))
    R["cuisson_erreurs_total"] = sum(l["n_erreurs"] for l in cuisson["lots"])
    R["durees"] = duree.toutes()
    R["pack_precedent"] = assemblage.get("pack_precedent")
    R["liens_durs"] = {"liens": assemblage.get("liens_durs"), "copies": assemblage.get("copies")}
    R["plugins_non_fournis"] = f.get("plugins_non_fournis", {})
    base = norm(os.path.abspath(sortie)) + "/rapport_" + cfg["nom_pack"]
    json.dump(R, open(base + ".json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    L = ["# Rapport de cuisson ciblée : %s" % cfg["nom_pack"], "",
         "Cartes : " + ", ".join(cfg["maps"]), "Durée : %d min" % (duree_s // 60), ""]
    L.append("## Tailles")
    for k, v in avant.items():
        L.append("- avant, %s : %s" % (k, octets_lisibles(v)))
    L.append("- avant, total : %s" % octets_lisibles(R["avant_total_octets"]))
    L.append("- **après (pack %s) : %s, %d fichiers**" % (cfg["nom_pack"], octets_lisibles(R["pack_octets"]), R["pack_fichiers"]))
    if R["avant_total_octets"]:
        L.append("- gain : %s (%.0f %%)" % (octets_lisibles(R["avant_total_octets"] - R["pack_octets"]), 100.0 * (1 - R["pack_octets"] / R["avant_total_octets"])))
    if f.get("taille_source"):
        L.append("- estimation de l'analyse (taille source) : %s ; cuit attendu ≈ %s à %s (1,05 à 1,45 ×) ; réel : %s" % (
            octets_lisibles(f["taille_source"]), octets_lisibles(int(f["taille_source"] * 1.05)), octets_lisibles(int(f["taille_source"] * 1.45)), octets_lisibles(R["pack_octets"])))
    e = R["estimation_analyse"]
    if e.get("avant_octets"):
        L.append("- estimation avant cuisson : %s (réel %s)" % (octets_lisibles(e["estimation_apres_octets"]), octets_lisibles(R["pack_octets"])))
        L.append("")
        L.append("## Retiré de l'ancien pack, par dossier (estimation)")
        for d, n in list(e["retire_par_dossier"].items())[:25]:
            L.append("- %s : %s" % (d, octets_lisibles(n)))
    L.append("")
    L.append("## Ajouts par la liste blanche et le Lua (%d paquets)" % len(R["ajoutes"]["liste_blanche_et_lua"]))
    for p, raison in list(R["ajoutes"]["liste_blanche_et_lua"].items())[:60]:
        L.append("- %s  (%s)" % (p, raison))
    if R["lua"]:
        L.append("")
        L.append("## Lua : %s fichiers lus, %s clés `pack::Asset`, %d résolues, %d inconnues, vers d'autres packs : %s" % (
            R["lua"].get("fichiers"), R["lua"].get("clefs_trouvees"), len(analyse["lua"]["resolues"]), len(R["lua"].get("inconnues", [])),
            R["lua"].get("vers_autres_packs")))
    L.append("")
    L.append("## Clés Assets.toml")
    L.append("- gardées %d, ajoutées (Lua) %d, cartes %d, retirées %d" % (R["cles"]["gardees"], R["cles"]["ajoutees_lua"], R["cles"]["ajoutees_cartes"], len(R["cles"]["retirees"])))
    L.append("")
    if R["verification_imports"]:
        L.append("## Vérification des imports : code %d" % R["verification_imports"]["code"])
        L.append("```")
        L.append(R["verification_imports"]["sortie"])
        L.append("```")
    if R["durees"]:
        L.append("## Durée de chaque étape")
        for k, v in R["durees"].items():
            L.append("- %s : %s" % (k, duree.lisible(v)))
        L.append("- total (analyse + cuisson + assemblage, hors écriture de ce rapport) : %s" % duree.lisible(duree_s))
        L.append("")
    if R["pack_precedent"]:
        L.append("## Ancien pack gardé : `%s` (un seul précédent est conservé ; supprimer à la main quand il ne sert plus)" % R["pack_precedent"])
        L.append("")
    if R["plugins_non_fournis"]:
        L.append("## Montages hors pack atteints par des références dures (paquets durs) : %s" % R["plugins_non_fournis"])
        L.append("")
    L.append("## Shaders : %s" % R["shaders"])
    L.append("## Cuisson : %s ; erreurs au journal : %d" % (R["cuisson"], R["cuisson_erreurs_total"]))
    L.append("")
    L.append("## Alertes (%d)" % len(R["alertes"]))
    for a in R["alertes"][:80]:
        L.append("- " + a)
    open(base + ".md", "w", encoding="utf-8").write("\n".join(L) + "\n")
    return R, base
