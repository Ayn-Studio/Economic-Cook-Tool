// verifier_pack : verifie les imports des paquets cuits d'un pack nanos .
// Usage : verifier_pack <dossier_pack> [--packs <racine_des_packs>] [--ok-roots A,B] [--tsv sortie.tsv] [--version UE5_7]
//  - pack = dossier avec Assets.toml + <unreal_folder>/... (.uasset/.uexp/.ubulk)
//  - un import vers /Script, /Engine, une racine « ok » (NanosWorld, plugins moteur) est ignore ;
//  - un import vers un paquet qui n'est ni dans le pack ni dans ses assets_requirements (transitifs, cherches dans --packs) = MANQUANT.
// Code de sortie : 0 si 0 manquant, 2 sinon.
using System.Text.RegularExpressions;
using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Readers;
using CUE4Parse.UE4.Versions;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider;

if (args.Length < 1) { Console.Error.WriteLine("usage: verifier_pack <pack> [--packs <racine>] [--ok-roots A,B] [--tsv out] [--version UE5_7] [--moteur <racine UE>]"); return 1; }
string packDir = args[0].TrimEnd('\\', '/');
string packsRoot = Path.GetDirectoryName(packDir)!;
string? tsv = null; string ver = "UE5_7";
string moteurRacine = Environment.GetEnvironmentVariable("UE_ROOT") ?? @"C:\Program Files\Epic Games\UE_5.7";
var tolerer = new List<string> { "ThirdPerson", "Input", "Characters/Mannequins", "LevelPrototyping", "Collections", "Developers", "Splash" };
var toleres = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
var okRoots = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { "Script", "Engine", "NanosWorld", "Temp", "Memory" };
for (int i = 1; i < args.Length; i++)
{
    if (args[i] == "--packs") packsRoot = args[++i];
    else if (args[i] == "--tsv") tsv = args[++i];
    else if (args[i] == "--version") ver = args[++i];
    else if (args[i] == "--moteur") moteurRacine = args[++i];
    else if (args[i] == "--tolerer") { tolerer.Clear(); foreach (var r in args[++i].Split(',', StringSplitOptions.RemoveEmptyEntries)) tolerer.Add(r.Trim().Trim('/')); }
    else if (args[i] == "--ok-roots") foreach (var r in args[++i].Split(',', StringSplitOptions.RemoveEmptyEntries)) okRoots.Add(r.Trim());
}
// racines des plugins moteur (Content montee sous /NomDuPlugin)
var moteur = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase) { ["Engine"] = Path.Combine(moteurRacine, "Engine", "Content") };
foreach (var up in Directory.EnumerateFiles(Path.Combine(moteurRacine, "Engine", "Plugins"), "*.uplugin", SearchOption.AllDirectories))
{
    var n = Path.GetFileNameWithoutExtension(up);
    okRoots.Add(n);
    var c = Path.Combine(Path.GetDirectoryName(up)!, "Content");
    if (Directory.Exists(c)) moteur[n] = c;
}
var moteurAbsent = new Dictionary<string, List<string>>(StringComparer.OrdinalIgnoreCase);

static (List<string> folders, List<string> reqs, bool plugin) LireToml(string dir)
{
    var t = File.ReadAllText(Path.Combine(dir, "Assets.toml"));
    List<string> Liste(string cle)
    {
        var m = Regex.Match(t, cle + @"\s*=\s*\[(.*?)\]", RegexOptions.Singleline);
        var l = new List<string>();
        if (!m.Success) return l;
        foreach (var line in m.Groups[1].Value.Split('\n'))
        {
            var s = line.Trim();
            if (s.StartsWith("#")) continue;
            foreach (Match q in Regex.Matches(s, "\"([^\"]+)\"")) l.Add(q.Groups[1].Value);
        }
        return l;
    }
    var pl = Regex.Match(t, @"is_plugin_content\s*=\s*(true|false)").Groups[1].Value == "true";
    return (Liste("unreal_folders"), Liste("assets_requirements"), pl);
}

// index des paquets d'un pack : cle = "Dossier/chemin" en minuscules
HashSet<string> Indexer(string dir, List<string> folders, bool plugin)
{
    var s = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    foreach (var f in folders)
    {
        var root = Path.Combine(dir, f);
        if (!Directory.Exists(root)) continue;
        foreach (var file in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories))
        {
            var ext = Path.GetExtension(file).ToLowerInvariant();
            if (ext != ".uasset" && ext != ".umap") continue;
            var rel = Path.GetRelativePath(dir, file).Replace('\\', '/');
            var key = rel.Substring(0, rel.Length - ext.Length);
            if (plugin) { var seg = key.Split('/'); if (seg.Length > 2 && seg[1].Equals("Content", StringComparison.OrdinalIgnoreCase)) key = seg[0] + "/" + string.Join('/', seg.Skip(2)); }
            s.Add(key);
        }
    }
    return s;
}

var (folders, reqs, plugin) = LireToml(packDir);
var present = Indexer(packDir, folders, plugin);
var roots = new HashSet<string>(folders, StringComparer.OrdinalIgnoreCase);
var seenReq = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
var queue = new Queue<string>(reqs);
var reqManquants = new List<string>();
while (queue.Count > 0)
{
    var r = queue.Dequeue();
    if (!seenReq.Add(r)) continue;
    var d = Path.Combine(packsRoot, r);
    if (!File.Exists(Path.Combine(d, "Assets.toml"))) { reqManquants.Add(r); continue; }
    var (f2, q2, pl2) = LireToml(d);
    foreach (var x in f2) roots.Add(x);
    foreach (var p in Indexer(d, f2, pl2)) present.Add(p);
    foreach (var x in q2) queue.Enqueue(x);
}

