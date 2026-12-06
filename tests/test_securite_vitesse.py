"""Tests courts (stdlib seule, sans Unreal, < 10 s) : sécurité (assemblage atomique, nettoyage sûr, copie légère, alerte plugin moteur)
et vitesse (liens durs, contrôle des shaders, analyse réutilisée, durées).  Lancer : python -m unittest discover tests"""
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

ICI = os.path.dirname(os.path.abspath(__file__))
PY = os.path.normpath(os.path.join(ICI, "..", "Plugins", "EconomicCookTool", "Content", "Python"))
sys.path.insert(0, PY)
from eco_cook import analyse, assemblage, disque, duree, ue  # noqa: E402


def ecrire(chemin, contenu=b"x"):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "wb") as f:
        f.write(contenu if isinstance(contenu, bytes) else contenu.encode())


class Temporaire(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="am1_")
        self.addCleanup(shutil.rmtree, self.d, True)


class Nettoyage(Temporaire):
    def lancer_nettoyer(self, *args):
        return subprocess.run([sys.executable, "-I", os.path.join(PY, "cuisson_map.py"), "nettoyer", *args], capture_output=True, text=True)

    def test_nettoyer_refuse_un_dossier_sans_marqueur(self):
        precieux = os.path.join(self.d, "mes_documents")
        ecrire(precieux + "/important.txt")
        r = self.lancer_nettoyer("--travail", precieux)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(os.path.exists(precieux + "/important.txt"))

    def test_nettoyer_copie_legere_sans_marqueur_refuse(self):
        precieux = os.path.join(self.d, "autre")
        ecrire(precieux + "/important.txt")
        self.lancer_nettoyer("--copie-legere", precieux)
        self.assertTrue(os.path.exists(precieux + "/important.txt"))

    def test_nettoyer_supprime_un_travail_marque(self):
        t = os.path.join(self.d, "travail")
        ecrire(t + "/" + ue.MARQUEUR_TRAVAIL)
        ecrire(t + "/cuit_lot1/a.uasset")
        r = self.lancer_nettoyer("--travail", t)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(t))

    def test_racine_de_disque_refusee(self):
        racine = os.path.abspath(os.sep)
        with self.assertRaises(SystemExit):
            ue.refuser_dossier_dangereux(racine, "travail")
        with self.assertRaises(SystemExit):
            ue.supprimer_copie_legere(racine, ue.MARQUEUR_TRAVAIL)

    def test_travail_parent_du_projet_ou_de_la_sortie_refuse(self):
        proj = os.path.join(self.d, "Jeux", "Projet")
        with self.assertRaises(SystemExit):
            ue.refuser_dossier_dangereux(os.path.join(self.d, "Jeux"), "travail", [("le dossier du projet", proj)])
        with self.assertRaises(SystemExit):
            ue.refuser_dossier_dangereux(proj, "travail", [("le dossier du projet", proj)])
        # un dossier frère ou enfant du projet reste permis (défaut de la fenêtre : Saved/EconomicCook)
        ue.refuser_dossier_dangereux(os.path.join(proj, "Saved", "EconomicCook"), "travail", [("le dossier du projet", proj)])
        ue.refuser_dossier_dangereux(os.path.join(self.d, "travail"), "travail", [("le dossier du projet", proj)])

    @unittest.skipUnless(os.name == "nt", "jonctions Windows")
    def test_jonctions_jamais_suivies(self):
        cible = self.d + "/cible"
        ecrire(cible + "/f.txt")
        copie = self.d + "/copie"
        ecrire(copie + "/" + ue.MARQUEUR_COPIE)
        ue._junction(copie + "/Content", cible)
        ue.supprimer_copie_legere(copie, ue.MARQUEUR_COPIE)
        self.assertTrue(os.path.exists(cible + "/f.txt"))
        self.assertFalse(os.path.exists(copie))


class CopieLegere(Temporaire):
    def test_copie_interrompue_marquee_et_sans_uproject(self):
        src = self.d + "/src"
        os.makedirs(src + "/Config")
        os.makedirs(src + "/Content")
        ecrire(src + "/P.uproject", '{"EngineAssociation":"5.7"}')
        dest = self.d + "/copie"
        orig = ue._junction
        ue._junction = lambda *a: (_ for _ in ()).throw(SystemExit("mklink KO"))
        try:
            with self.assertRaises(SystemExit):
                ue.creer_copie_legere(src + "/P.uproject", dest)
        finally:
            ue._junction = orig
        self.assertTrue(os.path.exists(dest + "/" + ue.MARQUEUR_COPIE), "marqueur écrit en premier")
        self.assertFalse(os.path.exists(dest + "/P.uproject"), "le .uproject est écrit en dernier : pas de copie qui semble valide")


