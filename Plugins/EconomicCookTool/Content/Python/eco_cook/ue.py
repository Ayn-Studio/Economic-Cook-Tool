"""Lancement d'UnrealEditor-Cmd et copie légère d'un projet (jonctions, dépôt jamais modifié)."""
import json
import os
import shutil
import subprocess
import sys
import time

from .chemins import norm


def exe_cmd(mnt):
    p = mnt.moteur + "/Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
    if not os.path.isfile(p):
        raise SystemExit("UnrealEditor-Cmd introuvable : " + p)
    return p


def version_moteur(mnt):
    try:
        v = json.load(open(mnt.moteur + "/Engine/Build/Build.version", encoding="utf-8"))
        return "%d.%d.%d" % (v["MajorVersion"], v["MinorVersion"], v["PatchVersion"])
    except Exception:
        return mnt.version


def lancer(commande, journal, env=None, echo=True):
    """Lance une commande, sortie dans `journal`. Renvoie le code de sortie. Tue le processus sur Ctrl+C."""
    os.makedirs(os.path.dirname(journal), exist_ok=True)
    e = dict(os.environ)
    e.update(env or {})
    t0 = time.time()
    with open(journal, "wb") as f:
        p = subprocess.Popen(commande, stdout=f, stderr=subprocess.STDOUT, env=e)
        try:
            code = p.wait()
        except KeyboardInterrupt:
            p.kill()
            raise
    if echo:
        print("  -> code %d en %.0f s (journal %s)" % (code, time.time() - t0, journal), flush=True)
    return code


def _junction(lien, cible):
    r = subprocess.run(["cmd", "/c", "mklink", "/J", lien.replace("/", "\\"), cible.replace("/", "\\")], capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise SystemExit("jonction impossible %s -> %s : %s" % (lien, cible, r.stdout + r.stderr))


def creer_copie_legere(uproject, dest, plugin_python=True, plugins_en_plus=()):
    """Copie légère : uproject (éditée) + Config copiés ; Content, Plugins, DerivedDataCache, Platforms, Shaders en jonction
    vers le projet d'origine ; Saved et Intermediate propres à la copie. Le projet d'origine n'est jamais écrit.
    Renvoie le chemin du .uproject de la copie."""
    src = norm(os.path.dirname(os.path.abspath(uproject)))
    dest = norm(os.path.abspath(dest))
    if os.path.exists(dest):
        raise SystemExit("la copie légère existe déjà : " + dest)
    refuser_dossier_dangereux(dest, "copie légère")
    os.makedirs(dest)
    # marqueur en premier : `nettoyer` ne supprime que ce que l'outil a créé
    with open(dest + "/" + MARQUEUR_COPIE, "w", encoding="utf-8") as f:
        f.write("copie légère écrite par economic-cook-tool ; peut être supprimée avec « nettoyer --copie-legere »\n")
    u = json.load(open(uproject, encoding="utf-8-sig"))
    if plugin_python:
        if not any(p.get("Name") == "PythonScriptPlugin" for p in u.get("Plugins", [])):
            u.setdefault("Plugins", []).append({"Name": "PythonScriptPlugin", "Enabled": True})
    if plugins_en_plus:
        u["AdditionalPluginDirectories"] = list(u.get("AdditionalPluginDirectories", [])) + list(plugins_en_plus)
    nom = os.path.basename(uproject)
    shutil.copytree(src + "/Config", dest + "/Config")
    for d in ("Content", "Plugins", "DerivedDataCache", "Platforms", "Shaders", "Build"):
        if os.path.isdir(src + "/" + d):
            _junction(dest + "/" + d, src + "/" + d)
    # le .uproject est écrit EN DERNIER : sa présence prouve que la copie est complète (une copie interrompue est refaite)
    with open(dest + "/" + nom, "w", encoding="utf-8") as f:
        json.dump(u, f, indent=1)
    return dest + "/" + nom


def _est_lien(p):
    """Jonction, lien symbolique ou tout point de réanalyse Windows (sans suivre la cible)."""
    try:
        st = os.lstat(p)
    except OSError:
        return False
    import stat
    return bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)) or stat.S_ISLNK(st.st_mode)


