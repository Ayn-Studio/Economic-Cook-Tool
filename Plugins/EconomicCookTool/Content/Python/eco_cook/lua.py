"""Relevé des clés `pack::Asset` citées par le Lua (et .toml/.json/.js) d'un dossier Packages/ nanos.

Trois sortes de citations :
- clés littérales : "pack::Asset" ;
- clés résolues par concaténation (Lua seulement) : `PREFIXE .. "::Asset"`, `PREFIXE .. "::" .. "Asset"`, et l'appel `K("Asset")` d'une
  fonction d'enveloppe d'une ligne `function K(nom) return PREFIXE .. "::" .. nom end` ; PREFIXE = variable ou champ (`PACK`, `B.PACK`)
  affecté UNE seule fois dans le même fichier à une chaîne littérale (ou à une autre variable du fichier qui l'est), ou chaîne littérale ;
- concaténations non résolues : toute autre forme `.. "::X"`, `.. "::" ..`, `"pack::" .. x`, `K(variable)` : signalées (fichier:ligne).
Les commentaires Lua (`-- ...`, `--[[ ... ]]`) sont ignorés : une clé citée en commentaire ne compte pas.
"""
import os
import re

from . import toml_assets
from .chemins import norm

CLE = re.compile(r"""["']([A-Za-z0-9_\-]+)::([A-Za-z0-9_\-\.]+)["']""")
EXT = (".lua", ".toml", ".json", ".js")
IGNORER = ("node_modules", ".git")

_ID = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
_NOM_CLE = r"[A-Za-z0-9_\-\.]+"
# affectation simple d'une ligne : [local] NOM = "texte"  |  [local] NOM = AUTRE_NOM
AFFECT = re.compile(r"^\s*(?:local\s+)?(" + _ID + r")\s*=\s*(?:([\"'])([^\"'\n]*)\2|(" + _ID + r"))\s*[;,]?\s*$")
# fonction d'enveloppe d'une ligne : [local] function K(x) return PREFIXE .. "::" .. x end
ENVELOPPE = re.compile(r"(?:local\s+)?function\s+(" + _ID + r")\s*\(\s*([A-Za-z_]\w*)\s*\)\s*return\s+(" + _ID + r"|([\"'])[A-Za-z0-9_\-]+\4)"
                       r"\s*\.\.\s*([\"'])::\5\s*\.\.\s*\2\s*;?\s*end")
# PREFIXE .. "::Cle"   (la clé doit finir la chaîne ; suivie de `..`, c'est un morceau de clé : non résolue)
CONCAT_CLE = re.compile(r"(" + _ID + r"|([\"'])[A-Za-z0-9_\-]+\2)\s*\.\.\s*([\"'])::(" + _NOM_CLE + r")\3(?!\s*\.\.)")
# PREFIXE .. "::" .. "Cle"
CONCAT_CLE2 = re.compile(r"(" + _ID + r"|([\"'])[A-Za-z0-9_\-]+\2)\s*\.\.\s*([\"'])::\3\s*\.\.\s*([\"'])(" + _NOM_CLE + r")\4(?!\s*\.\.)")
# toute forme de concaténation autour de "::" (signalée si rien ne l'a résolue)
TOUTE_CONCAT = re.compile(r"""\.\.\s*["']::|["'][A-Za-z0-9_\-]*::["']\s*\.\.""")


def sans_commentaires_lua(t):
    """Remplace les commentaires Lua par des espaces (les retours à la ligne restent : numéros de ligne inchangés).
    Les chaînes ("...", '...', [[...]], [==[...]==]) sont respectées."""
    out, i, n = [], 0, len(t)
    while i < n:
        c = t[i]
        if c == "-" and t.startswith("--", i):
            m = re.match(r"--\[(=*)\[", t[i:])
            if m:
                fin = t.find("]" + m.group(1) + "]", i + len(m.group(0)))
                fin = n if fin < 0 else fin + len(m.group(1)) + 2
            else:
                fin = t.find("\n", i)
                fin = n if fin < 0 else fin
            out.append(re.sub(r"[^\n]", " ", t[i:fin]))
            i = fin
            continue
        if c in "\"'":
            j = i + 1
            while j < n and t[j] != c and t[j] != "\n":
                j += 2 if t[j] == "\\" else 1
            out.append(t[i:j + 1])
            i = j + 1
            continue
        if c == "[":
            m = re.match(r"\[(=*)\[", t[i:])
            if m:
                fin = t.find("]" + m.group(1) + "]", i + len(m.group(0)))
                fin = n if fin < 0 else fin + len(m.group(1)) + 2
                out.append(t[i:fin])
                i = fin
                continue
        out.append(c)
        i += 1
    return "".join(out)


def _valeurs_fichier(lignes):
    """{nom: [valeurs]} des affectations d'une ligne (valeur = ('lit', texte) ou ('nom', autre))."""
    aff = {}
    for ligne in lignes:
        m = AFFECT.match(ligne)
        if m:
            v = ("lit", m.group(3)) if m.group(2) else ("nom", m.group(4))
            aff.setdefault(m.group(1), []).append(v)
    return aff


def _resoudre_prefixe(expr, aff, prof=0):
    """Texte du préfixe ou None. `expr` = "littéral" ou NOM affecté une seule fois (à un littéral ou à un NOM résoluble)."""
    if expr[:1] in "\"'":
        return expr[1:-1]
    v = aff.get(expr)
    if not v or len(v) != 1 or prof > 4:
        return None
    genre, val = v[0]
    return val if genre == "lit" else _resoudre_prefixe(val, aff, prof + 1)


