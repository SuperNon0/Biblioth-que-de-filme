"""Réglages du site.

Depuis la v31 (panel de la Passerelle) :

- **TMDB** (``tmdb_api_key``, ``tmdb_language``, ``tmdb_region``, ``timezone``) :
  réglages du kit, section TMDB de Paramètres (``passerelle.py``). Le kit les
  lit dans ses données (``<data_dir>/kit/reglages.json``), sinon dans le ``.env``
  (``TMDB_API_KEY``…), sinon le défaut. Les valeurs d'avant sont reprises une
  fois au démarrage (``passerelle.reprendre_reglages``), sans rien effacer.
- **Mes plateformes** (``mes_plateformes``) : propre à Ciné, en base (table
  ``app_settings``, clé ``reglage.mes_plateformes``).

Les anciennes clés (notifications BotPanel, permissions ``cap_*``) ne servent
plus : elles restent dans la base, rien n'est effacé.

Ordre de lecture d'un réglage propre à Ciné (le premier trouvé gagne) :
la base, l'ancien fichier ``<data_dir>/settings.json`` (versions ≤ 29), le ``.env``
(variable en MAJUSCULES), le ``config.json``, la valeur par défaut.
"""
import json
import os
import re
import threading
import time
from pathlib import Path

from flask import current_app

import db

_lock = threading.Lock()
PREFIXE = "reglage."

# Réglages propres à Ciné, éditables depuis l'interface, et leur valeur par défaut.
EDITABLES = {
    # Plateformes de streaming auxquelles la personne est abonnée (noms TMDB).
    "mes_plateformes": [],
}
# Réglages tenus par le kit (section TMDB) et leur valeur par défaut.
KIT = {
    "tmdb_api_key": "",
    "tmdb_language": "fr-FR",
    "tmdb_region": "FR",
    "timezone": "Europe/Paris",
}
_VALIDES = {
    "tmdb_language": re.compile(r"[a-z]{2}(-[A-Z]{2})?"),
    "tmdb_region": re.compile(r"[A-Z]{2}"),
}

PUBLIC_KEYS = ("tmdb_language", "tmdb_region", "timezone", "mes_plateformes")


def _ancien_fichier():
    return Path(current_app.config["APP_CONFIG"]["data_dir"]) / "settings.json"


_cache = {"cle": None, "data": {}}


def _lire_ancien():
    """Ancien settings.json (lecture seule), gardé en cache tant qu'il ne change pas."""
    path = _ancien_fichier()
    try:
        st = path.stat()
        cle = (str(path), st.st_mtime_ns, st.st_size, st.st_ino)
        if cle != _cache["cle"]:
            with open(path, encoding="utf-8") as handle:
                _cache.update(data=json.load(handle), cle=cle)
    except (OSError, ValueError):
        return {}
    return dict(_cache["data"])


def _lire_base(key):
    brut = db.get_setting(PREFIXE + key)
    if brut is None:
        return None, False
    try:
        return json.loads(brut), True
    except ValueError:
        return brut, True


def migrer_ancien_fichier():
    """Recopie une fois settings.json dans la base (le fichier est gardé)."""
    if db.get_setting("reglages_migres"):
        return 0
    n = 0
    for key, value in _lire_ancien().items():
        if (key in EDITABLES or key in KIT) and db.get_setting(PREFIXE + key) is None:
            db.set_setting(PREFIXE + key, json.dumps(value, ensure_ascii=False))
            n += 1
    db.set_setting("reglages_migres", "1")
    return n


def ancienne_valeur(key):
    """Valeur d'avant le kit : base, ancien fichier, .env, config.json (None sinon)."""
    valeur, trouve = _lire_base(key)
    if trouve:
        return valeur
    ancien = _lire_ancien()
    if key in ancien:
        return ancien[key]
    env = os.environ.get(key.upper(), "")
    if env != "":
        return env
    return current_app.config["APP_CONFIG"].get(key)


def _kit():
    import passerelle
    return passerelle.kit


def get(key):
    """Valeur effective d'un réglage."""
    if key in KIT:
        k = _kit()
        valeur = k.reglage(key) if k is not None else ancienne_valeur(key)
        valeur = str(valeur or "").strip()
        if key == "tmdb_region":
            valeur = valeur.upper()
        motif = _VALIDES.get(key)
        if (key != "tmdb_api_key" and not valeur) or (motif and not motif.fullmatch(valeur)) \
                or (key == "timezone" and not fuseau_valide(valeur)):
            return KIT[key]
        return valeur
    valeur, trouve = _lire_base(key)
    if trouve:
        return valeur
    ancien = _lire_ancien()
    if key in ancien:
        return ancien[key]
    env = os.environ.get(key.upper(), "")
    if env != "":
        defaut = EDITABLES.get(key)
        if isinstance(defaut, list):
            return [x.strip() for x in env.split(",") if x.strip()]
        return env
    return current_app.config["APP_CONFIG"].get(key, EDITABLES.get(key))


def all_public():
    """Réglages exposés à l'interface (la clé TMDB n'y est jamais)."""
    data = {"tmdb_configuree": bool(get("tmdb_api_key"))}
    for key in PUBLIC_KEYS:
        data[key] = get(key)
    return data


def update(values):
    with _lock:
        for key, value in values.items():
            if key in EDITABLES and value is not None:
                db.set_setting(PREFIXE + key, json.dumps(value, ensure_ascii=False))


def fuseau_valide(nom):
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(nom)
        return True
    except Exception:  # noqa: BLE001 - nom inconnu, ou base des fuseaux absente
        return False


_fuseau_actuel = {"nom": None}


def appliquer_fuseau(fuseau):
    """Change le fuseau du processus (« aujourd'hui » des épisodes et alertes)."""
    if fuseau and fuseau != _fuseau_actuel["nom"]:
        os.environ["TZ"] = str(fuseau)
        time.tzset()
        _fuseau_actuel["nom"] = fuseau


def suivre_fuseau():
    """Applique le fuseau s'il a changé dans Paramètres (appelé à chaque requête)."""
    try:
        appliquer_fuseau(get("timezone"))
    except Exception:  # noqa: BLE001 - un réglage illisible ne bloque jamais une page
        pass
