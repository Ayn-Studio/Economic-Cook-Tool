"""Cuisson ciblée des maps (nanos world) : ligne de commande de EconomicCookTool. Python 3.11+ ; aucune dépendance.

  python cuisson_map.py analyser --config cfg.json
  python cuisson_map.py cuire    --config cfg.json     (analyse + cuisson + assemblage + rapport)
  python cuisson_map.py lua      --config cfg.json     (relevé des clés pack::Asset seulement, sans Unreal)
  python cuisson_map.py nettoyer --travail D:\\dossier  (supprime cuissons et copie légère d'un travail)
Tout peut aussi se donner en options (--uproject, --map, --sortie ... voir --help).
"""
import argparse
import json
import os
import shutil
import sys
import time

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)

from eco_cook import analyse, assemblage, config, cuisson, disque, duree, rapport, ue  # noqa: E402
from eco_cook.chemins import Montages, norm  # noqa: E402


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["analyser", "cuire", "lua", "nettoyer"])
    p.add_argument("--config")
    p.add_argument("--uproject")
    p.add_argument("--moteur")
    p.add_argument("--map", action="append", dest="maps", help="paquet de carte, ex. /Game/Maps/MaCarte (répétable)")
    p.add_argument("--liste-blanche", dest="lb_fichier", help="fichier texte : un paquet ou dossier par ligne")
    p.add_argument("--ajouter", action="append", dest="lb_paquets", help="paquet ou dossier à ajouter (répétable)")
    p.add_argument("--lua", help="dossier Packages/ d'un serveur nanos")
    p.add_argument("--packs-assets", action="append", dest="packs_assets", help="dossier Assets/ d'un serveur (répétable)")
    p.add_argument("--ancien-pack")
    p.add_argument("--avant-pack", action="append", dest="avant_packs", help="pack comptabilisé dans « avant » (répétable)")
    p.add_argument("--sortie")
    p.add_argument("--travail")
    p.add_argument("--nom-pack")
    p.add_argument("--dossiers", action="append", dest="dossiers_pack")
    p.add_argument("--plugin", action="store_true", default=None)
    p.add_argument("--moteur-inclus", action="append", dest="moteur_inclus")
    p.add_argument("--copie-legere", help="cuire dans une copie légère du projet (jonctions) à cet emplacement")
    p.add_argument("--sans-ddc-materiaux", action="store_true", default=None)
    p.add_argument("--verifier", help="exe du vérificateur d'imports (verifier_pack.exe) lancé sur le pack écrit")
    p.add_argument("--tolerer", help="racines tolérées par le vérificateur, séparées par des virgules (ex. /Game/ThirdPerson,/Game/Input) ; transmis à --verifier")
    p.add_argument("--reanalyser", action="store_true", help="avec « cuire » : refaire l'analyse même si une analyse fraîche existe dans le dossier de travail")
    p.add_argument("--garder", action="store_true", help="ne pas supprimer cuissons et copie légère à la fin")
    return p


def fusion(a):
    s = {"uproject": a.uproject, "moteur": a.moteur, "maps": a.maps, "lua": a.lua, "packs_assets": a.packs_assets,
         "ancien_pack": a.ancien_pack, "avant_packs": a.avant_packs, "sortie": a.sortie, "travail": a.travail, "nom_pack": a.nom_pack,
         "dossiers_pack": a.dossiers_pack, "plugin": a.plugin, "moteur_inclus": a.moteur_inclus, "copie_legere": a.copie_legere,
         "sans_ddc_materiaux": a.sans_ddc_materiaux}
    cfg = config.charger(a.config, s)
    cfg.setdefault("avant_packs", [])
    if a.lb_fichier:
        cfg["liste_blanche"]["fichier"] = a.lb_fichier
    if a.lb_paquets:
        cfg["liste_blanche"]["paquets"] = list(cfg["liste_blanche"].get("paquets", [])) + a.lb_paquets
    return cfg


def _pid_vivant(pid):
    import subprocess
    r = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True)
    return str(pid) in r.stdout


def verrouiller(travail):
    """Un seul lancement par dossier de travail (deux cuissons dans le même dossier plantent le cooker)."""
    import atexit
    f = travail + "/.verrou"
    if os.path.exists(f):
        try:
            pid = int(open(f).read().split()[0])
        except (ValueError, IndexError, OSError):
            pid = 0
        if pid and pid != os.getpid() and _pid_vivant(pid):
            raise SystemExit("refus : le dossier de travail %s est déjà utilisé par le processus %d (verrou %s)" % (travail, pid, f))
    open(f, "w").write("%d" % os.getpid())
    atexit.register(lambda: os.path.exists(f) and os.remove(f))


_SIGNES_TRAVAIL = ("analyse.json", "analyse_entree.json", "cuisson.json", "assemblage.json", ".verrou")


def _ressemble_a_un_travail(d):
    """Dossier non vide sans marqueur : créé par une version antérieure de l'outil (cuit_lotN, analyse.json...) ?"""
    return any(n.startswith("cuit_lot") or n in _SIGNES_TRAVAIL for n in os.listdir(d))