def _scanner_lua(texte, rel, cles, concat_res, concat_non, enveloppes_vues):
    lignes = sans_commentaires_lua(texte).splitlines()
    aff = _valeurs_fichier(lignes)
    env = {}
    for i, ligne in enumerate(lignes, 1):
        for m in ENVELOPPE.finditer(ligne):
            env[m.group(1)] = (m.group(3), i)
    for nom, (pref, i) in env.items():
        enveloppes_vues.append({"fichier": rel, "ligne": i, "fonction": nom, "prefixe": pref, "valeur": _resoudre_prefixe(pref, aff)})
    appel = None
    if env:
        appel = re.compile(r"(?<![\w\.:])(" + "|".join(re.escape(k) for k in sorted(env, key=len, reverse=True)) + r")\s*\(\s*([^()]*?)\s*\)")
    for i, ligne in enumerate(lignes, 1):
        src = "%s:%d" % (rel, i)
        couvert = []
        for m in CLE.finditer(ligne):
            cles.setdefault((m.group(1), m.group(2)), []).append(src)
            couvert.append(m.span())
        couvert += [m.span() for m in ENVELOPPE.finditer(ligne)]     # la définition d'une enveloppe n'est pas une citation
        for rx, gcle in ((CONCAT_CLE2, 5), (CONCAT_CLE, 4)):
            for m in rx.finditer(ligne):
                if any(a <= m.start() < b for a, b in couvert):
                    continue
                pref = _resoudre_prefixe(m.group(1), aff)
                couvert.append(m.span())
                if pref is None or "::" in pref or not re.fullmatch(r"[A-Za-z0-9_\-]+", pref):
                    concat_non.append((rel, i, ligne.strip()[:160], "préfixe « %s » non résolu dans le fichier" % m.group(1)))
                else:
                    concat_res.setdefault((pref, m.group(gcle)), []).append(src)
        if appel:
            for m in appel.finditer(ligne):
                if any(a <= m.start() < b for a, b in couvert):
                    continue
                couvert.append(m.span())
                pref = _resoudre_prefixe(env[m.group(1)][0], aff)
                arg = re.fullmatch(r"([\"'])(" + _NOM_CLE + r")\1", m.group(2))
                if arg and pref:
                    concat_res.setdefault((pref, arg.group(2)), []).append(src)
                else:
                    concat_non.append((rel, i, ligne.strip()[:160], "appel %s(%s) non résolu" % (m.group(1), m.group(2)[:40])))
        for m in TOUTE_CONCAT.finditer(ligne):
            if not any(a <= m.start() < b for a, b in couvert):
                concat_non.append((rel, i, ligne.strip()[:160], "concaténation"))
                break


def scanner(dossier_packages):
    """-> {'cles': {(pack, cle): [src]}  (littérales), 'cles_concat': {(pack, cle): [src]} (résolues par concaténation),
           'concat': [(fichier, ligne, texte, raison)] (non résolues), 'enveloppes': [...], 'fichiers': n}"""
    cles, concat_res, concat_non, envs, n = {}, {}, [], [], 0
    for d, sous, fs in os.walk(dossier_packages):
        sous[:] = sorted(s for s in sous if s not in IGNORER)
        for f in sorted(fs):
            if not f.endswith(EXT):
                continue
            p = norm(os.path.join(d, f))
            try:
                with open(p, "rb") as fh:
                    t = fh.read().decode("utf-8", errors="replace")
            except OSError:
                continue
            n += 1
            rel = os.path.relpath(p, dossier_packages).replace("\\", "/")
            if f.endswith(".lua"):
                _scanner_lua(t, rel, cles, concat_res, concat_non, envs)
                continue
            for i, ligne in enumerate(t.splitlines(), 1):
                for m in CLE.finditer(ligne):
                    cles.setdefault((m.group(1), m.group(2)), []).append("%s:%d" % (rel, i))
    return {"cles": cles, "cles_concat": concat_res, "concat": concat_non, "enveloppes": envs, "fichiers": n}


def resoudre(releve, packs, mounts_pack_cible=None):
    """Résout les clés (littérales et concaténations résolues) par les Assets.toml des packs (`packs` = toml_assets.inventaire_packs).

    -> {'resolues': [{'pack','cle','section','paquet','sources','origine'}], 'inconnues': [(pack, cle, sources)],
        'inconnues_detail': [{'pack','cle','sources','origine'}], 'packs_absents': {pack: n}}
    (nanos-world et autres packs natifs : comptés, non résolus). origine = 'littérale' ou 'concaténation'."""
    toutes = {}
    for (pack, cle), src in releve["cles"].items():
        toutes.setdefault((pack, cle), {"sources": [], "origine": "littérale"})["sources"] += src
    for (pack, cle), src in releve.get("cles_concat", {}).items():
        e = toutes.setdefault((pack, cle), {"sources": [], "origine": "concaténation"})
        e["sources"] += src
    res, inc, inc_d, absents = [], [], [], {}
    for (pack, cle), e in sorted(toutes.items()):
        src = e["sources"]
        info = packs.get(pack)
        if not info:
            absents[pack] = absents.get(pack, 0) + 1
            continue
        ent = info["entrees"].get(cle)
        if not ent:
            inc.append((pack, cle, src[:3]))
            inc_d.append({"pack": pack, "cle": cle, "sources": src[:5], "origine": e["origine"]})
            continue
        section, brut, chemin = ent
        res.append({"pack": pack, "cle": cle, "section": section, "brut": brut, "chemin": chemin, "origine": e["origine"],
                    "paquet": toml_assets.chemin_vers_paquet(chemin, info["plugin"]), "sources": src[:5]})
    return {"resolues": res, "inconnues": inc, "inconnues_detail": inc_d, "packs_absents": absents}