def cfg_pack(sortie, **plus):
    c = {"sortie": sortie, "nom_pack": "mon-pack", "ancien_pack": "", "plugin": False, "dossiers_pack": ["Dos"],
         "moteur_inclus": [], "maps": [], "prerequis": [], "packs_assets": [], "version_pack": "", "titre_pack": "", "auteur_pack": ""}
    c.update(plus)
    return c


def lot_cuit(d, contenu_uexp, nom="cuit_lot1"):
    lot = d + "/" + nom
    for e, c in ((".uasset", b"\0" * 64), (".uexp", contenu_uexp)):
        ecrire(lot + "/Proj/Content/Dos/A" + e, c)
    return {"lots": [{"lot": 1, "sortie": lot, "dossier_projet": lot + "/Proj"}]}


MNT = types.SimpleNamespace(nom_projet="Proj", moteur="", version="5.7")


class Assemblage(Temporaire):
    def preparer_ancien(self):
        pack = self.d + "/sortie/mon-pack"
        ecrire(pack + "/" + assemblage.MARQUEUR)
        ecrire(pack + "/bon.txt", "ancien pack valide")
        return pack

    def test_echec_garde_fou_laisse_le_pack_precedent_intact(self):
        pack = self.preparer_ancien()
        with self.assertRaises(SystemExit):
            assemblage.assembler(cfg_pack(self.d + "/sortie"), MNT, lot_cuit(self.d, b"\0" * 64), {"lua": None}, self.d)   # aucun DXBC
        self.assertTrue(os.path.exists(pack + "/bon.txt"))
        self.assertTrue(os.path.exists(pack + "/" + assemblage.MARQUEUR))
        self.assertFalse(os.path.exists(pack + assemblage.SUFFIXE_TMP), "le dossier temporaire doit être nettoyé")
        self.assertFalse(os.path.exists(pack + assemblage.SUFFIXE_PRECEDENT))

    def test_interruption_laisse_le_pack_precedent_intact(self):
        pack = self.preparer_ancien()
        orig = assemblage.a_dx_liste
        assemblage.a_dx_liste = lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())
        try:
            with self.assertRaises(KeyboardInterrupt):
                assemblage.assembler(cfg_pack(self.d + "/sortie"), MNT, lot_cuit(self.d, b"DXBC"), {"lua": None}, self.d)
        finally:
            assemblage.a_dx_liste = orig
        self.assertTrue(os.path.exists(pack + "/bon.txt"))
        self.assertFalse(os.path.exists(pack + assemblage.SUFFIXE_TMP))

    def test_succes_bascule_et_garde_un_seul_precedent(self):
        pack = self.preparer_ancien()
        cu = lot_cuit(self.d, b"abc DXBC def")
        R = assemblage.assembler(cfg_pack(self.d + "/sortie"), MNT, cu, {"lua": None}, self.d)
        self.assertTrue(os.path.exists(pack + "/Dos/A.uexp"))
        self.assertFalse(os.path.exists(pack + "/bon.txt"))
        self.assertTrue(os.path.exists(pack + assemblage.SUFFIXE_PRECEDENT + "/bon.txt"))
        self.assertFalse(os.path.exists(pack + assemblage.SUFFIXE_TMP))
        self.assertEqual(R["pack_precedent"].replace("\\", "/"), pack.replace("\\", "/") + assemblage.SUFFIXE_PRECEDENT)
        # deuxième passage : le précédent devient le pack de la première passe, pas d'empilement
        assemblage.assembler(cfg_pack(self.d + "/sortie"), MNT, cu, {"lua": None}, self.d)
        prec = pack + assemblage.SUFFIXE_PRECEDENT
        self.assertFalse(os.path.exists(prec + "/bon.txt"))
        self.assertTrue(os.path.exists(prec + "/Dos/A.uexp"))

    def test_pack_sans_marqueur_refuse(self):
        pack = self.d + "/sortie/mon-pack"
        ecrire(pack + "/important.txt")
        with self.assertRaises(SystemExit):
            assemblage.assembler(cfg_pack(self.d + "/sortie"), MNT, lot_cuit(self.d, b"DXBC"), {"lua": None}, self.d)
        self.assertTrue(os.path.exists(pack + "/important.txt"))

    def test_liens_durs_independants_du_travail(self):
        cu = lot_cuit(self.d, b"DXBC")
        R = assemblage.assembler(cfg_pack(self.d + "/sortie"), MNT, cu, {"lua": None}, self.d)
        self.assertEqual(R["liens_durs"] + R["copies"], R["fichiers"])
        shutil.rmtree(self.d + "/cuit_lot1")     # supprimer le travail ne doit rien enlever au pack
        self.assertEqual(open(self.d + "/sortie/mon-pack/Dos/A.uexp", "rb").read(), b"DXBC")

    def test_repli_copie_si_lien_impossible(self):
        ecrire(self.d + "/s.bin", "abc")
        stats = {"liens": 0, "copies": 0}
        orig = os.link
        os.link = lambda *a: (_ for _ in ()).throw(OSError("autre volume"))
        try:
            assemblage._lier_ou_copier(self.d + "/s.bin", self.d + "/d.bin", stats)
        finally:
            os.link = orig
        self.assertEqual(stats, {"liens": 0, "copies": 1})
        self.assertEqual(open(self.d + "/d.bin").read(), "abc")