def preparer(cfg, a):
    cfg = config.completer(cfg)
    if not cfg["travail"]:
        raise SystemExit("--travail requis (dossier sur un disque avec de la place, ex. D:\\cuisson)")
    cfg["travail"] = norm(os.path.abspath(cfg["travail"]))
    protege = [("le dossier du projet", os.path.dirname(cfg["uproject"])), ("le .uproject", cfg["uproject"]),
               ("le dossier de sortie", cfg["sortie"] and os.path.abspath(cfg["sortie"])),
               ("l'ancien pack", cfg["ancien_pack"] and os.path.abspath(cfg["ancien_pack"]))]
    ue.refuser_dossier_dangereux(cfg["travail"], "dossier de travail", protege)
    if cfg["copie_legere"]:
        ue.refuser_dossier_dangereux(os.path.abspath(cfg["copie_legere"]), "copie légère", protege)
    marq = cfg["travail"] + "/" + ue.MARQUEUR_TRAVAIL
    if os.path.isdir(cfg["travail"]) and os.listdir(cfg["travail"]) and not os.path.isfile(marq) and not _ressemble_a_un_travail(cfg["travail"]):
        raise SystemExit("refus : le dossier de travail %s n'est pas vide et n'a pas été créé par cet outil (pas de %s) : donner un dossier neuf"
                         % (cfg["travail"], ue.MARQUEUR_TRAVAIL))
    os.makedirs(cfg["travail"], exist_ok=True)
    if not os.path.isfile(marq):
        with open(marq, "w", encoding="utf-8") as f:
            f.write("dossier de travail écrit par economic-cook-tool ; peut être supprimé avec « nettoyer --travail »\n")
    verrouiller(cfg["travail"])
    return cfg


def projet_de_travail(cfg):
    if cfg["copie_legere"]:
        d = norm(os.path.abspath(cfg["copie_legere"]))
        if os.path.exists(d + "/" + os.path.basename(cfg["uproject"])):     # le .uproject est écrit en dernier : copie complète
            return d + "/" + os.path.basename(cfg["uproject"])
        if os.path.isdir(d) and os.path.isfile(d + "/" + ue.MARQUEUR_COPIE):
            print("copie légère incomplète (création interrompue) : refaite", flush=True)
            ue.supprimer_copie_legere(d, ue.MARQUEUR_COPIE)
        print("copie légère :", d, flush=True)
        return ue.creer_copie_legere(cfg["uproject"], d)
    return cfg["uproject"]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    a = parser().parse_args()
    if a.action == "nettoyer":
        # jamais de rmtree à travers une jonction : ue.supprimer_copie_legere retire les liens d'abord et refuse s'il en reste
        # et seulement un dossier que l'outil a créé (marqueur écrit à la création), jamais une racine de disque
        lib = ue.supprimer_copie_legere(a.copie_legere, ue.MARQUEUR_COPIE) if a.copie_legere else 0
        n = ue.supprimer_copie_legere(a.travail, ue.MARQUEUR_TRAVAIL) if a.travail else 0
        print("supprimé : copie %d o, travail %d o" % (lib, n))
        return
    cfg = fusion(a)
    t0 = time.time()
    if a.action == "lua":
        cfg = config.completer(cfg)
        mnt = Montages(cfg["uproject"], cfg["moteur"] or None)
        from eco_cook import toml_assets
        packs = toml_assets.inventaire_packs(cfg["packs_assets"])
        r = config.racines_supplementaires(cfg, mnt, packs)
        print(json.dumps({"paquets_ajoutes": r["paquets"], "alertes": r["alertes"],
                          "lua": {k: v for k, v in (r["lua"] or {}).items() if k not in ("resolues", "concat")}}, indent=1, ensure_ascii=False))
        return
    cfg = preparer(cfg, a)
    duree.reinitialiser()
    alertes_disque = disque.avertissements({"travail": cfg["travail"], "sortie": cfg["sortie"]} if a.action == "cuire" else {"travail": cfg["travail"]})
    for t in alertes_disque:
        print("ATTENTION", t, flush=True)
    proj = projet_de_travail(cfg)
    mnt = Montages(proj, cfg["moteur"] or None, cfg["dossiers_plugins_en_plus"])
    mnt.nom_projet = os.path.splitext(os.path.basename(cfg["uproject"]))[0]
    with duree.etape("analyse"):
        R = analyse.analyser(cfg, cfg["travail"], proj, reutiliser=(a.action == "cuire" and not a.reanalyser))
    R["alertes"] = list(R.get("alertes", [])) + alertes_disque
    print(analyse.resume(R), flush=True)
    if a.action == "analyser":
        return
    if not cfg["sortie"]:
        raise SystemExit("--sortie requis pour cuire")
    cu = cuisson.cuire(cfg, mnt, proj, list(R["liste_blanche_lua"]), cfg["travail"])
    As = assemblage.assembler(cfg, mnt, cu, R, cfg["travail"])
    if a.verifier:
        import subprocess
        cmd = [a.verifier, As["pack"]] + (["--packs", cfg["packs_assets"][0]] if cfg["packs_assets"] else []) + (["--tolerer", a.tolerer] if a.tolerer else [])
        with duree.etape("vérificateur d'imports"):
            r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        As["verification_imports"] = {"code": r.returncode, "sortie": (r.stdout + r.stderr)[-1500:]}
        if r.returncode != 0:
            As["alertes"].append("vérificateur d'imports : code %d (imports manquants), voir le rapport" % r.returncode)
    t_rap = time.time()
    rap, base = rapport.ecrire(cfg, R, cu, As, time.time() - t0, cfg["sortie"])
    d_rap = time.time() - t_rap
    print("  [durée] rapport : %s" % duree.lisible(d_rap), flush=True)
    print("pack :", As["pack"], "%d fichiers, %d octets" % (As["pack_fichiers"], As["pack_octets"]))
    if As.get("pack_precedent"):
        print("pack précédent gardé :", As["pack_precedent"])
    print("rapport :", base + ".md", "| alertes :", len(rap["alertes"]))
    for al in rap["alertes"]:
        if "concaténation" not in al:
            print("ALERTE", al)
    print("durée totale : %s" % duree.lisible(time.time() - t0), flush=True)
    if not a.garder:
        print("(les cuissons intermédiaires restent dans %s ; supprimer avec : cuisson_map.py nettoyer --travail ...)" % cfg["travail"])


if __name__ == "__main__":
    main()
