"""Tests de l'option `cuits_repris` (fichiers déjà cuits sans source) et du lecteur d'imports des paquets cuits (stdlib seule, sans Unreal).
Lancer : python -m unittest discover tests"""
import os
import shutil
import struct
import sys
import tempfile
import types
import unittest

ICI = os.path.dirname(os.path.abspath(__file__))
PY = os.path.normpath(os.path.join(ICI, "..", "Plugins", "EconomicCookTool", "Content", "Python"))
sys.path.insert(0, PY)
sys.path.insert(0, ICI)
from eco_cook import assemblage, config, imports_cuits, repris, toml_assets  # noqa: E402
from test_cles import Projet, ecrire  # noqa: E402


def _fstring(s):
    b = s.encode("latin-1") + b"\0"
    return struct.pack("<i", len(b)) + b


def paquet_cuit(imports, versionne=False):
    """Octets d'un .uasset cuit UE 5.7 minimal : table des noms + table des imports (un import Package racine par paquet importé)."""
    noms = ["None", "/Script/CoreUObject", "Package", "Class"] + list(imports)
    idx = {n: i for i, n in enumerate(noms)}
    entete_fixe = 4 + 4 + 4 + 4 + 4 + 4 + 20 + 4 + 4 + len(_fstring("None")) + 4 + 8 + 8 + 8 + 8 + 8
    off_noms = entete_fixe
    bloc_noms = b"".join(_fstring(n) + b"\0\0\0\0" for n in noms)
    off_imp = off_noms + len(bloc_noms)
    bloc_imp = b"".join(struct.pack("<iiiiiiiii", idx["/Script/CoreUObject"], 0, idx["Package"], 0, 0, idx[n], 0, 0, 0)[:28]
                        + struct.pack("<i", 0) for n in imports)
    h = struct.pack("<Iii", imports_cuits.TAG, -9, 864)
    h += struct.pack("<iii", 522 if versionne else 0, 1018 if versionne else 0, 0)
    h += b"\0" * 20 + struct.pack("<i", off_imp + len(bloc_imp))      # SavedHash, TotalHeaderSize
    h += struct.pack("<i", 0)                                          # versions personnalisées
    h += _fstring("None") + struct.pack("<I", imports_cuits.PKG_FILTER_EDITOR_ONLY)
    h += struct.pack("<ii", len(noms), off_noms) + struct.pack("<ii", 0, 0)       # noms, références souples
    h += struct.pack("<ii", 0, 0) + struct.pack("<ii", 0, 0)                     # textes, exports
    h += struct.pack("<ii", len(imports), off_imp)
    assert len(h) == entete_fixe, (len(h), entete_fixe)
    return h + bloc_noms + bloc_imp


class LecteurImports(unittest.TestCase):
    def test_non_versionne_et_versionne(self):
        for v in (False, True):
            r = imports_cuits.lire_octets(paquet_cuit(["/Meteo/Ocean/MI_Eau", "/Script/Engine"], versionne=v))
            self.assertEqual(r["durs"], {"/Meteo/Ocean/MI_Eau", "/Script/Engine"})

    def test_illisible_signale(self):
        with self.assertRaises(imports_cuits.ErreurLecture):
            imports_cuits.lire_octets(b"\0" * 64)
        with self.assertRaises(imports_cuits.ErreurLecture):
            imports_cuits.lire_octets(paquet_cuit(["/A/B"])[:80])


