"""Assemblage du NOUVEAU pack nanos à partir des dossiers cuits : ne garde que les dossiers du pack, Assets.toml Forge, garde-fou shaders.

Atomique : tout est écrit dans `<pack>.tmp_eco` ; l'ancien pack n'est touché qu'après TOUS les contrôles (il devient alors `<pack>.precedent`,
un seul gardé). Un échec ou Ctrl+C laisse l'ancien pack intact et supprime le dossier temporaire."""
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor

from . import cles as cles_mod, config, duree, enligne, repris, toml_assets, ue
from .chemins import EXT_CUIT, Montages, lire_taille_cuite, norm, octets_lisibles

import re
from . import analyse as analyse_mod

_RE_PLUGIN_CUIT = re.compile(r"(?:^|/)Plugins/(?:[^/]+/)*?([^/]+)/Content(?:/|$)")
MARQUEUR = ".eco_cook_map"
SUFFIXE_TMP = ".tmp_eco"
SUFFIXE_PRECEDENT = ".precedent"
_BLOC = 4 << 20


def dx(p):
    """Nombre d'occurrences DXBC/DXIL du fichier (conservé pour les tests et les outils)."""
    with open(p, "rb") as f:
        b = f.read()
    return b.count(b"DXBC") + b.count(b"DXIL")


def a_dx(p):
    """Vrai dès qu'un DXBC/DXIL est trouvé : lecture par blocs, arrêt au premier (recouvrement de 3 octets entre blocs)."""
    queue = b""
    with open(p, "rb") as f:
        while True:
            b = f.read(_BLOC)
            if not b:
                return False
            b = queue + b
            if b"DXBC" in b or b"DXIL" in b:
                return True
            queue = b[-3:]


def a_dx_liste(chemins, taches=None):
    """{chemin: bool} calculé en parallèle (la lecture de fichiers relâche le GIL)."""
    chemins = list(chemins)
    if not chemins:
        return {}
    n = taches or min(16, max(4, (os.cpu_count() or 4)))
    with ThreadPoolExecutor(max_workers=n) as ex:
        return dict(zip(chemins, ex.map(a_dx, chemins)))


def fichiers_citant(chemins, noms):
    """{nom: nb de fichiers} : combien de .uasset/.umap contiennent un chemin de paquet « /Nom/... » (en-tête, sans lire les .uexp)."""
    noms = list(noms)
    if not noms or not chemins:
        return {}
    rx = re.compile(rb"(?<![A-Za-z0-9_])/(" + b"|".join(re.escape(n.encode()) for n in noms) + rb")/")

    def un(p):
        with open(p, "rb") as f:
            return {m.group(1).decode() for m in rx.finditer(f.read())}

    out = {}
    with ThreadPoolExecutor(max_workers=min(16, max(4, os.cpu_count() or 4))) as ex:
        for s in ex.map(un, chemins):
            for n in s:
                out[n] = out.get(n, 0) + 1
    return out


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


def _lier_ou_copier(src, dst, stats):
    """Lien dur (instantané, 0 octet de plus) ; copie si autre volume ou erreur. Les deux noms sont indépendants : supprimer l'un laisse l'autre."""
    try:
        os.link(src, dst)
        stats["liens"] += 1
    except OSError:
        shutil.copy2(src, dst)
        stats["copies"] += 1


def _supprimer_dossier(d):
    def _ro(fonction, chemin, _i):
        import stat
        os.chmod(chemin, stat.S_IWRITE)
        fonction(chemin)
    if not os.path.exists(d):
        return
    import sys
    if sys.version_info >= (3, 12):
        shutil.rmtree(d, onexc=lambda f, p, e: _ro(f, p, e))
    else:
        shutil.rmtree(d, onerror=_ro)


