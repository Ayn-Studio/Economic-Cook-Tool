"""Fichiers déjà cuits SANS source Unreal, repris tels quels dans le pack (option `cuits_repris`).

Cas réel : un montage cuit par quelqu'un d'autre (seuls les .uasset/.uexp existent) dont des clés d'Assets.toml sont utilisées par le jeu.
L'outil ne peut pas le recuire : il en reprend la FERMETURE DES IMPORTS, à partir des clés gardées (référence, Lua) et des paquets cuits du
pack qui importent ce montage. Chaque paquet est cherché dans les dossiers sources, par ordre de priorité (le premier qui l'a gagne, avec
ses .uexp/.ubulk du même dossier), relié (lien dur, sinon copie) sous son montage ; les fichiers non atteints sont ignorés et comptés.
Les imports hors du montage doivent être fournis par le pack assemblé, le moteur ou un pack prérequis ; ceux qui vivent dans un montage
que l'outil cuit (dossiers du pack, plugins du moteur inclus) deviennent des racines de la cuisson. Un import dur introuvable fait échouer
l'assemblage (ancien pack intact), liste à l'appui.

Entrées de config, par ordre de priorité (plusieurs entrées peuvent viser le même montage) :
  {"dossier": "<dossier cuit>", "montage": "MonMontage", "inclure": ["Ocean"], "tout": false}
  dossier : le dossier du montage (qui contient Content/), ou son Content/, ou un sous-dossier de Content/ (seul ce sous-dossier compte) ;
  inclure : facultatif, sous-dossiers de Content/ à considérer (défaut : tout) ;
  tout    : facultatif, reprendre TOUS les fichiers de l'entrée au lieu de la seule fermeture (déconseillé)."""
import os

from . import imports_cuits, toml_assets
from .chemins import EXT_CUIT, norm


def normaliser(cfg):
    """Valide cfg['cuits_repris'] -> cfg['_cuits_repris'] (avec 'racine' = dossier qui joue le rôle de Content/ du montage et 'prefixe'
    = chemin dans le pack). Lève SystemExit sur une entrée invalide."""
    L = []
    for i, e in enumerate(cfg.get("cuits_repris") or []):
        if isinstance(e, str):                       # forme courte « dossier=montage » (ligne de commande)
            if "=" not in e:
                raise SystemExit("cuits_repris : « %s » : attendu DOSSIER=MONTAGE" % e)
            d, m = e.rsplit("=", 1)
            e = {"dossier": d, "montage": m}
        d = norm(os.path.abspath(e.get("dossier") or ""))
        m = (e.get("montage") or "").strip().strip("/")
        if not e.get("dossier") or not os.path.isdir(d):
            raise SystemExit("cuits_repris[%d] : dossier introuvable : %s" % (i, e.get("dossier")))
        if not m or "/" in m:
            raise SystemExit("cuits_repris[%d] : montage invalide « %s » (nom du dossier racine monté, ex. MonMontage)" % (i, e.get("montage")))
        if m.lower() in {x.lower() for x in cfg.get("dossiers_pack") or []}:
            raise SystemExit("cuits_repris[%d] : le montage %s est aussi un dossier cuit du pack (dossiers_pack) : choisir l'un ou l'autre" % (i, m))
        racine, sous = _localiser(d, m, bool(cfg.get("plugin")))
        inclure = [x.strip("/") for x in (e.get("inclure") or []) if x.strip("/")]
        if sous:
            inclure = [sous + "/" + x for x in inclure] if inclure else [sous]
        for x in inclure:
            if not os.path.isdir(racine + "/" + x):
                raise SystemExit("cuits_repris[%d] : sous-dossier « %s » absent de %s" % (i, x, racine))
        L.append({"dossier": d, "montage": m, "inclure": inclure, "racine": racine, "tout": bool(e.get("tout")), "rang": i,
                  "prefixe": (m + "/Content") if cfg.get("plugin") else m})
    cfg["_cuits_repris"] = L
    return L


def _localiser(d, montage, plugin):
    """-> (racine = dossier qui joue le rôle de Content/ du montage, sous-dossier imposé par le chemin donné ou '')."""
    parts = d.split("/")
    low = [p.lower() for p in parts]
    ml = montage.lower()
    if plugin:
        if os.path.isdir(d + "/Content") and low[-1] == ml:
            return d + "/Content", ""
        for k in range(len(parts) - 2, -1, -1):             # …/<montage>/Content[/sous]
            if low[k] == ml and low[k + 1] == "content":
                return "/".join(parts[:k + 2]), "/".join(parts[k + 2:])
        return d, ""
    for k in range(len(parts) - 1, -1, -1):                 # …/<montage>[/sous]
        if low[k] == ml:
            return "/".join(parts[:k + 1]), "/".join(parts[k + 1:])
    return d, ""