class ControleShaders(Temporaire):
    def test_dx_arret_et_recouvrement_entre_blocs(self):
        bloc = assemblage._BLOC
        ecrire(self.d + "/coupe.uexp", b"\0" * (bloc - 2) + b"DXIL" + b"\0" * 10)      # motif à cheval sur deux blocs
        ecrire(self.d + "/sans.uexp", b"\0" * (bloc + 100))
        ecrire(self.d + "/debut.uexp", b"DXBC" + b"\0" * (bloc * 2))
        self.assertTrue(assemblage.a_dx(self.d + "/coupe.uexp"))
        self.assertFalse(assemblage.a_dx(self.d + "/sans.uexp"))
        self.assertTrue(assemblage.a_dx(self.d + "/debut.uexp"))

    def test_parallele_identique_au_sequentiel(self):
        ch = []
        for i in range(40):
            p = "%s/f%d.uexp" % (self.d, i)
            ecrire(p, b"DXBC" if i % 3 == 0 else b"rien")
            ch.append(p)
        res = assemblage.a_dx_liste(ch, taches=8)
        self.assertEqual(res, {p: (assemblage.dx(p) > 0) for p in ch})


class PluginMoteur(unittest.TestCase):
    FERMETURE = {"paquets": {
        "/Game/Dos/A": {"dur": True}, "/Water/X": {"dur": True}, "/Water/Y": {"dur": True}, "/Landmass/L": {"dur": False},
        "/Engine/Z": {"dur": True}, "/Script/Engine": {"dur": True}, "/Niagara/N": {"dur": True}}}

    def cfg(self, **plus):
        c = {"plugin": False, "dossiers_pack": ["Dos"], "moteur_inclus": [], "prerequis": []}
        c.update(plus)
        return c

    def test_alerte_sans_moteur_inclus(self):
        al, manq = analyse.plugins_non_fournis(self.cfg(), self.FERMETURE, {})
        self.assertEqual(manq, {"/Water": 2, "/Niagara": 1})       # Landmass : souple seulement ; Engine et Script : jamais
        self.assertTrue(any("2 paquets durs de /Water" in a and "moteur_inclus" in a for a in al), al)

    def test_pas_d_alerte_si_moteur_inclus(self):
        al, manq = analyse.plugins_non_fournis(self.cfg(moteur_inclus=["Water", "niagara"]), self.FERMETURE, {})
        self.assertEqual((al, manq), ([], {}))

    def test_fourni_par_un_prerequis(self):
        packs = {"eau": {"plugin": True, "unreal_folders": ["Water"]}, "n": {"plugin": True, "unreal_folders": ["Niagara"]}}
        al, manq = analyse.plugins_non_fournis(self.cfg(prerequis=["eau", "n"]), self.FERMETURE, packs)
        self.assertEqual(manq, {})

    def test_fourni_par_un_pack_hors_prerequis_alerte_quand_meme(self):
        packs = {"eau": {"plugin": True, "unreal_folders": ["Water"]}}
        al, manq = analyse.plugins_non_fournis(self.cfg(moteur_inclus=["Niagara"]), self.FERMETURE, packs)
        self.assertEqual(manq, {"/Water": 2})
        self.assertIn("prérequis", al[0])