var egame = Enum.Parse<EGame>("GAME_" + ver);
var vc = new VersionContainer(egame);
var provider = new DefaultFileProvider(packDir, SearchOption.AllDirectories, vc, StringComparer.OrdinalIgnoreCase);
provider.MappingsContainer = new DummyMappings();
provider.Initialize();
int nb = 0, erreurs = 0;
var manquants = new Dictionary<string, List<string>>(StringComparer.OrdinalIgnoreCase);
var racinesInconnues = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
var lignes = new List<string> { "citeur	cible	raison" };
foreach (var gf in provider.Files.Values)
{
    if (!(gf.Path.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase) || gf.Path.EndsWith(".umap", StringComparison.OrdinalIgnoreCase))) continue;
    var citeur = gf.Path.Substring(0, gf.Path.LastIndexOf('.'));
    nb++;
    try
    {
        var pkg = (Package)provider.LoadPackage(gf);
        foreach (var imp in pkg.ImportMap)
        {
            if (imp.ClassName.Text != "Package") continue;
            var name = imp.ObjectName.Text;
            if (!name.StartsWith("/")) continue;
            var parts = name.TrimStart('/').Split('/');
            string cle = parts[0].Equals("Game", StringComparison.OrdinalIgnoreCase) ? string.Join('/', parts.Skip(1)) : string.Join('/', parts);
            if (cle.Length == 0) continue;
            var racine = cle.Split('/')[0];
            if (present.Contains(cle)) continue;
            if (tolerer.Any(t => cle.Equals(t, StringComparison.OrdinalIgnoreCase) || cle.StartsWith(t + "/", StringComparison.OrdinalIgnoreCase)) && !roots.Contains(racine))
            { toleres[name] = toleres.GetValueOrDefault(name) + 1; continue; }
            if (moteur.TryGetValue(racine, out var cdir))
            {
                var rel = cle.Length > racine.Length ? cle.Substring(racine.Length + 1) : "";
                if (File.Exists(Path.Combine(cdir, rel + ".uasset")) || File.Exists(Path.Combine(cdir, rel + ".umap"))) continue;
                if (!roots.Contains(racine))
                {
                    if (!moteurAbsent.TryGetValue(name, out var lm)) moteurAbsent[name] = lm = new List<string>();
                    lm.Add(citeur);
                    lignes.Add($"{citeur}\t{name}\tabsent du moteur 5.7 (racine plugin moteur)");
                    continue;
                }
            }
            else if (okRoots.Contains(racine) && !roots.Contains(racine)) continue;
            if (!roots.Contains(racine))
            {
                racinesInconnues[racine] = racinesInconnues.GetValueOrDefault(racine) + 1;
                lignes.Add($"{citeur}	{name}	racine inconnue");
                continue;
            }
            if (!manquants.TryGetValue(name, out var l)) manquants[name] = l = new List<string>();
            l.Add(citeur);
            lignes.Add($"{citeur}	{name}	absent du pack et de ses requirements");
        }
    }
    catch (Exception ex)
    {
        erreurs++;
        lignes.Add($"{citeur}		ILISIBLE: {ex.GetType().Name} {ex.Message.Split((char)10)[0]}");
    }
}
Console.WriteLine($"pack={Path.GetFileName(packDir)} dossiers=[{string.Join(',', folders)}] plugin={plugin} requirements=[{string.Join(',', seenReq)}]");
if (reqManquants.Count > 0) Console.WriteLine($"REQUIREMENTS introuvables dans {packsRoot} : {string.Join(',', reqManquants)}");
Console.WriteLine($"paquets lus={nb} illisibles={erreurs} cibles_manquantes={manquants.Count} racines_inconnues={racinesInconnues.Count} absents_du_moteur={moteurAbsent.Count} hors_pack_toleres={toleres.Count}");
foreach (var kv in toleres.OrderByDescending(k => k.Value).Take(10)) Console.WriteLine($"  hors pack, toléré {kv.Key} ({kv.Value} imports)");
foreach (var kv in manquants.OrderByDescending(k => k.Value.Count).Take(15))
    Console.WriteLine($"  MANQUANT {kv.Key}  (cite par {kv.Value.Count}, ex. {kv.Value[0]})");
foreach (var kv in moteurAbsent.OrderByDescending(k => k.Value.Count).Take(10))
    Console.WriteLine($"  ABSENT DU MOTEUR {kv.Key} (cite par {kv.Value.Count}, ex. {kv.Value[0]})");
foreach (var kv in racinesInconnues.OrderByDescending(k => k.Value).Take(15))
    Console.WriteLine($"  RACINE INCONNUE /{kv.Key} ({kv.Value} imports)");
if (tsv != null) File.WriteAllLines(tsv, lignes);
Console.WriteLine(manquants.Count == 0 && racinesInconnues.Count == 0 && erreurs == 0 ? "RESULTAT : 0 manquant" : "RESULTAT : DEFAUTS");
return manquants.Count == 0 && racinesInconnues.Count == 0 && erreurs == 0 ? 0 : 2;

class DummyMappings : ITypeMappingsProvider { public TypeMappings MappingsForGame => new TypeMappings(); public void Load(string s, StringComparer c){} public void Load(byte[] b, StringComparer c){} public void Reload(){} }