def montages(cfg):
    out = []
    for e in cfg.get("_cuits_repris") or []:
        if e["montage"].lower() not in {m.lower() for m in out}:
            out.append(e["montage"])
    return out


def montage_de(paquet, plugin):
    """'/MonMontage/X/Y' -> 'monmontage' (plugin) ; '/Game/MonMontage/X' -> 'monmontage' (/Game)."""
    p = paquet.strip("/").split("/")
    if plugin:
        return p[0].lower()
    return p[1].lower() if len(p) > 1 and p[0].lower() == "game" else ""


def paquet_de(dst, plugin):
    """Chemin dans le pack (MonMontage/Content/X/Y.uasset) -> paquet monté (/MonMontage/X/Y) ; None si ce n'est pas un .uasset/.umap."""
    if not dst.endswith((".uasset", ".umap")):
        return None
    sans = dst.rsplit(".", 1)[0]
    if plugin:
        m, reste = sans.split("/Content/", 1)
        return "/%s/%s" % (m, reste)
    return "/Game/" + sans


class Sources:
    """Index des dossiers sources : {paquet minuscule: [(entrée, {dst: source})]} dans l'ordre de priorité."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.plugin = bool(cfg.get("plugin"))
        self.par_paquet = {}
        self.par_entree = []
        for e in cfg.get("_cuits_repris") or []:
            bases = [e["racine"] + "/" + x for x in e["inclure"]] if e["inclure"] else [e["racine"]]
            groupes = {}                                  # chemin dans le pack sans extension -> {dst: source}
            for b in bases:
                for r, _, fs in os.walk(b):
                    for f in fs:
                        if not f.endswith(EXT_CUIT):
                            continue
                        p = norm(os.path.join(r, f))
                        dst = e["prefixe"] + "/" + norm(os.path.relpath(p, e["racine"]))
                        groupes.setdefault(dst.rsplit(".", 1)[0], {})[dst] = p
            n_paquets = 0
            for base, fichiers in groupes.items():
                pq = next((paquet_de(d, self.plugin) for d in fichiers if paquet_de(d, self.plugin)), None)
                if pq:
                    n_paquets += 1
                    self.par_paquet.setdefault(pq.lower(), []).append((e, pq, fichiers))
            self.par_entree.append({"dossier": e["dossier"], "montage": e["montage"], "inclure": e["inclure"], "paquets": n_paquets,
                                    "fichiers": sum(len(f) for f in groupes.values())})

    def trouver(self, paquet):
        """-> (entrée, paquet avec sa casse, {dst: source}) du premier dossier source qui a le paquet, ou None."""
        lst = self.par_paquet.get(paquet.lower())
        return lst[0] if lst else None

    def tous(self):
        return {k: v[0] for k, v in self.par_paquet.items()}


def lire_imports(chemins):
    """{chemin: {'durs','souples'}} et {chemin: erreur} pour les illisibles."""
    ok, ko = {}, {}
    for p in chemins:
        try:
            ok[p] = imports_cuits.lire(p)
        except (imports_cuits.ErreurLecture, OSError) as ex:
            ko[p] = str(ex)
    return ok, ko


def racines_cles(cfg, reference, lua_resolues=()):
    """Paquets des cuits repris désignés par une clé : référence (Assets.toml) et Lua résolu. -> {paquet: raison}"""
    plugin = bool(cfg.get("plugin"))
    mont = {m.lower() for m in montages(cfg)}
    out = {}
    for cle, (_s, _b, ch) in sorted((reference or {}).items()):
        q = toml_assets.chemin_vers_paquet(ch, plugin)
        if montage_de(q, plugin) in mont:
            out.setdefault(q, "clé %s (référence)" % cle)
    for r in lua_resolues or []:
        q = r.get("paquet", "")
        if q and montage_de(q, plugin) in mont:
            out.setdefault(q, "clé %s::%s (Lua)" % (r.get("pack"), r.get("cle")))
    return out


def fermeture(cfg, racines):
    """Fermeture des imports dans les montages repris, à partir de `racines` {paquet: raison}.
    -> dict(fichiers {dst: source}, paquets {paquet: {'source','raison'}}, manquants [{'paquet','importe_par','raison','genre'}],
            externes {paquet_importateur: set(imports hors montages repris)}, illisibles, ignores, par_entree)"""
    S = Sources(cfg)
    plugin = S.plugin
    mont = {m.lower() for m in montages(cfg)}
    R = {"fichiers": {}, "paquets": {}, "manquants": [], "externes": {}, "illisibles": [], "par_entree": S.par_entree}
    file = [(q, raison, None, "dur") for q, raison in sorted(racines.items())]
    vus = set()
    while file:
        q, raison, par, genre = file.pop(0)
        if q.lower() in vus:
            continue
        vus.add(q.lower())
        t = S.trouver(q)
        if not t:
            R["manquants"].append({"paquet": q, "importe_par": par or raison, "genre": genre, "racine": par is None,
                                   "raison": "absent de tous les dossiers des cuits repris"})
            continue
        e, pq, fichiers = t
        R["paquets"][pq] = {"source": e["dossier"], "rang": e["rang"], "raison": raison}
        R["fichiers"].update(fichiers)
        tete = next(p for d, p in fichiers.items() if d.endswith((".uasset", ".umap")))
        ok, ko = lire_imports([tete])
        if ko:
            R["illisibles"].append({"fichier": tete, "erreur": ko[tete]})
            continue
        imp = ok[tete]
        for g, ens in (("dur", imp["durs"]), ("souple", imp["souples"])):
            for x in sorted(ens):
                if x.lower() == pq.lower():
                    continue
                if montage_de(x, plugin) in mont:
                    file.append((x, "import de " + pq, pq, g))
                else:
                    R["externes"].setdefault(pq, set()).add((x, g))
    # tout : l'entrée est reprise en entier (ses paquets non atteints sont ajoutés, sans lecture de fermeture supplémentaire)
    for e in cfg.get("_cuits_repris") or []:
        if e["tout"]:
            for k, (e2, pq, fichiers) in S.tous().items():
                if e2 is e and pq not in R["paquets"]:
                    R["paquets"][pq] = {"source": e["dossier"], "rang": e["rang"], "raison": "entrée « tout »"}
                    R["fichiers"].update(fichiers)
    pris = {q.lower() for q in R["paquets"]}
    R["ignores"] = sorted(lst[0][1] for k, lst in S.par_paquet.items() if k not in pris)
    # paquets présents dans un dossier moins prioritaire et masqués par un autre : information
    R["masques"] = sorted(lst[0][1] for k, lst in S.par_paquet.items() if k in pris and len(lst) > 1)
    return R


def imports_vers_montages(cfg, chemins):
    """Paquets cuits du pack qui importent un paquet d'un montage repris. chemins : {paquet: fichier .uasset/.umap}.
    -> ({paquet_importé: paquet_importateur}, illisibles {fichier: erreur})"""
    plugin = bool(cfg.get("plugin"))
    mont = {m.lower() for m in montages(cfg)}
    if not mont:
        return {}, {}
    pat = [("/" + m + "/").encode() if plugin else ("/Game/" + m + "/").encode() for m in montages(cfg)]
    out, ko_tout = {}, {}
    cand = []
    for q, f in chemins.items():                         # tri rapide : seuls les fichiers qui contiennent le nom du montage sont lus
        with open(f, "rb") as h:
            b = h.read()
        if any(p in b or p.lower() in b.lower() for p in pat):
            cand.append((q, f))
    ok, ko = lire_imports([f for _q, f in cand])
    ko_tout.update(ko)
    for q, f in cand:
        if f in ok:
            for x in sorted(ok[f]["durs"] | ok[f]["souples"]):
                if montage_de(x, plugin) in mont:
                    out.setdefault(x, q)
    return out, ko_tout


def racines_a_cuire(cfg, mnt, dans_pack, reference, lua_resolues=()):
    """Imports (hors montages repris) de la fermeture des clés qui vivent dans un montage cuit par l'outil (dossiers du pack, plugins du
    moteur inclus) et ont une source : à cuire, sinon le pack aurait un trou. -> ({paquet: raison}, alertes)"""
    if not cfg.get("_cuits_repris"):
        return {}, []
    F = fermeture(cfg, racines_cles(cfg, reference, lua_resolues))
    inclus = {m.lower() for m in cfg.get("moteur_inclus") or []}
    rac, alertes = {}, []
    for pq, ens in sorted(F["externes"].items()):
        for x, _g in sorted(ens):
            if x.startswith(("/Script/", "/Engine/")):
                continue
            if dans_pack(x) or imports_cuits.racine(x).lower() in inclus:
                if mnt.fichier_source(x):
                    rac.setdefault(x, "cuits repris (import de %s)" % pq)
                else:
                    alertes.append("cuits repris : %s importe %s, absent du projet (ni cuit ni source)" % (pq, x))
    return rac, alertes


def controler(cfg, mnt, existe_pack, F, packs):
    """Vérifie que chaque import (hors montages repris) de la fermeture est fourni : pack assemblé, moteur, ou prérequis.
    existe_pack : {chemin dans le pack sans extension, minuscules} ; F : résultat de fermeture().
    -> dict(imports, fournis_par, manquants=[{'paquet','importe_par','raison'}], souples_manquants=[...])"""
    plugin = bool(cfg.get("plugin"))
    requis = {r.lower() for r in cfg.get("prerequis") or []}
    mont_req = {}                                         # '/game/sostylized' -> (pack, dossier du pack, plugin)
    for nom, info in (packs or {}).items():
        if nom.lower() not in requis:
            continue
        pref = "/" if info.get("plugin") else "/game/"
        for f in info.get("unreal_folders", []):
            mont_req.setdefault((pref + f).lower(), (nom, info.get("dossier", ""), bool(info.get("plugin"))))
    cuits_req = {}
    inclus = {x.lower() for x in cfg.get("moteur_inclus") or []}

    def plugin_moteur_a(parts):
        """Le paquet est-il dans le Content d'un plugin du MOTEUR (fichier présent) ?"""
        f = getattr(mnt, "montage", None)
        if not f or parts[0].lower() in ("game", "engine", "script"):
            return False
        m = f(parts[0])
        if not m or m.get("genre") != "plugin_moteur":
            return False
        return any(os.path.isfile(m["content"] + "/" + "/".join(parts[1:]) + x) for x in (".uasset", ".umap"))
    dossiers = {x.lower() for x in list(cfg.get("dossiers_pack") or []) + list(cfg.get("moteur_inclus") or []) + montages(cfg)}

    def statut(q):
        """-> (fournisseur, None) ou (None, raison)."""
        if q.startswith("/Script/"):
            return "moteur", None
        if q.startswith("/Engine/"):
            m = getattr(mnt, "moteur", "") or ""
            if not m or any(os.path.isfile(m + "/Engine/Content/" + q[len("/Engine/"):] + x) for x in (".uasset", ".umap")):
                return "moteur", None
            return None, "absent du contenu du moteur"
        parts = q.strip("/").split("/")
        if plugin:
            rel, top = parts[0] + "/Content/" + "/".join(parts[1:]), parts[0].lower()
        elif parts[0].lower() == "game" and len(parts) > 2:
            rel, top = "/".join(parts[1:]), parts[1].lower()
        else:
            rel, top = None, None
        if top and top in dossiers and rel.lower() in existe_pack:
            return "pack", None
        if plugin_moteur_a(parts):
            # même règle que le vérificateur CUE4Parse : contenu d'un plugin du moteur présent dans le moteur = fourni par le jeu
            if top in inclus:
                return "plugin du moteur %s, présent dans le moteur mais non embarqué (racine de la prochaine cuisson)" % parts[0], None
            return "plugin du moteur %s (hors pack)" % parts[0], None
        if top and top in dossiers:
            return None, "montage du pack, fichier absent du pack assemblé (non cuit)"
        k = ("/game/" + parts[1].lower()) if parts[0].lower() == "game" and len(parts) > 2 else "/" + parts[0].lower()
        if k in mont_req:
            nom, dossier, plug = mont_req[k]
            if dossier not in cuits_req:
                cuits_req[dossier] = bool(dossier) and _a_des_paquets(dossier)
            if not cuits_req[dossier]:
                return "prérequis %s (dossier monté ; fichier non vérifiable : pack sans fichiers cuits ici)" % nom, None
            r2 = ("%s/Content/%s" % (parts[0], "/".join(parts[1:]))) if plug else "/".join(parts[1:])
            if any(os.path.isfile("%s/%s%s" % (dossier, r2, x)) for x in (".uasset", ".umap")):
                return "prérequis %s" % nom, None
            return None, "montage du prérequis %s, fichier absent de ce prérequis" % nom
        return None, "montage fourni ni par le pack, ni par le moteur, ni par un prérequis"

    R = {"imports": 0, "fournis_par": {}, "manquants": [], "souples_manquants": []}
    memo = {}
    for pq, ens in sorted(F["externes"].items()):
        for x, g in sorted(ens):
            if x not in memo:
                memo[x] = statut(x)
            four, raison = memo[x]
            R["imports"] += 1
            if four:
                R["fournis_par"][four] = R["fournis_par"].get(four, 0) + 1
            else:
                (R["manquants"] if g == "dur" else R["souples_manquants"]).append({"paquet": x, "importe_par": pq, "raison": raison})
    return R


def _a_des_paquets(dossier):
    for _r, _d, fs in os.walk(dossier):
        if any(f.endswith((".uasset", ".umap")) for f in fs):
            return True
    return False