class PluginCuit(unittest.TestCase):
    def test_regex_plugin_cuit(self):
        for rel, nom in (("Engine/Plugins/Runtime/Water/Content/Materials", "Water"), ("Proj/Plugins/Landmass/Content", "Landmass"),
                         ("Engine/Plugins/FX/Niagara/Content", "Niagara")):
            self.assertEqual(assemblage._RE_PLUGIN_CUIT.search(rel).group(1), nom)
        self.assertIsNone(assemblage._RE_PLUGIN_CUIT.search("Engine/Content/EngineMaterials"))
        self.assertIsNone(assemblage._RE_PLUGIN_CUIT.search("Proj/Content/Dos"))

    def test_alerte_apres_cuisson_selon_moteur_inclus(self):
        cfg = {"plugin": True, "dossiers_pack": ["P"], "moteur_inclus": [], "prerequis": []}
        self.assertIn("PLUGIN MOTEUR NON FOURNI", analyse.alerte_montage(cfg, "/Water", 30, {}))
        cfg["moteur_inclus"] = ["Water"]
        self.assertIsNone(analyse.alerte_montage(cfg, "/Water", 30, {}))


class Citations(Temporaire):
    def test_fichiers_citant(self):
        ecrire(self.d + "/a.uasset", b"\x00/Water/Materials/M\x00/Game/X\x00")
        ecrire(self.d + "/b.uasset", b"/MonDossier/Assets/Truc /Landmass/L")
        r = assemblage.fichiers_citant([self.d + "/a.uasset", self.d + "/b.uasset"], ["Water", "Assets", "Landmass"])
        self.assertEqual(r, {"Water": 1, "Landmass": 1})      # « /Assets/ » dans un chemin du jeu n'est pas le montage /Assets


class AnalyseReutilisee(Temporaire):
    def faux_mnt(self, fichiers):
        return types.SimpleNamespace(fichier_source=lambda r: fichiers.get(r))

    def cfg(self):
        return {k: None for k in analyse.CLES_EMPREINTE} | {"maps": ["/Game/M"], "liste_blanche": {}, "packs_assets": [], "lua": ""}

    def test_empreinte_change_avec_la_date_d_un_fichier(self):
        f = self.d + "/M.umap"
        ecrire(f, "1")
        mnt = self.faux_mnt({"/Game/M": f})
        e1 = analyse.empreinte(self.cfg(), mnt, ["/Game/M"])
        self.assertEqual(e1, analyse.empreinte(self.cfg(), mnt, ["/Game/M"]))
        os.utime(f, ns=(1_000_000_000, 1_000_000_000))
        self.assertNotEqual(e1, analyse.empreinte(self.cfg(), mnt, ["/Game/M"]))
        c = self.cfg()
        c["moteur_inclus"] = ["Water"]
        self.assertNotEqual(analyse.empreinte(self.cfg(), mnt, ["/Game/M"]), analyse.empreinte(c, mnt, ["/Game/M"]))

    def test_analyse_fraiche_relue_seulement_si_meme_empreinte(self):
        import json
        ecrire(self.d + "/analyse.json", json.dumps({"alertes": []}))
        ecrire(self.d + "/fermeture_paquets.json", "[]")
        ecrire(self.d + "/analyse_empreinte.json", json.dumps({"empreinte": "abc", "heure": "06/12 16:00"}))
        self.assertEqual(analyse.analyse_fraiche(self.d, "abc")["_reutilisee_depuis"], "06/12 16:00")
        self.assertIsNone(analyse.analyse_fraiche(self.d, "autre"))
        os.remove(self.d + "/fermeture_paquets.json")
        self.assertIsNone(analyse.analyse_fraiche(self.d, "abc"))


class Divers(unittest.TestCase):
    def test_durees_enregistrees(self):
        duree.reinitialiser()
        with duree.etape("a", afficher=False):
            pass
        self.assertIn("a", duree.toutes())
        self.assertEqual(duree.lisible(125), "2 min 05 s")

    def test_avertissement_disque_rotatif(self):
        orig = disque.type_media
        disque.type_media = lambda p: "HDD" if p.startswith("H") else "SSD"
        try:
            self.assertEqual(len(disque.avertissements({"travail": "H:/x", "sortie": "E:/y"})), 1)
            self.assertEqual(disque.avertissements({"travail": "E:/x", "sortie": ""}), [])
        finally:
            disque.type_media = orig

    def test_defaut_threads_shaders(self):
        from eco_cook import config
        self.assertEqual(config.DEFAUT["threads_shaders_inutilises"], 3)


if __name__ == "__main__":
    unittest.main()
