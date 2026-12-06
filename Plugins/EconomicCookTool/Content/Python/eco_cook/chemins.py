"""Montages Unreal (/Game, plugins du projet, plugins du moteur) : nom de paquet <-> fichier disque <-> chemin cuit.

Python standard seulement (sert hors éditeur comme dans l'éditeur).
"""
import json
import os
import re

EXT_SOURCE = (".uasset", ".umap")
EXT_CUIT = (".uasset", ".umap", ".uexp", ".ubulk", ".uptnl", ".upayload")


def norm(p):
    return p.replace("\\", "/")


def lire_uproject(uproject):
    with open(uproject, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def _moteurs_du_launcher(assoc):
    """Dossiers d'installation de UE_<assoc> déclarés par l'Epic Games Launcher (LauncherInstalled.dat)."""
    dat = "C:/ProgramData/Epic/UnrealEngineLauncher/LauncherInstalled.dat"
    try:
        with open(dat, "r", encoding="utf-8") as f:
            liste = json.load(f).get("InstallationList", [])
    except (OSError, ValueError):
        return []
    return [norm(e["InstallLocation"]) for e in liste
            if e.get("AppName") == "UE_%s" % assoc and e.get("InstallLocation")]


def dossier_moteur(uproject, moteur=None):
    """Racine du moteur (dossier qui contient Engine/). `moteur` explicite sinon d'après EngineAssociation."""
    if moteur:
        return norm(moteur)
    assoc = lire_uproject(uproject).get("EngineAssociation", "5.7")
    cand = []
    if os.environ.get("UE_ROOT"):
        cand.append(norm(os.environ["UE_ROOT"]))
    cand += _moteurs_du_launcher(assoc)
    cand += ["C:/Program Files/Epic Games/UE_%s" % assoc] + ["%s:/UE_%s" % (l, assoc) for l in "DEF"]
    for c in cand:
        if os.path.isdir(c + "/Engine"):
            return c
    raise SystemExit("moteur introuvable pour EngineAssociation=%s (essayé %s) : passer --moteur" % (assoc, cand))


def _trouver_plugins(racine):
    """{nom_plugin_minuscule: (nom, dossier_plugin)} pour tous les .uplugin sous `racine`."""
    out = {}
    if not os.path.isdir(racine):
        return out
    for d, sous, fs in os.walk(racine):
        # un dossier de plugin ne contient pas d'autre plugin au-dessus de Content : on ne descend pas dans Content/Source/Binaries
        sous[:] = [s for s in sous if s not in ("Content", "Source", "Binaries", "Intermediate", "Resources", "Config", "Shaders")]
        for f in fs:
            if f.endswith(".uplugin"):
                nom = f[:-8]
                out[nom.lower()] = (nom, norm(d))
    return out


class Montages:
    """Résout les montages d'un projet. Les plugins du moteur ne sont scannés qu'à la demande."""

    def __init__(self, uproject, moteur=None, dossiers_plugins_en_plus=()):
        self.uproject = norm(os.path.abspath(uproject))
        self.racine = os.path.dirname(self.uproject)
        self.nom_projet = os.path.splitext(os.path.basename(self.uproject))[0]
        self.moteur = dossier_moteur(self.uproject, moteur)
        self.version = lire_uproject(self.uproject).get("EngineAssociation", "")
        self._plug_projet = None
        self._plug_moteur = None
        self._extra = list(dossiers_plugins_en_plus)

    # ---- plugins
    def plugins_projet(self):
        if self._plug_projet is None:
            self._plug_projet = _trouver_plugins(self.racine + "/Plugins")
            for e in self._extra:
                self._plug_projet.update(_trouver_plugins(e))
        return self._plug_projet

    def plugins_moteur(self):
        if self._plug_moteur is None:
            self._plug_moteur = _trouver_plugins(self.moteur + "/Engine/Plugins")
        return self._plug_moteur

    def montage(self, nom):
        """-> dict(nom, content, genre) ou None. genre : game | engine | plugin_projet | plugin_moteur"""
        n = nom.strip("/").lower()
        if n == "game":
            return {"nom": "Game", "content": self.racine + "/Content", "genre": "game",
                    "cuit": "Content"}
        if n == "engine":
            return {"nom": "Engine", "content": self.moteur + "/Engine/Content", "genre": "engine", "cuit": None}
        p = self.plugins_projet().get(n)
        if p:
            rel = os.path.relpath(p[1], self.racine).replace("\\", "/")
            return {"nom": p[0], "content": p[1] + "/Content", "genre": "plugin_projet", "cuit": rel + "/Content"}
        p = self.plugins_moteur().get(n)
        if p:
            rel = os.path.relpath(p[1], self.moteur).replace("\\", "/")
            return {"nom": p[0], "content": p[1] + "/Content", "genre": "plugin_moteur", "cuit": "@moteur/" + rel + "/Content"}
        return None

    # ---- paquet <-> fichier
    def fichier_source(self, paquet):
        """/Mount/a/b -> chemin du .uasset/.umap source, ou None."""
        parts = paquet.strip("/").split("/", 1)
        m = self.montage(parts[0])
        if not m or len(parts) < 2:
            return None
        base = m["content"] + "/" + parts[1]
        for e in EXT_SOURCE:
            if os.path.exists(base + e):
                return base + e
        return None

    def taille_source(self, paquet):
        f = self.fichier_source(paquet)
        if not f:
            return 0
        b = f[: f.rfind(".")]
        t = 0
        for e in (".uasset", ".umap", ".uexp", ".ubulk", ".uptnl"):
            if os.path.exists(b + e):
                t += os.path.getsize(b + e)
        return t

    def paquets_du_dossier(self, dossier):
        """/Mount/sous/dossier -> tous les noms de paquets (.uasset/.umap) en dessous (disque)."""
        parts = dossier.strip("/").split("/", 1)
        m = self.montage(parts[0])
        if not m:
            return []
        base = m["content"] + ("/" + parts[1] if len(parts) > 1 else "")
        out = []
        for d, _, fs in os.walk(base):
            for f in fs:
                if f.endswith(EXT_SOURCE):
                    rel = os.path.relpath(os.path.join(d, f), m["content"]).replace("\\", "/")
                    out.append("/" + m["nom"] + "/" + rel.rsplit(".", 1)[0])
        return out

    def acteurs_externes(self, paquet_carte):
        """Paquets __ExternalActors__ / __ExternalObjects__ d'une carte World Partition (disque)."""
        parts = paquet_carte.strip("/").split("/", 1)
        m = self.montage(parts[0])
        if not m or len(parts) < 2:
            return []
        out = []
        for racine in ("__ExternalActors__", "__ExternalObjects__"):
            base = m["content"] + "/" + racine + "/" + parts[1]
            if not os.path.isdir(base):
                continue
            for d, _, fs in os.walk(base):
                for f in fs:
                    if f.endswith(".uasset"):
                        rel = os.path.relpath(os.path.join(d, f), m["content"]).replace("\\", "/")
                        out.append("/" + m["nom"] + "/" + rel[:-7])
        return out

    # ---- cuit
    def dossier_cuit(self, sortie_cuisson, paquet_ou_mount):
        """Racine cuite (…/Content) d'un montage dans un dossier de sortie du cooker."""
        parts = paquet_ou_mount.strip("/").split("/", 1)
        m = self.montage(parts[0])
        if not m or not m["cuit"]:
            return None
        if m["cuit"].startswith("@moteur/"):
            return sortie_cuisson + "/" + m["cuit"][len("@moteur/"):]
        return sortie_cuisson + "/" + self.nom_projet + "/" + m["cuit"]


def paquet_de_fichier_cuit(rel):
    """Retire l'extension : Content/Foo/Bar.uasset -> Content/Foo/Bar"""
    return rel.rsplit(".", 1)[0]


def lire_taille_cuite(dossier):
    """{chemin relatif sans extension: octets} pour tous les fichiers cuits d'un dossier."""
    out = {}
    for d, _, fs in os.walk(dossier):
        for f in fs:
            if f.endswith(EXT_CUIT):
                p = os.path.join(d, f)
                rel = norm(os.path.relpath(p, dossier))
                k = rel.rsplit(".", 1)[0]
                out[k] = out.get(k, 0) + os.path.getsize(p)
    return out


def octets_lisibles(n):
    for u in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or u == "Go":
            return ("%d %s" % (n, u)) if u == "o" else ("%.2f %s" % (n, u))
        n /= 1024.0
