"""Réponses gardées tant que rien n'a changé dans la base.

La bibliothèque entière est relue à chaque ouverture de la page, presque toujours
pour redonner exactement la même chose. Une vue décorée par ``lecture`` renvoie
un dictionnaire ; sa réponse est gardée (déjà compressée) jusqu'à la prochaine
écriture en base (``db.version()``) ou jusqu'à minuit (« diffusé », « de côté »
dépendent du jour).

Chaque réponse porte sa signature, ``sig``. L'interface, qui garde la dernière
sur l'appareil, la redonne avec ``?si=<sig>`` : si rien n'a bougé, la réponse
tient en une ligne (``{"pareil": true}``) au lieu de 180 Ko.
"""
import gzip
import hashlib
import os
import threading
from collections import OrderedDict
from datetime import date
from functools import wraps

from flask import current_app, request

import auth
import db

_MAX = 40                     # réponses gardées, tous comptes confondus
_gardees = OrderedDict()
_verrou = threading.Lock()


def _etat():
    return db.version(), date.today().isoformat(), os.environ.get("TZ")


def lecture(vue):
    """Décore une vue GET qui ne lit que la base et renvoie un dictionnaire."""
    @wraps(vue)
    def rendre(*args, **kwargs):
        demande = tuple(sorted((k, v) for k, v in request.args.items() if k != "si"))
        cle = (request.path, demande, auth.compte_courant_id())
        etat = _etat()        # lu AVANT le calcul : une écriture pendant celui-ci le périme
        with _verrou:
            garde = _gardees.get(cle)
        if not garde or garde[0] != etat:
            donnees = vue(*args, **kwargs)
            if not isinstance(donnees, dict):
                return donnees                       # une erreur : rien à garder
            corps = current_app.json.dumps(donnees).encode()
            sig = hashlib.blake2b(corps, digest_size=9).hexdigest()
            corps = b'{"sig":"%s"%s' % (sig.encode(), b"," + corps[1:] if len(donnees) else b"}")
            garde = (etat, sig, corps, gzip.compress(corps, 6, mtime=0))
            with _verrou:
                _gardees[cle] = garde
                _gardees.move_to_end(cle)
                while len(_gardees) > _MAX:
                    _gardees.popitem(last=False)
        _, sig, corps, compresse = garde
        if request.args.get("si") == sig:
            return {"pareil": True, "sig": sig}
        rep = current_app.response_class(corps, mimetype="application/json")
        if request.accept_encodings.quality("gzip") > 0 and len(corps) > 1024:
            rep.set_data(compresse)
            rep.headers["Content-Encoding"] = "gzip"
        rep.vary.add("Accept-Encoding")
        return rep
    return rendre