class CuitsRepris(Projet):
    """Montage `Meteo` cuit sans source : source 1 (copie en ligne) prioritaire, source 2 (source de l'équipe) en secours."""

    def setUp(self):
        super().setUp()
        with open(self.ref, "a", encoding="utf-8") as f:
            f.write('        BP_Meteo = { path = "Meteo/Ocean/BP_Meteo", origine = "x" }\n')
        self.src1 = self.d + "/enligne/Meteo"
        self.src2 = self.d + "/equipe/Meteo"
        self.cuit(self.src1, "Ocean/BP_Meteo", ["/Meteo/Ocean/MI_Eau", "/Meteo/Vagues/T_Vague", "/Dos/Props/SM_Garde", "/Script/Engine",
                                                "/Engine/EngineMaterials/DefaultDiffuse"])
        self.cuit(self.src1, "Vagues/T_Vague", [])
        self.cuit(self.src1, "Vagues/T_Inutile", [])
        self.cuit(self.src2, "Ocean/MI_Eau", ["/Meteo/Vagues/T_Vague"])          # absent de la source 1 : pris dans la source 2
        self.cuit(self.src2, "Vagues/T_Vague", [], taille=99)                     # masqué par la source 1
        self.cuit(self.src2, "Divers/T_Oublie", [])

    def cuit(self, racine, rel, imports, taille=8):
        ecrire(racine + "/Content/" + rel + ".uasset", paquet_cuit(imports))
        ecrire(racine + "/Content/" + rel + ".uexp", b"\0" * taille)

    def cfg_repris(self, **plus):
        c = self.cfg(cuits_repris=[{"dossier": self.src1, "montage": "Meteo"}, {"dossier": self.src2, "montage": "Meteo"}], **plus)
        repris.normaliser(c)
        return c

    def test_fermeture_priorite_ignores_et_cles(self):
        R, t = self.assembler(self.cfg_repris(), self.analyse())
        pack = R["pack"]
        for f in ("Meteo/Content/Ocean/BP_Meteo.uasset", "Meteo/Content/Ocean/BP_Meteo.uexp", "Meteo/Content/Ocean/MI_Eau.uasset",
                  "Meteo/Content/Vagues/T_Vague.uexp"):
            self.assertTrue(os.path.isfile(pack + "/" + f), f)
        self.assertEqual(os.path.getsize(pack + "/Meteo/Content/Vagues/T_Vague.uexp"), 8, "la source 1 l'emporte")
        self.assertFalse(os.path.exists(pack + "/Meteo/Content/Vagues/T_Inutile.uasset"), "hors fermeture : non embarqué")
        self.assertFalse(os.path.exists(pack + "/Meteo/Content/Divers/T_Oublie.uasset"))
        C = R["cuits_repris"]
        self.assertEqual(C["paquets"], 3)
        self.assertEqual(sorted(C["ignores"]), ["/Meteo/Divers/T_Oublie", "/Meteo/Vagues/T_Inutile"])
        self.assertEqual(C["paquets_detail"]["/Meteo/Ocean/MI_Eau"]["rang"], 1, "pris dans la source 2")
        self.assertEqual(C["masques"], ["/Meteo/Vagues/T_Vague"])
        self.assertIn("BP_Meteo", t["entrees"], "clé gardée depuis la référence")
        self.assertEqual(C["cles_gardees"], ["BP_Meteo"])
        self.assertIn("Meteo", t["unreal_folders"])
        self.assertEqual(C["manquants"], [])
        self.assertEqual(C["imports"]["fournis_par"].get("pack"), 1, "SM_Garde fourni par le pack cuit")

    def test_import_manquant_echec_explicite_ancien_pack_intact(self):
        self.cuit(self.src1, "Ocean/BP_Meteo", ["/Meteo/Ocean/Absent", "/Dos/Props/SM_PasCuit"])
        with self.assertRaises(SystemExit) as e:
            self.assembler(self.cfg_repris(), self.analyse())
        self.assertIn("/Meteo/Ocean/Absent", str(e.exception))
        self.assertIn("/Dos/Props/SM_PasCuit", str(e.exception))
        self.assertFalse(os.path.exists(self.d + "/sortie/pack-map"), "rien n'est posé")
        self.assertFalse(os.path.exists(self.d + "/sortie/pack-map" + assemblage.SUFFIXE_TMP))
        self.assertTrue(os.path.isfile(self.d + "/travail/cuits_repris.json"), "détail écrit avant l'arrêt")

    def test_paquet_cuit_du_pack_qui_importe_le_montage(self):
        self.cuit(self.src2, "Carte/T_ParLaCarte", [])
        ecrire(self.lot + "/Proj/Plugins/Dos/Content/Props/SM_Garde.uasset", paquet_cuit(["/Meteo/Carte/T_ParLaCarte"]))
        R, _t = self.assembler(self.cfg_repris(), self.analyse())
        self.assertIn("/Meteo/Carte/T_ParLaCarte", R["cuits_repris"]["paquets_detail"])
        self.assertEqual(R["cuits_repris"]["racines"]["importes_par_le_pack"], 1)

    def test_cle_absente_de_la_reference_signalee(self):
        an = self.analyse()
        an["lua"]["inconnues_detail"] = [{"pack": "pack-map", "cle": "T_Inutile", "sources": ["a.lua:3"]}]
        R, t = self.assembler(self.cfg_repris(), an)
        self.assertNotIn("T_Inutile", t["entrees"], "pas de clé inventée")
        self.assertEqual([x["cle"] for x in R["cuits_repris"]["lua_sans_cle"]], ["T_Inutile"])
        self.assertTrue(any("T_Inutile" in a and "SANS clé" not in a and "PAS de clé" in a for a in R["alertes"]))

    def test_cle_de_reference_sans_fichier_retiree_avec_raison(self):
        with open(self.ref, "a", encoding="utf-8") as f:
            f.write('        BP_Fantome = "Meteo/Ocean/BP_Fantome"\n')
        R, t = self.assembler(self.cfg_repris(), self.analyse())
        self.assertNotIn("BP_Fantome", t["entrees"])
        raisons = {r["cle"]: r["raison"] for r in R["cles"]["retirees_detail"]}
        self.assertIn("cuits repris", raisons["BP_Fantome"])

    def test_tout(self):
        c = self.cfg(cuits_repris=[{"dossier": self.src1, "montage": "Meteo", "tout": True}, {"dossier": self.src2, "montage": "Meteo"}])
        repris.normaliser(c)
        R, _t = self.assembler(c, self.analyse())
        self.assertTrue(os.path.isfile(R["pack"] + "/Meteo/Content/Vagues/T_Inutile.uasset"))
        self.assertFalse(os.path.exists(R["pack"] + "/Meteo/Content/Divers/T_Oublie.uasset"))

    def test_superposition_avec_cuits_repris(self):
        enl = self.d + "/enligne_dossier/pack-map"
        R0, _t = self.assembler(self.cfg_repris(), self.analyse())
        shutil.copytree(R0["pack"], enl)
        R, _t = self.assembler(self.cfg_repris(superposer=True, en_ligne=enl), self.analyse())
        envoyes = [x[2] for x in R["superposition"]["a_envoyer"]]
        self.assertFalse(any(x.startswith("Meteo/") for x in envoyes), "fichiers repris identiques à l'en ligne : rien à envoyer")

    def test_racines_a_cuire(self):
        c = self.cfg_repris()
        self.cuit(self.src1, "Ocean/BP_Meteo", ["/Dos/Neuf/BP_Neuf", "/Dos/Neuf/SansSource"])
        ref = toml_assets.lire(self.ref)["entrees"]
        rac, al = repris.racines_a_cuire(c, self.mnt, lambda q: config.dans_pack(c, q), ref)
        self.assertEqual(list(rac), ["/Dos/Neuf/BP_Neuf"])
        self.assertTrue(any("SansSource" in a for a in al))


