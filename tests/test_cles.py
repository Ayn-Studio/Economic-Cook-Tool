"""Tests des clés de l'Assets.toml (stdlib seule, sans Unreal) : relevé Lua des concaténations, clés neuves de la liste blanche et du Lua,
union référence + Lua + liste blanche + cartes, Assets.toml de référence sans pack cuit, mode superposition.
Lancer : python -m unittest discover tests"""
import json
import os
import shutil
import sys
import tempfile
import types
import unittest

ICI = os.path.dirname(os.path.abspath(__file__))
PY = os.path.normpath(os.path.join(ICI, "..", "Plugins", "EconomicCookTool", "Content", "Python"))
sys.path.insert(0, PY)
from eco_cook import assemblage, config, lua, toml_assets  # noqa: E402

# ---- mini-arbre Lua : les trois motifs vus dans un vrai gamemode (constante de pack, fonction d enveloppe, concaténation dynamique) + pièges des commentaires
LUA_BATEAU = '''local B = {}
B.PACK = "pack-map"
B.CARTE = B.PACK .. "::Carte_Essai"
-- B.PACK .. "::BP_DansUnCommentaire" ne doit pas compter
--[[ bloc de commentaire : "pack-map::Commentee" et B.PACK .. "::BP_Bloc" ]]
B.BATEAUX = {
    merry = { bp = B.PACK .. "::BP_Bateau_Merry", nom = "Merry -- pas un commentaire" },
    sunny = { bp = B.PACK .. "::" .. "BP_Bateau_Sunny" },
}
B.HORLOGE = B.PACK .. "::BP_Horloge"   -- commentaire de fin de ligne "pack-map::FinDeLigne"
B.LITTERALE = "pack-map::SM_Litterale"
'''
LUA_GARDE_ROBE = '''local PACK = "pack-jeu"
local function K(nom) return PACK .. "::" .. nom end
local G = {}
G.CEINTURE = K("SK_Ceinture")
G.MASQUE = K("T_Masque_" .. "x")
local function Coupe(n, mesh) return { mesh = K(mesh) } end
'''
LUA_PORTER = '''local P = {}
P.PACK = "pack-jeu"
local tGeste = { asset = "A_Geste" }
local x = P.PACK .. "::" .. tGeste.asset
local PREFIXE = "a"
PREFIXE = "b"
local y = PREFIXE .. "::SM_Ambigu"
'''

TOML_REF = '''# vault configurations
[meta]
    title =                 "Pack Map"
    author =                "Moi"
    version =               "1.0.0"
[asset_pack]
    assets_requirements = [
                            "pack-jeu",
    ]
[unreal]
    unreal_folders = [
                            "Dos",
                            "Autre",
    ]
    unreal_version =        "5.7.4"
    is_plugin_content =     true
[assets]
    [assets.maps]
        Carte_Essai = "Dos/Cartes/Carte_Essai"
        Vieille_Carte = { path = "Dos/Cartes/Vieille_Carte", origine = "x" }
    [assets.static_meshes]
        SM_Litterale = "Dos/Props/SM_Litterale"
        SM_Garde = "Dos/Props/SM_Garde"
        SM_AilleursEnLigne = "Dos/Props/SM_AilleursEnLigne"
        SM_HorsPack = "Autre/SM_HorsPack"
    [assets.blueprints]
        BP_Bateau_Merry = "Dos/Bateaux/BP_Bateau_Merry"
'''


def ecrire(chemin, contenu=b"x"):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "wb") as f:
        f.write(contenu if isinstance(contenu, bytes) else contenu.encode("utf-8"))


class Temporaire(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="mc1_")
        self.addCleanup(shutil.rmtree, self.d, True)

    def arbre_lua(self):
        base = self.d + "/Packages/core"
        ecrire(base + "/Shared/bateau.lua", LUA_BATEAU)
        ecrire(base + "/Server/garde_robe.lua", LUA_GARDE_ROBE)
        ecrire(base + "/Shared/porter.lua", LUA_PORTER)
        return self.d + "/Packages"