def assembler(cfg, mnt, cuisson, analyse, dossier_travail):
    """-> rapport dict. Écrit sortie/<nom_pack>/ (jamais l'ancien pack) ; l'ancien pack n'est remplacé qu'à la toute fin."""
    sortie = norm(os.path.abspath(cfg["sortie"]))
    pack = sortie + "/" + cfg["nom_pack"]
    tmp = pack + SUFFIXE_TMP
    precedent = pack + SUFFIXE_PRECEDENT
    if cfg["ancien_pack"] and os.path.realpath(pack).lower() == os.path.realpath(cfg["ancien_pack"]).lower():
        raise SystemExit("refus : le nouveau pack serait écrit PAR-DESSUS l'ancien (%s)" % pack)
    if os.path.exists(pack) and not os.path.exists(pack + "/" + MARQUEUR):
        raise SystemExit("refus : %s existe et n'a pas été créé par cet outil (pas de %s)" % (pack, MARQUEUR))
    if os.path.exists(precedent) and not os.path.exists(precedent + "/" + MARQUEUR):
        raise SystemExit("refus : %s existe et n'a pas été créé par cet outil (pas de %s)" % (precedent, MARQUEUR))
    if os.path.exists(tmp):
        if not os.path.exists(tmp + "/" + MARQUEUR):
            raise SystemExit("refus : %s existe et n'a pas été créé par cet outil (pas de %s)" % (tmp, MARQUEUR))
        _supprimer_dossier(tmp)          # reste d'un assemblage interrompu
    os.makedirs(tmp)
    with open(tmp + "/" + MARQUEUR, "w", encoding="utf-8") as f:   # marqueur en premier
        f.write("pack écrit par economic-cook-tool ; peut être régénéré\n")
    try:
        with duree.etape("assemblage"):
            R = _assembler_dans(cfg, mnt, cuisson, analyse, dossier_travail, tmp, pack)
        # --- tous les contrôles sont passés : on bascule (ancien -> .precedent, tmp -> pack)
        a_restaurer = False
        if os.path.exists(pack):
            _supprimer_dossier(precedent)
            os.replace(pack, precedent)
            a_restaurer = True
        try:
            os.replace(tmp, pack)
        except BaseException:
            if a_restaurer and not os.path.exists(pack):
                os.replace(precedent, pack)
            raise
        R["pack"] = pack
        R["pack_precedent"] = precedent if a_restaurer else None
    except BaseException:
        _supprimer_dossier(tmp)          # y compris Ctrl+C : l'ancien pack n'a pas bougé
        raise
    with duree.etape("assemblage : taille du pack", afficher=False):
        arbre = _arbre(pack)
        R["pack_octets"] = sum(os.path.getsize(p) for p in arbre.values())
        R["pack_fichiers"] = len(arbre)
    with open(dossier_travail + "/assemblage.json", "w", encoding="utf-8") as f:
        json.dump(R, f, indent=1, ensure_ascii=False)
    return R


def _bilan_repris(cfg, mnt, R, reference, entrees, existe_pack, analyse, dossier_travail):
    """Complète R['cuits_repris'] (clés gardées, clés citées par le Lua sans clé, imports fournis ou manquants) ; échec explicite si un
    import dur manque (le détail est écrit dans <travail>/cuits_repris.json avant l'arrêt)."""
    C = R["cuits_repris"]
    F = C.pop("_F")
    plugin = cfg["plugin"]
    mont = {m.lower() for m in repris.montages(cfg)}

    def du_repris(chemin):
        return repris.montage_de(toml_assets.chemin_vers_paquet(chemin, plugin), plugin) in mont
    C["cles_gardees"] = sorted(c for c, (_s, _b, ch) in entrees.items() if du_repris(ch))
    C["cles_reference_absentes"] = sorted(c for c, (_s, _b, ch) in reference.items() if du_repris(ch) and c not in entrees)
    noms = {}
    for q in repris.Sources(cfg).tous().values():
        noms.setdefault(q[1].rsplit("/", 1)[-1].lower(), q[1])
    # clé citée par le Lua pour ce pack, inconnue de la référence, dont l'asset est dans les sources repris : signalée (pas de clé inventée)
    C["lua_sans_cle"] = []
    for d in (analyse.get("lua") or {}).get("inconnues_detail", []) or []:
        if d.get("pack") == cfg["nom_pack"] and d["cle"].lower() in noms and d["cle"] not in entrees:
            C["lua_sans_cle"].append({"cle": d["cle"], "paquet": noms[d["cle"].lower()], "sources": d.get("sources", [])[:2]})
            R["alertes"].append("cuits repris : le Lua cite %s::%s (%s) ; l'asset existe dans les cuits repris (%s) mais la référence n'a PAS de clé : "
                                "non reprise ; ajouter la clé à l'Assets.toml de référence" % (
                                    cfg["nom_pack"], d["cle"], ", ".join(d.get("sources", [])[:2]), noms[d["cle"].lower()]))
    if not reference:
        R["alertes"].append("cuits repris : pas d'Assets.toml de référence : seuls les paquets importés par le pack sont repris, sans clé")
    for c in C["cles_reference_absentes"]:
        R["alertes"].append("cuits repris : clé de référence %s -> %s : absente de tous les dossiers repris (clé retirée)" % (c, reference[c][2]))
    I = repris.controler(cfg, mnt, existe_pack, F, config.inventaire(cfg))
    C["imports"] = I
    for x in C["illisibles"]:
        R["alertes"].append("cuits repris : imports illisibles pour %s (%s) : à passer au vérificateur CUE4Parse" % (x["fichier"], x["erreur"]))
    for m in I["souples_manquants"]:
        R["alertes"].append("cuits repris : référence souple manquante %s (depuis %s : %s)" % (m["paquet"], m["importe_par"], m["raison"]))
    if C["ignores"]:
        R["alertes"].append("NOTE cuits repris : %d paquet(s) des dossiers sources hors de la fermeture des imports, non embarqués (ex. %s)" % (
            len(C["ignores"]), C["ignores"][:3]))
    durs = [m for m in C["manquants_dans_les_montages"] if not m["racine"] and m["genre"] == "dur"] + I["manquants"]
    C["manquants"] = durs
    n_manq = len({m["paquet"] for m in durs})
    print("  cuits repris : %d clés gardées ; %d imports hors montage lus (%s) ; %d paquet(s) manquant(s)" % (
        len(C["cles_gardees"]), I["imports"], ", ".join("%s %d" % kv for kv in sorted(I["fournis_par"].items(), key=lambda kv: -kv[1])), n_manq),
        flush=True)
    if durs:
        with open(dossier_travail + "/cuits_repris.json", "w", encoding="utf-8") as f:
            json.dump(C, f, indent=1, ensure_ascii=False, default=list)
        raise SystemExit("cuits repris : %d import(s) dur(s) introuvable(s), le pack serait cassé (ancien pack intact) :\n%s\n(détail : %s/cuits_repris.json ; "
                         "ajouter un dossier source qui les contient, ou les fournir par le pack ou un prérequis)" % (
                             n_manq, "\n".join("  - %s  importé par %s : %s" % (m["paquet"], m["importe_par"], m["raison"]) for m in durs[:30]),
                             dossier_travail))