class Normalisation(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mc2_")
        self.addCleanup(shutil.rmtree, self.d, True)
        ecrire(self.d + "/MonMontage/Content/Ocean/X.uasset", b"x")

    def test_formes_du_dossier(self):
        for dossier, sous in ((self.d + "/MonMontage", []), (self.d + "/MonMontage/Content", []), (self.d + "/MonMontage/Content/Ocean", ["Ocean"])):
            c = {"plugin": True, "dossiers_pack": ["Dos"], "cuits_repris": [{"dossier": dossier, "montage": "MonMontage"}]}
            e = repris.normaliser(c)[0]
            self.assertEqual((e["racine"], e["inclure"], e["prefixe"]), (self.d.replace("\\", "/") + "/MonMontage/Content", sous, "MonMontage/Content"))
        c = {"plugin": True, "dossiers_pack": [], "cuits_repris": [self.d + "/MonMontage=MonMontage"]}
        self.assertEqual(repris.normaliser(c)[0]["montage"], "MonMontage", "forme courte DOSSIER=MONTAGE")

    def test_refus(self):
        for e in ({"dossier": self.d + "/absent", "montage": "MonMontage"}, {"dossier": self.d + "/MonMontage", "montage": ""},
                  {"dossier": self.d + "/MonMontage", "montage": "Dos"}, {"dossier": self.d + "/MonMontage", "montage": "MonMontage", "inclure": ["Rien"]}):
            with self.assertRaises(SystemExit):
                repris.normaliser({"plugin": True, "dossiers_pack": ["Dos"], "cuits_repris": [e]})

    def test_option_cli_et_defaut(self):
        import importlib
        cm = importlib.import_module("cuisson_map")
        cfg = cm.fusion(cm.parser().parse_args(["lua", "--cuits-repris", "A=MonMontage", "--cuits-repris", "B=MonMontage"]))
        self.assertEqual(cfg["cuits_repris"], ["A=MonMontage", "B=MonMontage"])
        self.assertEqual(config.charger(None, {})["cuits_repris"], [])

    def test_empreinte_inchangee_sans_l_option(self):
        from eco_cook import analyse
        mnt = types.SimpleNamespace(fichier_source=lambda q: None)
        a = analyse.empreinte(config.charger(None, {}), mnt, [])
        b = analyse.empreinte(dict(config.charger(None, {}), cuits_repris=[]), mnt, [])
        c = analyse.empreinte(dict(config.charger(None, {}), cuits_repris=["x=Y"]), mnt, [])
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)


if __name__ == "__main__":
    unittest.main()