class ReleveLua(Temporaire):
    def test_concatenations_resolues(self):
        r = lua.scanner(self.arbre_lua())
        c = r["cles_concat"]
        for cle in ("Carte_Essai", "BP_Bateau_Merry", "BP_Bateau_Sunny", "BP_Horloge"):
            self.assertIn(("pack-map", cle), c, cle)
        self.assertIn(("pack-jeu", "SK_Ceinture"), c, "appel K(\"X\") de la fonction d'enveloppe d'une ligne")
        self.assertEqual(c[("pack-map", "BP_Bateau_Merry")], ["core/Shared/bateau.lua:7"], "fichier:ligne")

    def test_commentaires_ignores(self):
        r = lua.scanner(self.arbre_lua())
        tout = set(r["cles"]) | set(r["cles_concat"])
        for cle in ("BP_DansUnCommentaire", "Commentee", "BP_Bloc", "FinDeLigne"):
            self.assertFalse(any(k[1] == cle for k in tout), cle)
        self.assertIn(("pack-map", "SM_Litterale"), r["cles"], "les littérales restent relevées")

    def test_non_resolues_signalees(self):
        r = lua.scanner(self.arbre_lua())
        non = {(f, l) for f, l, _t, _r in r["concat"]}
        self.assertIn(("core/Shared/porter.lua", 4), non, "P.PACK .. \"::\" .. tGeste.asset")
        self.assertIn(("core/Shared/porter.lua", 7), non, "préfixe affecté deux fois : non résolu")
        self.assertIn(("core/Server/garde_robe.lua", 5), non, "K(\"T_\" .. x) : morceau de clé")
        self.assertIn(("core/Server/garde_robe.lua", 6), non, "K(variable)")
        self.assertNotIn(("core/Server/garde_robe.lua", 2), non, "la définition de K n'est pas une citation")
        self.assertFalse(any(k[1] == "SM_Ambigu" for k in r["cles_concat"]))

    def test_resolution_par_les_assets_toml(self):
        packs = {"pack-map": {"plugin": True, "entrees": _entrees(TOML_REF)}}
        res = lua.resoudre(lua.scanner(self.arbre_lua()), packs)
        par = {(r["pack"], r["cle"]): r for r in res["resolues"]}
        self.assertEqual(par[("pack-map", "BP_Bateau_Merry")]["origine"], "concaténation")
        self.assertEqual(par[("pack-map", "SM_Litterale")]["origine"], "littérale")
        self.assertEqual(par[("pack-map", "BP_Bateau_Merry")]["paquet"], "/Dos/Bateaux/BP_Bateau_Merry")
        inconnues = {(d["pack"], d["cle"]) for d in res["inconnues_detail"]}
        self.assertIn(("pack-map", "BP_Horloge"), inconnues, "clé du pack inconnue de la référence : candidate à une clé neuve")


def _entrees(texte):
    d = tempfile.mkdtemp(prefix="mc1t_")
    try:
        ecrire(d + "/Assets.toml", texte)
        return toml_assets.lire(d + "/Assets.toml")["entrees"]
    finally:
        shutil.rmtree(d, True)


# ---- assemblage complet sans Unreal : projet factice, lot cuit factice
class Projet(Temporaire):
    """Projet plugin `Dos` (cuit sous Proj/Plugins/Dos/Content) ; fichiers source pour l'existence des assets."""
    CUITS = ["Cartes/Carte_Essai.umap", "Props/SM_Litterale.uasset", "Props/SM_Garde.uasset", "Bateaux/BP_Bateau_Merry.uasset",
             "Bateaux/BP_Bateau_Sunny.uasset", "Bateaux/BP_Horloge.uasset", "Neuf/BP_Neuf.uasset", "Neuf/Textures/T_Neuf.uasset",
             "Neuf/SM_Garde.uasset", "Neuf/Sons/S_Vague.uasset", "Neuf/SM_Garde_Neuf.uasset"]

    def setUp(self):
        super().setUp()
        self.lot = self.d + "/travail/cuit_lot1"
        for rel in self.CUITS:
            base = self.lot + "/Proj/Plugins/Dos/Content/" + rel.rsplit(".", 1)[0]
            ecrire(base + "." + rel.rsplit(".", 1)[1], b"\0" * 32)
            ecrire(base + ".uexp", b"DXBC" if "SM_" in rel else b"\0" * 8)
        sources = {"/Dos/" + r.rsplit(".", 1)[0] for r in self.CUITS} | {"/Dos/Cartes/Vieille_Carte", "/Dos/Props/SM_AilleursEnLigne"}
        self.mnt = types.SimpleNamespace(nom_projet="Proj", moteur="", version="5.7",
                                         fichier_source=lambda q: ("src" if q in sources else None),
                                         dossier_cuit=lambda sortie, m: sortie + "/Proj/Plugins/" + m.strip("/") + "/Content")
        self.cu = {"lots": [{"lot": 1, "sortie": self.lot, "dossier_projet": self.lot + "/Proj"}]}
        self.ref = self.d + "/ref/Assets.toml"
        ecrire(self.ref, TOML_REF)

    def cfg(self, **plus):
        c = {"sortie": self.d + "/sortie", "nom_pack": "pack-map", "ancien_pack": "", "plugin": True, "dossiers_pack": ["Dos"],
             "moteur_inclus": [], "maps": ["/Dos/Cartes/Carte_Essai"], "prerequis": ["pack-jeu"], "packs_assets": [], "version_pack": "",
             "titre_pack": "", "auteur_pack": "", "_toml_reference": self.ref, "_ancien_pack_cuit": False, "superposer": False, "en_ligne": ""}
        c.update(plus)
        return c

    def analyse(self, liste_blanche=(), classes=None, lua_neuves=(), lua_resolues=()):
        return {"lua": {"resolues": list(lua_resolues), "neuves": list(lua_neuves)}, "liste_blanche": list(liste_blanche),
                "classes": classes or {}, "liste_blanche_lua": {}}

    def assembler(self, cfg, an):
        R = assemblage.assembler(cfg, self.mnt, self.cu, an, self.d + "/travail")
        return R, toml_assets.lire(R["pack"] + "/Assets.toml")