def _retirer_liens(dossier):
    """Retire chaque lien trouvé (os.rmdir/os.unlink sur le lien lui-même, jamais à travers). Renvoie le nombre retiré."""
    n = 0
    for racine, dossiers, fichiers in os.walk(dossier, followlinks=False):
        for nom in list(dossiers) + list(fichiers):
            p = os.path.join(racine, nom)
            if _est_lien(p):
                if os.path.isdir(p) and not os.path.islink(p):
                    os.rmdir(p)          # jonction : supprime le lien seulement
                else:
                    os.unlink(p)
                n += 1
                if nom in dossiers:
                    dossiers.remove(nom)
    return n


MARQUEUR_COPIE = ".eco_cook_copie"
MARQUEUR_TRAVAIL = ".eco_cook_travail"


def _meme(a, b):
    return os.path.normcase(os.path.abspath(a)).rstrip("\\/") == os.path.normcase(os.path.abspath(b)).rstrip("\\/")


def _ancetre_ou_egal(a, b):
    """Vrai si le dossier `a` est `b` ou contient `b`."""
    a = os.path.normcase(os.path.abspath(a)).rstrip("\\/")
    b = os.path.normcase(os.path.abspath(b)).rstrip("\\/")
    return b == a or b.startswith(a + os.sep)


def refuser_dossier_dangereux(dossier, nom="dossier", protege=()):
    """Refuse (SystemExit) une racine de disque, ou un dossier qui est / contient l'un des chemins `protege`
    (dossier du projet, .uproject, sortie...). `protege` : [(libellé, chemin)]."""
    d = os.path.abspath(dossier)
    if os.path.dirname(d) == d:
        raise SystemExit("refus : %s « %s » est la racine d'un disque" % (nom, dossier))
    for lib, p in protege:
        if p and _ancetre_ou_egal(d, p):
            raise SystemExit("refus : %s « %s » est (ou contient) %s « %s »" % (nom, dossier, lib, p))


def supprimer_copie_legere(dest, marqueur=None):
    """Supprime une copie légère SANS jamais suivre une jonction : liens retirés d'abord, puis contrôle qu'il n'en reste aucun,
    puis suppression du reste (fichiers en lecture seule compris). Renvoie les octets libérés (hors cibles des liens).
    `marqueur` : nom d'un fichier qui doit exister dans `dest` (écrit à la création) ; sinon refus."""
    import stat
    dest = os.path.abspath(dest)
    if not os.path.isdir(dest):
        return 0
    refuser_dossier_dangereux(dest, "dossier à supprimer")
    if _est_lien(dest):
        raise SystemExit("refus : %s est lui-même un lien" % dest)
    if marqueur and not os.path.isfile(os.path.join(dest, marqueur)):
        raise SystemExit("refus : %s n'a pas été créé par cet outil (pas de fichier %s) ; rien n'a été supprimé" % (dest, marqueur))
    _retirer_liens(dest)
    restants = [os.path.join(r, n) for r, ds, fs in os.walk(dest, followlinks=False) for n in ds + fs if _est_lien(os.path.join(r, n))]
    if restants:
        raise SystemExit("refus de supprimer : liens restants %s" % restants[:3])
    libere = 0
    for d, _, fs in os.walk(dest, followlinks=False):
        for f in fs:
            try:
                libere += os.path.getsize(os.path.join(d, f))
            except OSError:
                pass

    def _ro(fonction, chemin, _info):
        if _est_lien(chemin):
            raise SystemExit("refus : lien rencontré pendant la suppression : " + chemin)
        os.chmod(chemin, stat.S_IWRITE)
        fonction(chemin)

    if sys.version_info >= (3, 12):
        shutil.rmtree(dest, onexc=lambda f, p, e: _ro(f, p, e))
    else:
        shutil.rmtree(dest, onerror=_ro)
    return libere
