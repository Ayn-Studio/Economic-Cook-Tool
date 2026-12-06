"""Durée de chaque étape : affichée au journal au fil de l'eau, gardée pour le rapport."""
import contextlib
import time

_ETAPES = {}


def reinitialiser():
    _ETAPES.clear()


def toutes():
    """{étape: secondes} dans l'ordre de passage."""
    return dict(_ETAPES)


@contextlib.contextmanager
def etape(nom, afficher=True):
    t0 = time.time()
    try:
        yield
    finally:
        d = time.time() - t0
        _ETAPES[nom] = round(_ETAPES.get(nom, 0) + d, 1)
        if afficher:
            print("  [durée] %s : %s" % (nom, lisible(d)), flush=True)


def lisible(s):
    if s < 90:
        return "%.1f s" % s
    return "%d min %02d s" % (s // 60, round(s) % 60)
