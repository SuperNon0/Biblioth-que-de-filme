"""Cache local des affiches et images.

Quand un titre est ajouté à la bibliothèque, son affiche (et éventuellement
les images d'épisodes) est téléchargée une fois et servie localement ensuite :
affichage rapide et bibliothèque consultable même si TMDB est lent/indispo.

Les fichiers vivent dans ``posters_dir`` (config) et sont servis via la route
``/media/<fichier>``.
"""
import hashlib
import logging
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import db
import reseau

log = logging.getLogger("cinetheque.posters")
# Les affiches se téléchargent derrière : ajouter un titre n'attend plus la sienne.
_FILE = ThreadPoolExecutor(max_workers=3, thread_name_prefix="affiches")


def _dir(app):
    d = Path(app.config["APP_CONFIG"]["posters_dir"])
    d.mkdir(parents=True, exist_ok=True)
    return d


def _nom(url):
    return hashlib.sha1(url.encode()).hexdigest()[:20] + Path(url).suffix


def deja(app, url):
    """Adresse locale d'une image déjà téléchargée, sinon None."""
    return local_url(_nom(url)) if url and (_dir(app) / _nom(url)).exists() else None


def plus_tard(app, url, titre_id):
    """Télécharge l'affiche d'un titre en arrière-plan. En attendant, la carte
    montre celle de TMDB (ou garde l'ancienne)."""
    if not url:
        return
    app = getattr(app, "_get_current_object", lambda: app)()

    def travail():
        try:
            locale = local_url(cache(app, url))
            if locale:
                # affiche_url : seulement si c'est toujours elle, le titre a pu changer.
                db.run("UPDATE titres SET affiche = ? WHERE id = ? AND affiche_url = ? "
                       "AND affiche IS NOT ?", (locale, titre_id, url, locale))
        except Exception as exc:  # noqa: BLE001 - une affiche manquante n'arrête rien
            log.warning("Affiche du titre %s pas enregistrée : %s", titre_id, exc)
        finally:
            db.fermer()
    _FILE.submit(travail)


def cache(app, url):
    """Télécharge une image distante et renvoie son nom de fichier local.

    Renvoie ``None`` en cas d'échec (l'appelant retombe alors sur l'URL TMDB).
    Idempotent : une même URL n'est téléchargée qu'une fois.
    """
    if not url:
        return None
    name = _nom(url)
    dest = _dir(app) / name
    if dest.exists():
        return name
    tmp = None
    try:
        code, data, _ = reseau.lire(url, 10)
        if code != 200 or not data:
            return None
        # Fichier temporaire puis renommage atomique : jamais d'affiche à moitié
        # écrite servie, et plus de verrou global (les téléchargements d'un
        # import de liste passaient l'un après l'autre).
        fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".dl-")
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, dest)
        tmp = None
        return name
    except (OSError, ValueError):
        return None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def local_url(name):
    """URL servie par le site pour une image mise en cache."""
    return f"/media/{name}" if name else None