class Union(Projet):
    def test_union_reference_lua_liste_blanche_cartes(self):
        res = lua.resoudre(lua.scanner(self.arbre_lua()), {"pack-map": {"plugin": True, "entrees": _entrees(TOML_REF)}})
        an = self.analyse(liste_blanche=["/Dos/Bateaux/BP_Bateau_Sunny", "/Dos/Neuf/BP_Neuf", "/Dos/Neuf/Textures/T_Neuf"],
                          classes={"/Dos/Bateaux/BP_Bateau_Sunny": "Blueprint", "/Dos/Neuf/BP_Neuf": "Blueprint", "/Dos/Neuf/Textures/T_Neuf": "Texture2D",
                                   "/Dos/Bateaux/BP_Horloge": "Blueprint"},
                          lua_resolues=res["resolues"], lua_neuves=[{"cle": "BP_Horloge", "paquet": "/Dos/Bateaux/BP_Horloge", "sources": ["b.lua:9"]}])
        R, t = self.assembler(self.cfg(), an)
        e = t["entrees"]
        # référence : gardées si cuites, retirées avec la raison sinon
        for k in ("Carte_Essai", "SM_Litterale", "SM_Garde", "BP_Bateau_Merry"):
            self.assertIn(k, e)
        raisons = {r["cle"]: r["raison"] for r in R["cles"]["retirees_detail"]}
        self.assertEqual(raisons["SM_HorsPack"], "hors des dossiers du pack")
        self.assertEqual(raisons["Vieille_Carte"], "fichier non cuit (hors de cette cuisson)")
        # clés neuves : liste blanche (classe -> section, valeur = chemin du paquet comme Forge) et Lua (nom cité)
        self.assertEqual(e["BP_Bateau_Sunny"][:2], ("blueprints", '"Dos/Bateaux/BP_Bateau_Sunny"'))
        self.assertEqual(e["BP_Neuf"][0], "blueprints")
        self.assertEqual(e["T_Neuf"][0], "others")
        self.assertEqual(e["BP_Horloge"][:2], ("blueprints", '"Dos/Bateaux/BP_Horloge"'))
        a = R["cles"]["ajoutees"]
        self.assertEqual([x["cle"] for x in a["liste_blanche"]], ["BP_Bateau_Sunny", "BP_Neuf", "T_Neuf"])
        self.assertEqual([x["cle"] for x in a["lua_neuves"]], ["BP_Horloge"])
        self.assertEqual(R["cles"]["gardees"], 4)
        self.assertGreaterEqual(R["cles"]["citees_lua_deja_la"], 3)   # Carte_Essai, SM_Litterale, BP_Bateau_Merry
        d = R["cles"]["diff_reference"]
        self.assertEqual(d["ajoutees"], ["BP_Bateau_Sunny", "BP_Horloge", "BP_Neuf", "T_Neuf"])
        self.assertEqual(d["retirees"], ["SM_AilleursEnLigne", "SM_HorsPack", "Vieille_Carte"])

    def test_sans_reference_le_lua_et_la_liste_blanche_suffisent(self):
        an = self.analyse(liste_blanche=["/Dos/Neuf/BP_Neuf"], classes={"/Dos/Neuf/BP_Neuf": "Blueprint"})
        R, t = self.assembler(self.cfg(_toml_reference=""), an)
        self.assertEqual(sorted(t["entrees"]), ["BP_Neuf", "Carte_Essai"])

    def test_collision_regle_deterministe(self):
        # SM_Garde existe déjà (Props) : l'asset de la liste blanche Neuf/SM_Garde reçoit SM_Garde_Neuf ; or SM_Garde_Neuf est le nom d'un
        # autre asset de la liste blanche, traité APRÈS (ordre alphabétique des chemins) -> il devient SM_Garde_Neuf_Neuf
        an = self.analyse(liste_blanche=["/Dos/Neuf/SM_Garde", "/Dos/Neuf/SM_Garde_Neuf"], classes={})
        R1, t1 = self.assembler(self.cfg(), an)
        self.assertEqual(t1["entrees"]["SM_Garde"][2], "Dos/Props/SM_Garde", "la clé existante n'est jamais déplacée")
        self.assertEqual(t1["entrees"]["SM_Garde_Neuf"][2], "Dos/Neuf/SM_Garde")
        self.assertEqual(t1["entrees"]["SM_Garde_Neuf_Neuf"][2], "Dos/Neuf/SM_Garde_Neuf")
        self.assertEqual(len(R1["cles"]["collisions"]), 2)
        self.assertTrue(any("COLLISION" in a for a in R1["alertes"]))
        self.assertTrue(any("section devinée" in a for a in R1["alertes"]), "sans classe : section devinée par le préfixe, signalée")
        R2, t2 = self.assembler(self.cfg(), an)
        self.assertEqual(t1["entrees"], t2["entrees"], "stable d'une cuisson à l'autre")

    def test_section_par_classe(self):
        an = self.analyse(liste_blanche=["/Dos/Neuf/Sons/S_Vague"], classes={"/Dos/Neuf/Sons/S_Vague": "SoundWave"})
        _R, t = self.assembler(self.cfg(), an)
        self.assertEqual(t["entrees"]["S_Vague"][0], "sounds")


