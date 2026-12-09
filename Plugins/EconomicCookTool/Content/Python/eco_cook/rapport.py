"""rapport.json + rapport.md (tailles avant/après, retiré par dossier, ajouts liste blanche et Lua, alertes)."""
import json
import os

from . import duree, enligne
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
    if assemblage.get("superposition"):
        assemblage["superposition"]["fichiers_listes"] = list(enligne.ecrire(assemblage["superposition"], sortie, cfg["nom_pack"]))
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
        R["alertes"].append("%d clé(s) de la référence ou du Lua non écrites (voir « Clés Assets.toml » : raison de chacune)" % len(R["cles"]["retirees"]))
    R["cuits_repris"] = assemblage.get("cuits_repris")
    R["superposition"] = {k: v for k, v in (assemblage.get("superposition") or {}).items() if k not in ("a_envoyer", "en_ligne_non_produits")} or None
    if R["superposition"]:
        R["superposition"]["n_en_ligne_non_produits"] = len(assemblage["superposition"]["en_ligne_non_produits"])
        R["superposition"]["n_a_envoyer"] = len(assemblage["superposition"]["a_envoyer"])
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
        lr = analyse["lua"]["resolues"]
        L.append("## Lua : %s fichiers lus, %s clés littérales + %s par concaténation ; %d résolues (%d par concaténation), %d inconnues, "
                 "%d concaténations non résolues ; vers d'autres packs : %s" % (
                     R["lua"].get("fichiers"), R["lua"].get("clefs_trouvees"), R["lua"].get("clefs_concat_resolues", 0), len(lr),
                     sum(1 for r in lr if r.get("origine") == "concaténation"), len(R["lua"].get("inconnues", [])),
                     len(R["lua"].get("concat", [])), R["lua"].get("vers_autres_packs")))
        for r in [r for r in lr if r.get("origine") == "concaténation"][:40]:
            L.append("- résolue par concaténation : `%s::%s` (%s)" % (r["pack"], r["cle"], ", ".join(r.get("sources", [])[:2])))
        for n in R["lua"].get("neuves", [])[:40]:
            L.append("- clé neuve citée par le Lua : `%s` -> %s (%s)" % (n["cle"], n["paquet"], ", ".join(n["sources"][:2])))
        for c in R["lua"].get("concat", [])[:40]:
            L.append("- NON résolue : %s:%d `%s` [%s]" % tuple(c))
    L.append("")
    L.extend(lignes_cles(R["cles"]))
    L.append("")
    if R["cuits_repris"]:
        L.extend(lignes_repris(R["cuits_repris"]))
        L.append("")
    if R["superposition"]:
        L.extend(lignes_superposition(assemblage["superposition"]))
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


def lignes_cles(c):
    """Résumé des clés (rapport, console et journal de la fenêtre)."""
    a = c.get("ajoutees", {})
    L = ["## Clés Assets.toml : %d écrites" % c.get("total", 0),
         "- référence : %s (%d clés)" % (c.get("reference_toml") or "aucune", c.get("reference", 0)),
         "- gardées %d (dont %d grâce aux fichiers en ligne, superposition) ; citées par le Lua et déjà là : %d" % (
             c["gardees"], len(c.get("gardees_en_ligne", [])), c.get("citees_lua_deja_la", 0)),
         "- ajoutées : Lua %d, Lua (clés neuves) %d, liste blanche %d, cartes %d" % (
             len(a.get("lua", [])), len(a.get("lua_neuves", [])), len(a.get("liste_blanche", [])), len(a.get("cartes", []))),
         "- retirées %d ; collisions %d" % (len(c["retirees"]), len(c.get("collisions", [])))]
    for k, titre in (("lua", "ajoutée (Lua)"), ("lua_neuves", "créée (Lua)"), ("liste_blanche", "créée (liste blanche)"), ("cartes", "carte")):
        for e in a.get(k, [])[:60]:
            L.append("  - %s : %s = \"%s\"%s" % (titre, e["cle"], e["chemin"], (" [%s]" % e["section"]) if e.get("section") else ""))
    par_raison = {}
    for r in c.get("retirees_detail", []):
        par_raison.setdefault(r["raison"], []).append(r["cle"])
    for raison, lst in sorted(par_raison.items(), key=lambda kv: -len(kv[1])):
        L.append("  - retirées (%s) : %d : %s%s" % (raison, len(lst), ", ".join(lst[:20]), " …" if len(lst) > 20 else ""))
    for x in c.get("collisions", []):
        L.append("  - COLLISION : " + x)
    d = c.get("diff_reference")
    if d:
        L.append("- diff contre la référence : +%d %s / -%d %s / changées %d %s" % (
            len(d["ajoutees"]), d["ajoutees"][:10], len(d["retirees"]), d["retirees"][:20], len(d["changees"]), d["changees"][:10]))
    return L


