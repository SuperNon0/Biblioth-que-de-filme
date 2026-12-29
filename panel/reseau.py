"""Lecture d'adresses extérieures (TMDB et ses images), connexion gardée ouverte.

Ouvrir une connexion sécurisée prend trois allers-retours : c'était plus long que
la réponse elle-même, et refait à chaque appel (vingt pour l'accueil, un par
affiche). Ici, chaque fil d'exécution garde sa connexion et la reprend à l'appel
suivant. Les textes voyagent compressés. Bibliothèque standard seulement.
"""
import gzip
import http.client
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
import zlib

_fil = threading.local()
_SSL = ssl.create_default_context()


class Panne(OSError):
    """L'adresse n'a pas répondu (réseau coupé, délai dépassé, réponse abîmée)."""


def lire(url, timeout=10, accepte="*/*"):
    """GET ``url`` → (code, corps, en-têtes). Lève ``Panne`` si rien ne revient."""
    entetes = {"Accept": accepte, "Accept-Encoding": "gzip", "User-Agent": "cinetheque"}
    u = urllib.parse.urlsplit(url)
    try:
        if urllib.request.getproxies().get(u.scheme) and not urllib.request.proxy_bypass(u.hostname or ""):
            return _par_proxy(url, timeout, entetes)
        return _direct(u, timeout, entetes)
    except (OSError, http.client.HTTPException, EOFError, ValueError, zlib.error) as exc:
        raise Panne(str(exc) or type(exc).__name__) from exc


def _par_proxy(url, timeout, entetes):
    """Derrière un proxy, urllib sait déjà faire (sans garder la connexion)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=entetes), timeout=timeout) as r:
            return r.status, _corps(r), r.headers
    except urllib.error.HTTPError as exc:
        return exc.code, b"", exc.headers


def _direct(u, timeout, entetes):
    ouvertes = _fil.__dict__.setdefault("ouvertes", {})
    hote = (u.scheme, u.netloc)
    while True:
        conn = ouvertes.pop(hote, None)
        reprise = conn is not None
        if not reprise:
            conn = (http.client.HTTPSConnection(u.netloc, timeout=timeout, context=_SSL)
                    if u.scheme == "https" else http.client.HTTPConnection(u.netloc, timeout=timeout))
        try:
            if conn.sock:
                conn.sock.settimeout(timeout)
            conn.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""), headers=entetes)
            r = conn.getresponse()
            corps = _corps(r)
        except (OSError, http.client.HTTPException) as exc:
            conn.close()
            if reprise and not isinstance(exc, TimeoutError):
                continue      # refermée par l'autre côté entre-temps : une neuve, tout de suite
            raise
        except BaseException:
            conn.close()
            raise
        if r.will_close:
            conn.close()
        else:
            ouvertes[hote] = conn
        return r.status, corps, r.headers


def _corps(r):
    brut = r.read()
    return gzip.decompress(brut) if r.headers.get("Content-Encoding") == "gzip" else brut