class PackGame(Temporaire):
    """Pack de contenu /Game (is_plugin_content = false) : chemins `Dos/...`, fichiers cuits sous Proj/Content/Dos."""
    def test_union_et_superposition_pack_game(self):
        lot = self.d + "/travail/cuit_lot1"
        for rel in ("Props/SM_A", "Bateaux/BP_B"):
            ecrire(lot + "/Proj/Content/Dos/" + rel + ".uasset", b"\0" * 16)
            ecrire(lot + "/Proj/Content/Dos/" + rel + ".uexp", b"DXBC")
        ref = self.d + "/ref/Assets.toml"
        ecrire(ref, TOML_REF.replace("is_plugin_content =     true", "is_plugin_content =     false")
               .replace('SM_Garde = "Dos/Props/SM_Garde"', 'SM_A = "Dos/Props/SM_A"'))
        man = self.d + "/md5.txt"
        ecrire(man, "%s  ./Dos/Props/SM_AilleursEnLigne.uasset\n" % ("3" * 32))
        mnt = types.SimpleNamespace(nom_projet="Proj", moteur="", version="5.7", fichier_source=lambda q: "src")
        cfg = {"sortie": self.d + "/sortie", "nom_pack": "pack-map", "ancien_pack": "", "plugin": False, "dossiers_pack": ["Dos"],
               "moteur_inclus": [], "maps": [], "prerequis": [], "packs_assets": [], "version_pack": "", "titre_pack": "", "auteur_pack": "",
               "_toml_reference": ref, "_ancien_pack_cuit": False, "superposer": True, "en_ligne": man}
        an = {"lua": {"resolues": [], "neuves": []}, "liste_blanche": ["/Game/Dos/Bateaux/BP_B"], "classes": {"/Game/Dos/Bateaux/BP_B": "Blueprint"}}
        R = assemblage.assembler(cfg, mnt, {"lots": [{"lot": 1, "sortie": lot, "dossier_projet": lot + "/Proj"}]}, an, self.d + "/travail")
        e = toml_assets.lire(R["pack"] + "/Assets.toml")["entrees"]
        self.assertEqual(e["BP_B"][:2], ("blueprints", '"Dos/Bateaux/BP_B"'))
        self.assertIn("SM_A", e)
        self.assertIn("SM_AilleursEnLigne", e, "préfixe « ./ » du manifeste retiré, chemin /Game sans Content/")
        self.assertNotIn("SM_Litterale", e)


