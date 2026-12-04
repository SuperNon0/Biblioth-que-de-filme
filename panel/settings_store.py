"""Réglages du site modifiables dans la page Réglages (inscriptibles à l'exécution).

Ordre de lecture d'un réglage (le premier trouvé gagne) :

1. **la base** (table ``app_settings``, clés ``reglage.<nom>``) : ce qui a été
   enregistré depuis la page Réglages ;
2. l'ancien fichier ``<data_dir>/settings.json`` (versions ≤ 29), gardé tel quel
   et recopié dans la base au premier démarrage (rien n'est effacé) ;
3. le ``.env`` (variable du même nom en MAJUSCULES : ``TMDB_API_KEY``,
   ``BOTPANEL_URL``…) ;
4. le ``config.json`` posé à l'installation ;
5. la valeur par défaut ci-dessous.

Seuls ``PASSERELLE_CLE`` et les secrets techniques restent réservés au ``.env``.
"""
import json
import os
import threading
from pathlib import Path

from flask import current_app

import db

_lock = threading.Lock()
PREFIXE = "reglage."

# Clés éditables depuis l'interface et leur valeur par défaut.
EDITABLES = {
    "tmdb_api_key": "",
    "tmdb_language": "fr-FR",
    "tmdb_region": "FR",
    # Fuseau du « jour » (épisodes diffusés, alertes) : appliqué tout de suite.
    "timezone": "Europe/Paris",
    # Notifications Discord via BotPanel (déclenchement par slug).
    "notif_discord_enabled": False,
    "botpanel_url": "",
    "botpanel_slug_episode": "",
    "botpanel_slug_cine": "",
    "botpanel_slug_streaming": "",
    # Plateformes de streaming auxquelles l'utilisateur est abonné (noms TMDB).
    # Sert à mettre en avant « où regarder » sur les fiches (les autres grisées).
    "mes_plateformes": [],
    # Permissions du site (Réglages → Accès) : off | membre | super_admin.
    "cap_account_management": "",
    "cap_profiles": "",
    "cap_site_update": "",
}

# Ces clés sont renvoyées telles quelles à l'interface (pas de secret sensible).
PUBLIC_KEYS = (
    "tmdb_language", "tmdb_region", "timezone",
    "notif_discord_enabled", "botpanel_url", "botpanel_slug_episode",
    "botpanel_slug_cine", "botpanel_slug_streaming", "mes_plateformes",
    "cap_account_management", "cap_profiles", "cap_site_update",
)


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
        if key in EDITABLES and db.get_setting(PREFIXE + key) is None:
            db.set_setting(PREFIXE + key, json.dumps(value, ensure_ascii=False))
            n += 1
    db.set_setting("reglages_migres", "1")
    return n


def source(key):
    """D'où vient la valeur : « réglages », « .env », « config » ou « défaut »."""
    if _lire_base(key)[1] or key in _lire_ancien():
        return "réglages"
    if os.environ.get(key.upper(), "") != "":
        return ".env"
    if key in current_app.config["APP_CONFIG"]:
        return "config"
    return "défaut"


def get(key):
    """Valeur effective : base, ancien fichier, .env, config.json, défaut."""
    valeur, trouve = _lire_base(key)
    if trouve:
        return valeur
    ancien = _lire_ancien()
    if key in ancien:
        return ancien[key]
    env = os.environ.get(key.upper(), "")
    if env != "":
        defaut = EDITABLES.get(key)
        if isinstance(defaut, bool):
            return env.strip().lower() in ("1", "true", "oui", "yes", "on")
        if isinstance(defaut, list):
            return [x.strip() for x in env.split(",") if x.strip()]
        return env
    return current_app.config["APP_CONFIG"].get(key, EDITABLES.get(key))


def all_public():
    """Réglages exposés à l'interface (la clé TMDB est masquée si présente)."""
    data = {"tmdb_configuree": bool(get("tmdb_api_key"))}
    for key in PUBLIC_KEYS:
        data[key] = get(key)
    return data


def update(values):
    with _lock:
        for key, value in values.items():
            if key in EDITABLES and value is not None:
                db.set_setting(PREFIXE + key, json.dumps(value, ensure_ascii=False))
    if "timezone" in values:
        appliquer_fuseau(values["timezone"])


def appliquer_fuseau(fuseau):
    """Change le fuseau du processus (« aujourd'hui » des épisodes et alertes)."""
    import time
    if fuseau:
        os.environ["TZ"] = str(fuseau)
        time.tzset()
