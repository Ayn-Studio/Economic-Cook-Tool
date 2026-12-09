"""Lecture des imports d'un paquet cuit « loose » (.uasset/.umap + .uexp) d'Unreal 5.x, en Python standard seul.

Lit l'en-tête (FPackageFileSummary), la table des noms, la table des imports et la liste des références souples, et renvoie les noms des
paquets importés (imports de classe « Package » sans Outer) et des paquets cités en souple. Sert au contrôle des fichiers cuits repris
sans source (`cuits_repris`) ; le vérificateur CUE4Parse (outils/verifier_pack) reste la preuve complète sur tout le pack.
Toute incohérence de lecture lève ErreurLecture (le paquet est alors signalé « illisible », jamais compté comme sain)."""
import struct

TAG = 0x9E2A83C1
# versions d'objet UE5 (EUnrealEngineObjectUE5Version) qui changent la mise en page lue ici
UE5_OPTIONAL_RESOURCES = 1003
UE5_REMOVE_ASSET_PATH_FNAMES = 1007
UE5_ADD_SOFTOBJECTPATH_LIST = 1008
UE5_METADATA_SERIALIZATION_OFFSET = 1014
UE5_VERSE_CELLS = 1015
UE5_PACKAGE_SAVED_HASH = 1016
UE4_NAME_HASHES_SERIALIZED = 504
UE4_SERIALIZE_TEXT_IN_PACKAGES = 459
UE4_NON_OUTER_PACKAGE_IMPORT = 520
PKG_FILTER_EDITOR_ONLY = 0x80000000


class ErreurLecture(Exception):
    pass


class _Lecteur:
    def __init__(self, b):
        self.b, self.p = b, 0

    def _u(self, fmt):
        n = struct.calcsize(fmt)
        if self.p + n > len(self.b):
            raise ErreurLecture("fin de fichier à l'octet %d" % self.p)
        v = struct.unpack_from(fmt, self.b, self.p)
        self.p += n
        return v[0] if len(v) == 1 else v

    def i32(self):
        return self._u("<i")

    def u32(self):
        return self._u("<I")

    def saut(self, n):
        if n < 0 or self.p + n > len(self.b):
            raise ErreurLecture("saut hors du fichier")
        self.p += n

    def chaine(self):
        n = self.i32()
        if n == 0:
            return ""
        if n > 0:
            if n > 4096:
                raise ErreurLecture("chaîne trop longue (%d)" % n)
            s = self.b[self.p:self.p + n - 1].decode("latin-1")
            self.saut(n)
            return s
        n = -n
        if n > 4096:
            raise ErreurLecture("chaîne trop longue (%d)" % n)
        s = self.b[self.p:self.p + 2 * (n - 1)].decode("utf-16-le", errors="replace")
        self.saut(2 * n)
        return s


VERSION_UE57 = (522, 1018)                       # versions d'objet UE4 / UE5 d'Unreal 5.7 (lues dans des paquets 5.7 versionnés)


def lire(chemin, version_defaut=VERSION_UE57):
    """-> {'durs': set(paquets importés), 'souples': set(paquets cités en souple)}. Lève ErreurLecture.
    version_defaut : versions (UE4, UE5) supposées pour un paquet cuit sans versions (cas habituel d'une cuisson nanos)."""
    with open(chemin, "rb") as f:
        b = f.read()
    return lire_octets(b, version_defaut)


def lire_octets(b, version_defaut=VERSION_UE57):
    r = _Lecteur(b)
    if r.u32() != TAG:
        raise ErreurLecture("pas un paquet Unreal (signature)")
    legacy = r.i32()
    if legacy > -8 or legacy < -9:
        raise ErreurLecture("version d'en-tête non gérée (%d) : paquet antérieur à UE5 ou trop récent" % legacy)
    if legacy != -4:
        r.i32()                                   # LegacyUE3Version
    ue4 = r.i32()
    ue5 = r.i32()
    r.i32()                                       # FileVersionLicenseeUE
    if ue4 == 0 and ue5 == 0:
        ue4, ue5 = version_defaut              # paquet cuit « unversioned » : versions du moteur qui l'a cuit
    if ue5 >= UE5_PACKAGE_SAVED_HASH:
        r.saut(20)                                # SavedHash (FIoHash)
        r.i32()                                   # TotalHeaderSize
    n_custom = r.i32()
    if not 0 <= n_custom <= 1024:
        raise ErreurLecture("versions personnalisées incohérentes (%d)" % n_custom)
    r.saut(20 * n_custom)                         # FGuid + int32
    if ue5 < UE5_PACKAGE_SAVED_HASH:
        r.i32()                                   # TotalHeaderSize
    r.chaine()                                    # PackageName / FolderName
    flags = r.u32()
    n_noms, off_noms = r.i32(), r.i32()
    n_souples = off_souples = 0
    if ue5 >= UE5_ADD_SOFTOBJECTPATH_LIST:
        n_souples, off_souples = r.i32(), r.i32()
    if not (flags & PKG_FILTER_EDITOR_ONLY):
        r.chaine()                                # LocalizationId (paquet non cuit)
    if ue4 >= UE4_SERIALIZE_TEXT_IN_PACKAGES:
        r.i32(), r.i32()                          # GatherableTextData
    r.i32(), r.i32()                              # ExportCount / ExportOffset
    n_imp, off_imp = r.i32(), r.i32()
    for n, off in ((n_noms, off_noms), (n_imp, off_imp), (n_souples, off_souples)):
        if n < 0 or n > 1_000_000 or (n and not 0 < off < len(b)):
            raise ErreurLecture("table hors du fichier (n=%d, décalage=%d)" % (n, off))

    # table des noms
    r.p = off_noms
    noms = []
    for _ in range(n_noms):
        noms.append(r.chaine())
        if ue4 >= UE4_NAME_HASHES_SERIALIZED:
            r.saut(4)

    def nom():
        i, num = r.i32(), r.i32()
        if not 0 <= i < len(noms):
            raise ErreurLecture("indice de nom hors table (%d / %d)" % (i, len(noms)))
        return noms[i] if num == 0 else "%s_%d" % (noms[i], num - 1)

    # imports : ClassPackage, ClassName, OuterIndex, ObjectName, [PackageName], [bImportOptional]
    durs = set()
    r.p = off_imp
    avec_nom_paquet = not (flags & PKG_FILTER_EDITOR_ONLY) and ue4 >= UE4_NON_OUTER_PACKAGE_IMPORT
    for _ in range(n_imp):
        _cp, classe, outer, objet = nom(), nom(), r.i32(), nom()
        if avec_nom_paquet:
            nom()
        if ue5 >= UE5_OPTIONAL_RESOURCES:
            r.i32()
        if outer == 0:
            if classe != "Package":
                raise ErreurLecture("import racine de classe « %s » (attendu Package) : mise en page mal lue" % classe)
            durs.add(objet)

    # références souples (FSoftObjectPath = paquet, asset, sous-chemin)
    souples = set()
    if n_souples:
        r.p = off_souples
        for _ in range(n_souples):
            paquet = nom()
            nom()
            if ue5 >= UE5_REMOVE_ASSET_PATH_FNAMES:
                r.chaine()
            if paquet and paquet != "None":
                souples.add(paquet)
    return {"durs": durs, "souples": souples}


def racine(paquet):
    """'/MonMontage/Ocean/X' -> 'MonMontage' ; '' si le nom n'est pas un chemin de paquet."""
    if not paquet.startswith("/"):
        return ""
    return paquet.split("/")[1]