class Reference(Projet):
    def test_ancien_pack_reduit_a_son_assets_toml_devient_une_reference(self):
        ancien = self.d + "/enligne/pack-map"
        ecrire(ancien + "/Assets.toml", TOML_REF)
        cfg = config.charger(None, {"uproject": self.d + "/P.uproject", "ancien_pack": ancien})
        config.completer(cfg)
        self.assertFalse(cfg["_ancien_pack_cuit"])
        self.assertTrue(cfg["_toml_reference"].endswith("enligne/pack-map/Assets.toml"))
        self.assertEqual(cfg["dossiers_pack"], ["Dos", "Autre"])
        self.assertTrue(any("RÉFÉRENCE DE CLÉS" in n for n in cfg["_notes"]))

    def test_option_assets_toml_reference_fichier_ou_dossier(self):
        for r in (self.ref, os.path.dirname(self.ref)):
            cfg = config.charger(None, {"uproject": self.d + "/P.uproject", "assets_toml_reference": r, "nom_pack": "pack-map"})
            config.completer(cfg)
            self.assertEqual(os.path.normcase(cfg["_toml_reference"]), os.path.normcase(self.ref.replace("\\", "/")))
            self.assertTrue(cfg["plugin"])
            self.assertEqual(cfg["prerequis"], ["pack-jeu"])

    def test_garde_fou_shaders_en_repli_avec_note(self):
        R, _t = self.assembler(self.cfg(), self.analyse())
        self.assertIsNone(R["shaders"]["perdus"])
        self.assertIn("repli", R["shaders"]["mode"])
        self.assertTrue(any("NOTE garde-fou des shaders" in a for a in R["alertes"]))

    def test_inventaire_contient_la_reference_pour_le_pack(self):
        cfg = {"packs_assets": [], "_toml_reference": self.ref, "nom_pack": "pack-map", "plugin": True, "dossiers_pack": ["Dos"]}
        p = config.inventaire(cfg)
        self.assertIn("SM_Garde", p["pack-map"]["entrees"])


class Superposition(Projet):
    def manifeste(self, avec_ailleurs=True):
        lignes = ["%s  pack-map/Dos/Content/Props/SM_Garde.uasset" % ("0" * 32)]
        if avec_ailleurs:
            lignes.append("%s  pack-map/Dos/Content/Props/SM_AilleursEnLigne.uasset" % ("1" * 32))
            lignes.append("%s  pack-map/Dos/Content/Cartes/Vieille_Carte.umap" % ("2" * 32))
        p = self.d + "/md5_enligne.txt"
        ecrire(p, "\n".join(lignes) + "\n")
        return p

    def test_cle_gardee_si_fichier_en_ligne(self):
        R, t = self.assembler(self.cfg(superposer=True, en_ligne=self.manifeste()), self.analyse())
        self.assertIn("SM_AilleursEnLigne", t["entrees"])
        self.assertIn("Vieille_Carte", t["entrees"])
        self.assertNotIn("SM_HorsPack", t["entrees"], "ni cuit ni en ligne : retirée")
        self.assertEqual(sorted(R["cles"]["gardees_en_ligne"]), ["SM_AilleursEnLigne", "Vieille_Carte"])
        self.assertIn("Autre", t["unreal_folders"], "les dossiers montés en ligne le restent")

    def test_sans_superposition_cle_perdue(self):
        _R, t = self.assembler(self.cfg(), self.analyse())
        self.assertNotIn("SM_AilleursEnLigne", t["entrees"])

    def test_liste_minimale_et_bruit(self):
        # en ligne = un dossier : SM_Garde identique, Carte_Essai.umap différente de 3 octets (bruit), le reste nouveau
        enl = self.d + "/enligne_dossier/pack-map"
        R0, _t = self.assembler(self.cfg(), self.analyse())
        shutil.copytree(R0["pack"], enl)
        carte = enl + "/Dos/Content/Cartes/Carte_Essai.umap"
        with open(carte, "rb") as f:
            b = bytearray(f.read())
        for i in (1, 5, 9):
            b[i] = 7
        with open(carte, "wb") as f:
            f.write(bytes(b))
        os.remove(enl + "/Dos/Content/Neuf/BP_Neuf.uexp")
        ecrire(enl + "/Dos/Content/Props/SM_AilleursEnLigne.uasset")
        R, _t = self.assembler(self.cfg(superposer=True, en_ligne=enl), self.analyse())
        D = R["superposition"]
        envoyes = [x[2] for x in D["a_envoyer"]]
        self.assertIn("Dos/Content/Neuf/BP_Neuf.uexp", D["nouveaux"])
        self.assertIn("Assets.toml", envoyes, "l'Assets.toml change (SM_AilleursEnLigne gardée grâce à l'en ligne) : envoyé")
        ch = {c["chemin"]: c for c in D["changes"]}
        self.assertTrue(ch["Dos/Content/Cartes/Carte_Essai.umap"]["bruit"])
        self.assertIn("3 octets", ch["Dos/Content/Cartes/Carte_Essai.umap"]["detail"])
        self.assertNotIn("Dos/Content/Props/SM_Garde.uasset", envoyes, "identique : pas envoyé")
        self.assertIn("Dos/Content/Props/SM_AilleursEnLigne.uasset", D["en_ligne_non_produits"])
        self.assertIn("Dos/Content/Props/SM_AilleursEnLigne.uasset", D["en_ligne_non_produits_cites_par_une_cle"])
        self.assertTrue(os.path.exists(enl + "/Dos/Content/Props/SM_AilleursEnLigne.uasset"), "rien n'est supprimé en ligne")

    def test_manifeste_prefixe_retire(self):
        from eco_cook import enligne
        m = enligne.lire_manifeste(self.manifeste(), "pack-map")
        self.assertIn("Dos/Content/Props/SM_Garde.uasset", m)


