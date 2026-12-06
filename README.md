# Economic Cook Tool

**Cuire seulement ce que tes maps utilisent.** Un plugin Unreal Engine (fenêtre + ligne de commande) pour les serveurs
[nanos world](https://nanos.world) : tu choisis une ou plusieurs maps, l'outil trouve tout ce dont elles ont besoin, ajoute ce que tu lui
demandes en plus, cuit uniquement ça et écrit un pack nanos prêt à l'emploi, `Assets.toml` compris.

> *English summary — Economic Cook Tool is an Unreal Engine 5 editor plugin and CLI for nanos world servers. Pick your maps, it computes
> their full dependency closure (hard and soft references, World Partition external actors, assets referenced from your Lua code), cooks
> only that, and writes a ready-to-use nanos asset pack next to your old one. On our test projects, packs shrank by up to 82 % with zero
> missing assets. The UI and docs are in French for now. Free to use, even for
> commercial servers; reselling it is not allowed (PolyForm Shield 1.0.0).*

---

## Le problème

Sur nanos world, une map est livrée dans un pack d'assets cuit. Dans la pratique, ce pack contient souvent **tout le dossier du projet** :
le kit de props acheté pour une autre map, les démos des packs du Marketplace, les essais abandonnés… Les joueurs téléchargent des Go
qu'ils n'afficheront jamais, et le serveur met plus de temps à démarrer.

Trier à la main n'est pas une option : une map moderne dépend de milliers d'assets, dont une partie n'est visible qu'au moment où le
code Lua les fait apparaître.

## Ce que fait l'outil

1. **Il analyse** tes maps avec l'Asset Registry d'Unreal : références dures et souples, acteurs externes du World Partition
   (`__ExternalActors__`, `__ExternalObjects__`), sous-niveaux. Tu obtiens la liste des assets et une estimation de la taille, avant de cuire quoi que ce soit.
2. **Il lit ton Lua.** Toutes les clés `pack::Asset` citées dans le dossier `Packages/` de ton serveur sont retrouvées, résolues grâce aux
   `Assets.toml` des packs, et ajoutées d'office. La liste t'est montrée ; les clés construites par concaténation (`"pack::" .. nom`) sont signalées.
3. **Il ajoute ta liste blanche** : des assets ou des dossiers entiers que tu veux garder quoi qu'il arrive.
4. **Il cuit seulement ça** avec le cooker d'Unreal (`-run=Cook -map=… -PACKAGE=…`), par lots, avec les bons réglages pour nanos.
5. **Il assemble un nouveau pack** au format attendu par nanos (`Assets.toml` avec `unreal_folders`, `is_plugin_content`, les clés de
   l'ancien pack quand elles existent encore), **à côté** de l'ancien. Ton pack actuel n'est jamais modifié : tu remplaces quand tu as testé.
6. **Il te rend des comptes** : un rapport `.md` et `.json` avec la taille avant / après, ce qui a été retiré dossier par dossier, ce que la
   liste blanche et le Lua ont ajouté, et les alertes (asset retiré mais cité ailleurs, prérequis introuvable, shader perdu…).

## Résultats sur des projets réels

Mesurés le 6 décembre 2026 sur trois projets nanos world en Unreal 5.7 (serveurs RP, de 8 à 24 Go de contenu).
Chaque pack a été vérifié par le vérificateur d'imports fourni (aucun asset manquant), et les trois derniers ont été chargés par un serveur
nanos local sans aucune erreur `Invalid Asset`.

| Projet | Maps cuites | Avant | Après | Gain |
|---|---|---|---|---|
| A | une grande map seule | 9,27 Go | 5,87 Go | **−37 %** |
| A | une map de démo seule | 9,27 Go | 2,94 Go | **−68 %** |
| A | les 8 maps du pack | 9,85 Go | 8,80 Go | −11 % |
| B | deux petites maps | 7,52 Go | 1,37 Go | **−82 %** |
| B | une map World Partition + assets cités par le Lua | 20 Go (contenu source) | 9,79 Go | −51 % |
| C | deux maps | 23,7 Go (contenu source) | 4,31 Go | **−82 %** |

Ce que ça dit honnêtement : le gain est énorme quand un pack sert une seule map ou quelques maps ; quand toutes les maps du pack sont
cuites ensemble, il ne reste que le vrai superflu (−11 % sur le projet A).

## Installation

**Il te faut :**
- Windows, Unreal Engine **5.7** (le plugin compile aussi en 5.5, mais aucune cuisson n'y a encore été prouvée) ;
- un projet nanos world (ADK) ;
- Python 3.11 ou plus pour la ligne de commande (la fenêtre utilise celui d'Unreal). Aucune bibliothèque à installer ;
- facultatif : le SDK .NET 10 pour compiler le vérificateur d'imports.

**Étapes :**
1. Compile le plugin une fois pour ta version d'Unreal (il faut Visual Studio avec les outils C++, comme pour n'importe quel plugin) :
   ```
   RunUAT.bat BuildPlugin -Plugin="<chemin>\EconomicCookTool.uplugin" -Package="<dossier de sortie>" -TargetPlatforms=Win64
   ```
2. Copie le dossier produit (il contient `Binaries/`) dans le dossier `Plugins/` de ton projet, sous le nom `EconomicCookTool`.
3. Ouvre le projet : la fenêtre est dans le menu **Outils > Cuisson ciblée des maps** (ou commande console `EconomicCook.Ouvrir`).

## Utiliser la fenêtre

Remplis les champs de haut en bas :

| Champ | À quoi il sert |
|---|---|
| **Projet** | Le `.uproject` à cuire (par défaut, celui qui est ouvert). |
| **Maps à cuire** | Une map par ligne, sous forme de chemin de paquet (`/Game/Maps/MaCarte`). Le bouton « Ajouter la carte ouverte » le fait pour toi. |
| **Liste blanche** | Assets ou dossiers à garder en plus, un par ligne. « Ajouter la sélection du Content Browser » remplit la liste depuis ta sélection. |
| **Dossier Lua** | Le dossier `Packages/` de ton serveur : les clés `pack::Asset` qu'il cite sont ajoutées automatiquement. |
| **Dossiers Assets** | Le ou les dossiers `Assets/` de tes serveurs, pour résoudre ces clés. |
| **Ancien pack** | Facultatif. Sert à reprendre l'en-tête et les clés de l'`Assets.toml`, et à mesurer le « avant ». Jamais modifié. |
| **Plugins du moteur** | Les plugins moteur dont le contenu doit partir avec le pack (ex. `Water;Landmass` si ta map a de l'eau). |
| **Nom, dossiers du pack, case plugin** | Le nom du nouveau pack, ses `unreal_folders`, et si le contenu vient d'un plugin. |
| **Sortie / Travail** | Où écrire le pack, et où poser les cuissons intermédiaires (prévois de la place, elles sont supprimées à la fin). |

Puis :
- **Analyser** : la liste, la taille estimée et les alertes, sans rien cuire (environ une minute) ;
- **Cuire** : analyse, cuisson, assemblage et rapport. Le journal défile à droite.

La fenêtre lance la cuisson dans un processus séparé (`UnrealEditor-Cmd`). Sur une machine juste en mémoire, ferme l'éditeur pendant la cuisson.

## Utiliser la ligne de commande

Tout ce que fait la fenêtre se fait aussi en ligne de commande, pratique pour un script ou une intégration continue :

```
python outils/cuisson_map.py analyser --config cfg.json
python outils/cuisson_map.py cuire    --config cfg.json [--verifier verifier_pack.exe] [--garder] [--reanalyser]
python outils/cuisson_map.py lua      --config cfg.json     # relevé des clés du Lua seulement, sans Unreal
python outils/cuisson_map.py nettoyer --travail <dossier>   # supprime les cuissons intermédiaires
```

Exemple de `cfg.json` :

```json
{
  "uproject": "C:/MonProjet/NanosWorldADK.uproject",
  "maps": ["/Game/Maps/MaCarte"],
  "liste_blanche": { "paquets": [], "dossiers": ["/Game/MonDossier/Meteo"], "fichier": "" },
  "lua": "C:/MonServeur/Packages",
  "packs_assets": ["C:/MonServeur/Assets"],
  "nom_pack": "ma-map", "dossiers_pack": ["MonDossier"], "plugin": false,
  "moteur_inclus": ["Water", "Landmass"],
  "sortie": "D:/cuisson/sortie",
  "travail": "D:/cuisson/travail"
}
```

Les options (`--map`, `--ajouter`, `--liste-blanche fichier.txt`, `--lua`, `--ancien-pack`, `--dossiers`, `--plugin`, `--moteur`…) écrasent le
fichier. Une liste blanche en fichier texte contient un paquet ou un dossier par ligne, `#` pour un commentaire. Le moteur est trouvé tout
seul (variable `UE_ROOT`, installations de l'Epic Games Launcher, puis emplacements habituels) ; `--moteur` le force.

## Vérifier un pack avant de le livrer

`outils/verifier_pack/` contient un petit vérificateur (C#, basé sur [CUE4Parse](https://github.com/FabianFG/CUE4Parse)) qui lit chaque
paquet cuit du pack, sans éditeur, et signale tout import vers un asset que ni le pack, ni ses `assets_requirements`, ni le moteur ne fournissent.

```
cd outils/verifier_pack
dotnet publish -c Release -o bin
bin\verifier_pack.exe <dossier_du_pack> --packs <dossier_Assets_du_serveur> [--moteur <racine UE>]
```

Code de sortie 0 : aucun manquant. Les imports vers le gabarit de base de l'ADK (`ThirdPerson`, `Input`, `Mannequins`…) sont listés
« hors pack, toléré » plutôt que comptés comme des erreurs (`--tolerer` pour changer la liste). Passe `--verifier bin\verifier_pack.exe` à
`cuire` pour qu'il tourne automatiquement après l'assemblage.

Le vérificateur ne lit que les références dures : pour une certitude complète, lance aussi un serveur nanos local sur le pack et cherche
`Invalid` dans son journal.

## Bon à savoir

- **Matériaux gris en jeu ?** L'outil cuit avec `bShareMaterialShaderCode=False`, parce que nanos ne lit pas les archives de shaders partagées.
  Si tu cuis à la main, garde ce réglage.
- **Première cuisson longue.** Si les shaders du projet ne sont pas dans le cache (DDC), la première cuisson compile tout : compte environ
  3 assets par minute sur la fin. Les suivantes prennent quelques minutes.
- **Un seul lancement par dossier de travail.** Un verrou (`.verrou`) refuse une deuxième cuisson dans le même dossier : deux cooker sur les
  mêmes fichiers plantent.
- **Ton projet n'est pas modifié.** L'outil peut cuire dans une « copie légère » (liens vers ton `Content`) ; il retire toujours les liens avant
  de supprimer la copie, pour ne jamais toucher au projet d'origine.
- **Un échec ne casse jamais ton pack précédent.** Le nouveau pack est assemblé dans `<nom>.tmp_eco`, contrôlé (shaders, clés), et seulement
  alors mis en place : l'ancien pack de sortie devient `<nom>.precedent` (un seul est gardé, supprime-le quand tu n'en as plus besoin). Si
  quelque chose échoue ou si tu fais Ctrl+C, le dossier temporaire est effacé et le pack précédent reste tel quel.
- **`nettoyer` ne supprime que ce que l'outil a créé.** Le dossier de travail porte un fichier `.eco_cook_travail`, la copie légère un fichier
  `.eco_cook_copie` ; sans eux, `nettoyer` refuse. Il refuse aussi une racine de disque, et un dossier de travail qui est (ou contient) ton
  projet, le `.uproject`, la sortie ou l'ancien pack.
- **Plugin du moteur oublié ?** Deux contrôles. À l'analyse : si une référence dure vise un plugin du moteur (`/Water`, `/Landmass`, `/Niagara`…)
  que ni « Plugins du moteur », ni un pack prérequis ne fournit, ALERTE (« 54 paquets durs de /Water ne seront dans aucun pack : ajouter Water
  aux plugins du moteur ? »). Après la cuisson : si le cooker a cuit du contenu de plugin qu'aucun pack ne fournit, ALERTE quand un fichier du
  pack le cite, simple NOTE sinon (liste des plugins). Console, journal de la fenêtre et rapport. Règle l'alerte avant de livrer le pack.
- **Prends un SSD.** Dossier de travail et sortie sur un SSD (NVMe de préférence) : la cuisson et l'assemblage sont bien plus rapides. Sur un
  disque rotatif, l'outil te prévient (sans bloquer). Par défaut la fenêtre travaille dans `Saved/EconomicCook` du projet.
- **Assemblage rapide.** Les fichiers cuits sont reliés au pack par des liens durs (pas de copie, pas de place en plus) ; si le travail et la
  sortie sont sur deux volumes, l'outil copie. Supprimer le dossier de travail ne touche jamais au pack.
- **Pas d'analyse en double.** « Cuire » reprend l'analyse de la même config si les cartes et les racines n'ont pas changé depuis ;
  `--reanalyser` force une analyse neuve.
- **Durée de chaque étape.** Le journal et le rapport donnent le temps de l'analyse, de chaque lot de cuisson, de l'assemblage (copie,
  shaders, clés), du vérificateur et du rapport.
- **L'estimation est prudente vers le bas.** Le pack cuit pèse en général de 1,05 à 1,45 fois l'estimation de l'analyse ; la fenêtre affiche cette fourchette.

## Limites connues

- Les clés Lua construites par concaténation ne peuvent pas être devinées : elles sont signalées, ajoute-les à la liste blanche.
- Sans ancien pack, l'`Assets.toml` ne contient que les maps et les clés trouvées dans le Lua.
- Cuisson prouvée en Unreal 5.7 uniquement ; le plugin compile en 5.5.
- Windows seulement pour l'instant.

## Organisation du dépôt

```
Plugins/EconomicCookTool/
  EconomicCookTool.uplugin
  Content/Python/cuisson_map.py     ligne de commande
  Content/Python/eco_cook/          analyse, relevé Lua, cuisson, assemblage, rapport
  Source/EconomicCookToolEditor/    fenêtre de l'éditeur (Slate)
outils/
  cuisson_map.py                    raccourci vers la ligne de commande
  verifier_pack/                    vérificateur d'imports (C#)
```

## Licence

Economic Cook Tool est sous licence [PolyForm Shield 1.0.0](LICENSE.md). En clair :

- ✅ tu peux l'utiliser gratuitement, y compris pour un serveur nanos world qui gagne de l'argent ;
- ✅ tu peux le modifier et partager tes modifications, en gardant la licence et la mention « Ayn Studio » ;
- ❌ tu ne peux pas le **vendre**, ni t'en servir pour proposer un outil concurrent.

Ce résumé n'a pas de valeur juridique : seul le texte de [LICENSE.md](LICENSE.md) fait foi.

---

Fait par **Ayn Studio** pour les serveurs nanos world. Les retours et les tickets sont les bienvenus.
