# verifier_pack : vérificateur d'imports d'un pack nanos cuit
Lit les `.uasset` cuits d'un pack (CUE4Parse, sans éditeur ni usmap) et signale tout import vers un paquet absent du pack, de ses `assets_requirements` et du moteur 5.7.
Compiler : `dotnet publish -c Release -o bin` (net10.0, paquet NuGet CUE4Parse 1.2.2.202610).
Usage : `verifier_pack.exe <dossier_pack> [--packs <racine_des_packs>] [--tsv sortie.tsv] [--tolerer ThirdPerson,Input,...] [--ok-roots A,B] [--version UE5_7]`
Code retour 0 = 0 manquant (les racines tolérées sont listées « hors pack, toléré »), 2 = défauts. Pack en plugin : le dossier `Content/` n'entre pas dans le nom du paquet.
Limite : seuls les imports durs sont lus (pas les références souples) ; le serveur nanos local reste la seconde preuve.
