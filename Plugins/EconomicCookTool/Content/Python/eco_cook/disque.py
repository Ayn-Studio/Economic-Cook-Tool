"""Type du disque (SSD / disque rotatif) d'un dossier : avertissement seulement, jamais bloquant ; repli silencieux."""
import os
import subprocess

_CACHE = {}


def lettre(chemin):
    d = os.path.splitdrive(os.path.abspath(chemin))[0]
    return d[:1].upper() if len(d) >= 2 and d[1] == ":" else ""


def type_media(chemin, delai=25):
    """'SSD', 'HDD' ou '' (inconnu : PowerShell indisponible, réseau, disque virtuel...)."""
    if os.name != "nt":
        return ""
    l = lettre(chemin)
    if not l:
        return ""
    if l in _CACHE:
        return _CACHE[l]
    res = ""
    try:
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
               "(Get-Partition -DriveLetter %s | Get-Disk | Get-PhysicalDisk | Select-Object -First 1).MediaType" % l]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=delai, errors="replace")
        if r.returncode == 0:
            res = {"hdd": "HDD", "ssd": "SSD", "scm": "SSD"}.get(r.stdout.strip().lower(), "")
    except Exception:
        res = ""
    _CACHE[l] = res
    return res


def avertissements(dossiers):
    """dossiers : {libellé: chemin}. -> [texte] pour chaque dossier sur un disque rotatif."""
    out = []
    for lib, p in dossiers.items():
        if p and type_media(p) == "HDD":
            out.append("le dossier « %s » (%s) est sur un disque rotatif (%s:) : la cuisson et l'assemblage y seront nettement plus lents ; "
                       "choisir un SSD (NVMe de préférence) pour le travail et la sortie" % (lib, p, lettre(p)))
    return out
