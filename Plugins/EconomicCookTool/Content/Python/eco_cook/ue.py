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
    r = subprocess.run(["cmd", "/c", "mklink", "/J", lien.replace("/", "\\"), cible.replace("/", "\\")], capture_output=True, text=True)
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
    os.makedirs(dest)
    u = json.load(open(uproject, encoding="utf-8-sig"))
    if plugin_python:
        if not any(p.get("Name") == "PythonScriptPlugin" for p in u.get("Plugins", [])):
            u.setdefault("Plugins", []).append({"Name": "PythonScriptPlugin", "Enabled": True})
    if plugins_en_plus:
        u["AdditionalPluginDirectories"] = list(u.get("AdditionalPluginDirectories", [])) + list(plugins_en_plus)
    nom = os.path.basename(uproject)
    json.dump(u, open(dest + "/" + nom, "w", encoding="utf-8"), indent=1)
    shutil.copytree(src + "/Config", dest + "/Config")
    for d in ("Content", "Plugins", "DerivedDataCache", "Platforms", "Shaders", "Build"):
        if os.path.isdir(src + "/" + d):
            _junction(dest + "/" + d, src + "/" + d)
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


def supprimer_copie_legere(dest):
    """Supprime une copie légère SANS jamais suivre une jonction : liens retirés d'abord, puis contrôle qu'il n'en reste aucun,
    puis suppression du reste (fichiers en lecture seule compris). Renvoie les octets libérés (hors cibles des liens)."""
    import stat
    dest = os.path.abspath(dest)
    if not os.path.isdir(dest):
        return 0
    if _est_lien(dest):
        raise SystemExit("refus : %s est lui-même un lien" % dest)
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