def _assembler_dans(cfg, mnt, cuisson, analyse, dossier_travail, pack, pack_final):
    """Écrit tout le pack dans `pack` (le dossier temporaire) et fait les contrôles. `pack_final` : nom définitif (messages)."""
    R = {"erreurs": [], "alertes": [], "fichiers": 0, "octets": 0}

    # ---- 1. fichiers cuits des dossiers du pack (premier lot qui a le fichier ; doublons comparés par taille) : liens durs
    stats = {"liens": 0, "copies": 0}
    vus = {}
    hors = {}
    plugins_cuits = {}
    with duree.etape("assemblage : fichiers cuits (liens durs)"):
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
                    _lier_ou_copier(p, q, stats)
            # ce que le cooker a produit hors des dossiers du pack (information)
            gardes = {os.path.normcase(s[0]) for s in _sources_pack(cfg, mnt, lot["sortie"]) if s[0]}
            for r, ds, fs in os.walk(lot["sortie"]):
                if os.path.normcase(norm(r)) in gardes:
                    ds[:] = []
                    continue
                rel = norm(os.path.relpath(r, lot["sortie"]))
                m = _RE_PLUGIN_CUIT.search(rel)
                for f in fs:
                    if f.endswith(EXT_CUIT):
                        k = "/".join(rel.split("/")[:5])
                        hors[k] = hors.get(k, 0) + os.path.getsize(os.path.join(r, f))
                        if m and f.endswith((".uasset", ".umap")):
                            plugins_cuits[m.group(1)] = plugins_cuits.get(m.group(1), 0) + 1
    # ---- 1 bis. fichiers déjà cuits sans source (cuits_repris) : fermeture des imports à partir des clés et des paquets cuits qui les
    # importent, reliée telle quelle sous son montage ; un fichier cuit par l'outil l'emporte
    repris_vus = {}
    if cfg.get("_cuits_repris"):
        with duree.etape("assemblage : cuits repris (fermeture des imports, liens durs)"):
            ref0 = toml_assets.lire(cfg["_toml_reference"])["entrees"] if cfg.get("_toml_reference") else {}
            racines = repris.racines_cles(cfg, ref0, (analyse.get("lua") or {}).get("resolues", []))
            n_cles = len(racines)
            chemins = {repris.paquet_de(k, cfg["plugin"]): pack + "/" + k for k in vus if k.endswith((".uasset", ".umap"))}
            imp_pack, ko_pack = repris.imports_vers_montages(cfg, chemins)
            for x, importateur in sorted(imp_pack.items()):
                racines.setdefault(x, "importé par %s (paquet cuit du pack)" % importateur)
            F = repris.fermeture(cfg, racines)
            conflits = []
            for dst, p in sorted(F["fichiers"].items()):
                if dst in vus:
                    conflits.append(dst)
                    continue
                q = pack + "/" + dst
                os.makedirs(os.path.dirname(q), exist_ok=True)
                _lier_ou_copier(p, q, stats)
                repris_vus[dst] = os.path.getsize(p)
            if conflits:
                R["alertes"].append("cuits repris : %d fichier(s) aussi produits par la cuisson : la version cuite l'emporte (ex. %s)" % (len(conflits), conflits[:3]))
            par_source = {}
            for pq, info in F["paquets"].items():
                par_source[info["source"]] = par_source.get(info["source"], 0) + 1
            R["cuits_repris"] = {
                "sources": [dict(e, paquets_pris=par_source.get(e["dossier"], 0)) for e in F["par_entree"]],
                "racines": {"cles": n_cles, "importes_par_le_pack": len(racines) - n_cles},
                "paquets": len(F["paquets"]), "fichiers": len(repris_vus), "octets": sum(repris_vus.values()), "conflits": conflits,
                "paquets_detail": F["paquets"], "ignores": F["ignores"], "masques": F["masques"],
                "manquants_dans_les_montages": F["manquants"],
                "illisibles": F["illisibles"] + [{"fichier": f, "erreur": e} for f, e in sorted(ko_pack.items())],
                "_F": F}
        print("  cuits repris : %d paquets (%d fichiers, %s) sous %s, depuis %s ; %d paquets des sources ignorés (hors fermeture)" % (
            len(F["paquets"]), len(repris_vus), octets_lisibles(sum(repris_vus.values())), ", ".join(repris.montages(cfg)),
            ", ".join("%s : %d" % (os.path.basename(k.rstrip("/")) or k, v) for k, v in par_source.items()), len(F["ignores"])), flush=True)
    R["fichiers"] = len(vus) + len(repris_vus)
    R["octets"] = sum(vus.values()) + sum(repris_vus.values())
    R["liens_durs"] = stats["liens"]
    R["copies"] = stats["copies"]
    R["cuit_hors_pack"] = dict(sorted(hors.items(), key=lambda kv: -kv[1])[:20])
    packs = toml_assets.inventaire_packs(cfg["packs_assets"]) if cfg["packs_assets"] else {}
    R["plugins_cuits_non_fournis"] = {}
    with duree.etape("assemblage : plugins cités par le pack"):
        # le cooker cuit aussi du contenu de plugins que personne n'utilise : on n'alerte que si un paquet du pack CITE le montage
        candidats = {n: c for n, c in plugins_cuits.items() if analyse_mod.alerte_montage(cfg, "/" + n, c, packs)}
        cites = fichiers_citant(["%s/%s" % (pack, k) for k in vus if k.endswith((".uasset", ".umap"))], candidats)
    non_cites = {}
    for nom, n in sorted(candidats.items(), key=lambda kv: -kv[1]):
        if cites.get(nom):
            R["plugins_cuits_non_fournis"][nom] = n
            R["alertes"].append(analyse_mod.alerte_montage(cfg, "/" + nom, n, packs).replace(
                "paquets cuits de", "paquets cuits (cités par %d fichiers du pack) de" % cites[nom]))
        else:
            non_cites[nom] = n
    R["plugins_cuits_non_cites"] = non_cites
    if non_cites:
        R["alertes"].append("NOTE : le cooker a aussi cuit du contenu de plugins que ni le pack ni un prérequis ne fournit et qu'AUCUN fichier du pack ne cite "
                            "(ignoré) : %s. S'ils manquent en jeu, les ajouter aux plugins du moteur (moteur_inclus) ou à un prérequis"
                            % ", ".join("/%s %d" % kv for kv in list(non_cites.items())[:10]))
    print("  assemblage : %d fichiers (%d liens durs, %d copies)" % (len(vus), stats["liens"], stats["copies"]), flush=True)

    # ---- 2. garde-fou shaders
    with duree.etape("assemblage : contrôle des shaders"):
        archives = [r for lot in cuisson["lots"] for r in _arbre(lot["sortie"]) if r.endswith(".ushaderbytecode")]
        R["archives_shader"] = archives
        if archives:
            raise SystemExit("garde-fou : %d fichier(s) .ushaderbytecode séparés (bShareMaterialShaderCode ?) : %s" % (len(archives), archives[:3]))
        nouveaux = {k: pack + "/" + k for k in vus if k.endswith(".uexp")}
        dx_nouv = a_dx_liste(nouveaux.values())
        avec_dx = sum(1 for v in dx_nouv.values() if v)
        sans = []
        comparés = 0
        if cfg.get("_ancien_pack_cuit"):
            anciens = {k: cfg["ancien_pack"] + "/" + k for k in nouveaux if os.path.exists(cfg["ancien_pack"] + "/" + k)}
            dx_anc = a_dx_liste(anciens.values())
            for k, o in anciens.items():
                if dx_anc[o]:
                    comparés += 1
                    if not dx_nouv[nouveaux[k]]:
                        sans.append(k)
            R["shaders"] = {"uexp": len(nouveaux), "uexp_avec_shaders": avec_dx, "compares_a_l_ancien_pack": comparés, "perdus": len(sans)}
            if sans:
                raise SystemExit("garde-fou shaders : %d matériaux cuits SANS code de shader alors que l'ancien pack en avait (ex. %s)" % (len(sans), sans[:3]))
            if comparés == 0 and avec_dx == 0 and len(nouveaux) > 0:
                R["alertes"].append("aucun matériau avec code de shader trouvé : contrôle sans valeur, vérifier la cuisson")
        else:
            # pas d'ancien pack CUIT (rien, ou seulement un Assets.toml de référence) : repli sur « au moins un .uexp avec DXBC/DXIL »
            R["shaders"] = {"uexp": len(nouveaux), "uexp_avec_shaders": avec_dx, "compares_a_l_ancien_pack": 0, "perdus": None,
                            "mode": "repli : au moins un .uexp avec DXBC/DXIL (pas d'ancien pack cuit pour comparer)"}
            if avec_dx == 0 and len(nouveaux) > 0:
                raise SystemExit("garde-fou shaders : aucun fichier cuit ne porte de code de shader (DXBC/DXIL) : matériaux gris à prévoir")
            if cfg.get("_toml_reference"):
                R["alertes"].append("NOTE garde-fou des shaders : référence sans pack cuit, comparaison matériau par matériau impossible ; "
                                    "contrôle de repli passé (%d .uexp sur %d portent du code de shader)" % (avec_dx, len(nouveaux)))

    # ---- 3. Assets.toml
    t_toml = duree.etape("assemblage : Assets.toml et clés")
    t_toml.__enter__()
    existe_pack = {k.rsplit(".", 1)[0].lower() for k in list(vus) + list(repris_vus) if k.endswith((".uasset", ".umap"))}
    mont_repris = {m.lower() for m in repris.montages(cfg)}

    def dans_pack_ou_repris(q):
        return config.dans_pack(cfg, q) or (q.strip("/").split("/")[0 if cfg["plugin"] else 1].lower() in mont_repris)

    def cle_fichier(chemin):
        # `chemin` d'Assets.toml : plugin -> Plug/sous/Asset ; /Game -> Dossier/sous/Asset  => chemin relatif dans le pack, sans extension
        parts = chemin.split("/")
        return (parts[0] + "/Content/" + "/".join(parts[1:])) if cfg["plugin"] else chemin

    def fichier_present(chemin):
        return cle_fichier(chemin).lower() in existe_pack

    ref_en_ligne = None
    en_ligne = None
    if cfg.get("superposer"):
        ref_en_ligne = enligne.EnLigne(cfg["en_ligne"], cfg["nom_pack"])

        def en_ligne(chemin):
            k = cle_fichier(chemin)
            return ref_en_ligne.a(k + ".uasset") or ref_en_ligne.a(k + ".umap")
    reference = toml_assets.lire(cfg["_toml_reference"])["entrees"] if cfg.get("_toml_reference") else {}
    lua_r = analyse.get("lua") or {}
    entrees, rapport_cles = cles_mod.planifier(
        reference, cfg["plugin"], fichier_present, en_ligne=en_ligne, dans_pack=dans_pack_ou_repris,
        source_existe=lambda q: bool(mnt.fichier_source(q)), lua_resolues=[r for r in lua_r.get("resolues", []) if "chemin" in r],
        lua_neuves=lua_r.get("neuves", []), liste_blanche=analyse.get("liste_blanche", []), cartes=cfg["maps"],
        classes=analyse.get("classes", {}), montages_repris=repris.montages(cfg))
    rapport_cles["reference_toml"] = cfg.get("_toml_reference", "")
    for c in rapport_cles["collisions"]:
        R["alertes"].append("COLLISION de clé : " + c)
    for s in rapport_cles["sections_devinees"]:
        R["alertes"].append("section devinée : " + s)
    R["cles"] = rapport_cles
    dossiers_toml = list(cfg["dossiers_pack"]) + list(cfg["moteur_inclus"])
    dossiers_toml += [m for m in repris.montages(cfg) if m.lower() not in {x.lower() for x in dossiers_toml}]
    if ref_en_ligne is not None and cfg.get("_toml_reference"):
        # superposition : les dossiers déjà montés en ligne le restent (sinon les fichiers gardés en ligne ne seraient plus montés)
        ref_dossiers = toml_assets.lire(cfg["_toml_reference"])["unreal_folders"]
        dossiers_toml = ref_dossiers + [d for d in dossiers_toml if d.lower() not in {x.lower() for x in ref_dossiers}]
    version = cfg["version_pack"] or "0.0.1"
    if not version.endswith("-cible"):
        version += "-cible"
    toml_assets.ecrire(pack + "/Assets.toml",
                       {"title": cfg["titre_pack"] or cfg["nom_pack"], "author": cfg["auteur_pack"] or "economic-cook-tool", "version": version},
                       cfg["prerequis"], dossiers_toml, ue.version_moteur(mnt), cfg["plugin"], entrees)

    # ---- 4. contrôle des clés (fichier présent, ou en ligne en superposition) sur le toml écrit
    nouveau = toml_assets.lire(pack + "/Assets.toml")
    manque = [c for c, (s, b, ch) in nouveau["entrees"].items() if not fichier_present(ch) and not (en_ligne and en_ligne(ch))]
    if reference:
        rapport_cles["diff_reference"] = cles_mod.diff(reference, nouveau["entrees"])
    R["cles_sans_fichier"] = manque
    if manque:
        raise SystemExit("clés sans fichier dans le nouveau pack : %s" % manque[:5])
    if cfg["packs_assets"]:
        connus = {p.lower() for b in cfg["packs_assets"] if os.path.isdir(b) for p in os.listdir(b)}
        introuvables = [r for r in cfg["prerequis"] if r.lower() not in connus]
        R["prerequis_introuvables"] = introuvables
        for r in introuvables:
            R["alertes"].append("prérequis « %s » introuvable dans les dossiers Assets donnés (le pack le demandera au chargement)" % r)
    t_toml.__exit__(None, None, None)

    # ---- 4 bis. cuits repris : clés gardées, clés absentes de la référence, imports fournis ou manquants
    if repris_vus:
        with duree.etape("assemblage : imports des cuits repris"):
            _bilan_repris(cfg, mnt, R, reference, nouveau["entrees"], existe_pack, analyse, dossier_travail)

    # ---- 5. superposition : liste minimale des fichiers à envoyer
    if ref_en_ligne is not None:
        with duree.etape("assemblage : superposition (md5 et delta)"):
            autres = list(cfg.get("en_ligne_copies") or []) + ([cfg["ancien_pack"]] if cfg.get("_ancien_pack_cuit") else [])
            if os.path.isdir(pack_final + SUFFIXE_PRECEDENT):
                autres.append(pack_final + SUFFIXE_PRECEDENT)
            D = enligne.delta(pack, ref_en_ligne, autres)
            gardes = {cle_fichier(reference[c][2]).lower() for c in rapport_cles["gardees_en_ligne"] if c in reference}
            D["en_ligne_non_produits_cites_par_une_cle"] = [x for x in D["en_ligne_non_produits"] if x.lower().rsplit(".", 1)[0] in gardes]
            D["octets_a_envoyer_lisible"] = octets_lisibles(D["octets_a_envoyer"])
            R["superposition"] = D
            print("  superposition : %d fichiers à envoyer (%s : %d nouveaux, %d changés dont %d bruit probable du cooker), %d identiques ; "
                  "%d fichiers en ligne non produits par cette cuisson (gardés, listés)" % (
                      len(D["a_envoyer"]), D["octets_a_envoyer_lisible"], len(D["nouveaux"]), len(D["changes"]),
                      sum(1 for c in D["changes"] if c["bruit"]), D["identiques"], len(D["en_ligne_non_produits"])), flush=True)
    return R