def lignes_superposition(D):
    L = ["## Superposition (référence en ligne : %s, %s, %d fichiers)" % (D["reference"], D["reference_genre"], D["fichiers_en_ligne"]),
         "- à envoyer : **%d fichiers, %s** (%d nouveaux, %d changés) ; identiques : %d" % (
             len(D["a_envoyer"]), D.get("octets_a_envoyer_lisible", D["octets_a_envoyer"]), len(D["nouveaux"]), len(D["changes"]), D["identiques"])]
    for x in D["nouveaux"][:30]:
        L.append("  - nouveau : " + x)
    for x in D["changes"][:30]:
        L.append("  - %s : %s" % (x["chemin"], x["detail"]))
    L.append("- en ligne mais non produits par cette cuisson (GARDÉS, jamais supprimés) : %d, dont %d portent une clé gardée" % (
        len(D["en_ligne_non_produits"]), len(D.get("en_ligne_non_produits_cites_par_une_cle", []))))
    if D.get("fichiers_listes"):
        L.append("- listes : %s" % ", ".join(D["fichiers_listes"]))
    return L


def lignes_repris(C):
    """Section « cuits repris » (rapport et console)."""
    I = C.get("imports") or {}
    L = ["## Cuits repris sans source : %d paquets, %d fichiers, %s" % (C["paquets"], C["fichiers"], octets_lisibles(C["octets"])),
         "- racines de la fermeture : %d clés (référence, Lua), %d paquets importés par des paquets cuits du pack" % (
             C["racines"]["cles"], C["racines"]["importes_par_le_pack"])]
    for e in C["sources"]:
        L.append("  - source (priorité %d) %s, montage %s%s : %d paquets disponibles, **%d pris**" % (
            C["sources"].index(e) + 1, e["dossier"], e["montage"], (" [%s]" % ", ".join(e["inclure"])) if e["inclure"] else "",
            e["paquets"], e["paquets_pris"]))
    L.append("- clés gardées : %d %s" % (len(C.get("cles_gardees", [])), C.get("cles_gardees", [])[:20]))
    if C.get("cles_reference_absentes"):
        L.append("- clés de la référence absentes des sources (retirées) : %s" % C["cles_reference_absentes"])
    for x in C.get("lua_sans_cle", []):
        L.append("- citée par le Lua sans clé dans la référence : %s -> %s" % (x["cle"], x["paquet"]))
    L.append("- imports hors montage : %d, fournis par %s ; **manquants : %d**" % (
        I.get("imports", 0), I.get("fournis_par", {}), len({m["paquet"] for m in C.get("manquants", [])})))
    for m in C.get("manquants", [])[:30]:
        L.append("  - MANQUANT %s (importé par %s : %s)" % (m["paquet"], m["importe_par"], m["raison"]))
    L.append("- ignorés (dans les sources, hors fermeture, non embarqués) : %d%s" % (
        len(C["ignores"]), (" : " + ", ".join(C["ignores"][:30]) + (" …" if len(C["ignores"]) > 30 else "")) if C["ignores"] else ""))
    pris_ailleurs = [q for q, i in C["paquets_detail"].items() if i["rang"] > 0]
    if pris_ailleurs:
        L.append("- pris dans une source de priorité inférieure (absents des précédentes) : %s" % pris_ailleurs[:30])
    return L