class LuaClesNeuves(Temporaire):
    def test_cle_neuve_trouvee_dans_le_projet_et_carte_non_ajoutee(self):
        ecrire(self.d + "/Packages/core/a.lua", 'local PACK = "pack-map"\nlocal a = PACK .. "::BP_Neuf"\nlocal c = PACK .. "::Carte_Essai"\n'
               'local z = PACK .. "::Introuvable"\n')
        paquets = ["/Dos/Neuf/BP_Neuf", "/Dos/Cartes/Carte_Essai", "/Dos/__ExternalActors__/Cartes/Carte_Essai/X"]
        mnt = types.SimpleNamespace(fichier_source=lambda q: (q + (".umap" if "Carte" in q else ".uasset")) if q in paquets else None,
                                    paquets_du_dossier=lambda d: list(paquets))
        cfg = {"liste_blanche": {"paquets": [], "dossiers": [], "fichier": ""}, "lua": self.d + "/Packages", "nom_pack": "pack-map",
               "plugin": True, "dossiers_pack": ["Dos"], "maps": [], "packs_assets": [], "_toml_reference": ""}
        r = config.racines_supplementaires(cfg, mnt, config.inventaire(cfg))
        self.assertEqual([n["cle"] for n in r["lua"]["neuves"]], ["BP_Neuf"])
        self.assertIn("/Dos/Neuf/BP_Neuf", r["paquets"])
        self.assertNotIn("/Dos/Cartes/Carte_Essai", r["paquets"], "une carte n'entre que par « maps »")
        self.assertTrue(any("NON ajoutée" in a for a in r["alertes"]))
        self.assertTrue(any("Introuvable" in a and "aucun asset" in a for a in r["alertes"]))


class ConfigCLI(Temporaire):
    def test_options_cli_dans_la_config(self):
        sys.path.insert(0, PY)
        import importlib
        cm = importlib.import_module("cuisson_map")
        a = cm.parser().parse_args(["lua", "--assets-toml-reference", "x/Assets.toml", "--superposer", "--en-ligne", "m.txt"])
        cfg = cm.fusion(a)
        self.assertEqual((cfg["assets_toml_reference"], cfg["superposer"], cfg["en_ligne"]), ("x/Assets.toml", True, "m.txt"))

    def test_configs_existantes_compatibles(self):
        cfg = config.charger(None, {})
        for k in ("assets_toml_reference", "superposer", "en_ligne"):
            self.assertIn(k, cfg)
        self.assertFalse(cfg["superposer"])


if __name__ == "__main__":
    unittest.main()
