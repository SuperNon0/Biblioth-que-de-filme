"""Chargement de la configuration de cinéthèque.

La config est lue depuis le fichier JSON pointé par la variable
d'environnement ``PANEL_CONFIG`` (défaut ``/etc/cinetheque/config.json``).
Elle contient la clé de session et les chemins/ports. Elle n'est jamais
committée. Un fichier d'exemple (``config.example.json``) documente les champs.

Les secrets de la passerelle (``PASSERELLE_CLE``, ``SERVICE_JETONS``…) sont dans
un fichier ``.env`` (``/etc/cinetheque/.env`` en production, voir
``.env.example``), lu au démarrage par ``charger_env()``. Les réglages du site
(clé TMDB, langue, pays, fuseau, notifications…) se changent dans la page
Réglages : ce qui y est enregistré passe avant le ``.env`` et le config.json.
"""
import json
import os
from pathlib import Path

DEFAULTS = {
    "bind": "0.0.0.0",
    "panel_port": 8080,
    "data_dir": "/opt/cinetheque/data",
    "db_file": "/opt/cinetheque/data/library.db",
    "posters_dir": "/opt/cinetheque/data/posters",
    "source_dir": "/opt/cinetheque-src",
    "panel_service_name": "cinetheque-panel",
    "tmdb_api_key": "",
    "tmdb_language": "fr-FR",
    "tmdb_region": "FR",
    "timezone": "Europe/Paris",      # fuseau du « jour » (épisodes diffusés, alertes)
    # --- Comptes (passerelle Authentik) -----------------------------------------
    "superadmin_email": "",          # installation neuve : e-mail du premier super-admin
    # Permissions par site — preset « perso » (données cloisonnées). Niveaux :
    # "off" | "membre" | "super_admin". Modifiables dans Réglages → Accès.
    "cap_account_management": "off",       # site perso : e-mail inconnu → compte auto actif
    "cap_profiles": "super_admin",         # « voir en tant que » (impersonation)
    "cap_site_update": "super_admin",      # bouton « Mettre à jour le site »
}

# Surcharges possibles par variable d'environnement (systemd `Environment=` ou
# shell), pratiques sans toucher au config.json. clé_config -> VAR_ENV.
_ENV_OVERRIDES = {
    "superadmin_email": "SUPERADMIN_EMAIL",
    "cap_account_management": "CAP_ACCOUNT_MANAGEMENT",
    "cap_profiles": "CAP_PROFILES",
    "cap_site_update": "CAP_SITE_UPDATE",
}


def charger_env():
    """Lit le fichier .env (``KEY=valeur`` par ligne) dans ``os.environ``.

    Ordre : ``$CINETHEQUE_ENV``, puis ``/etc/cinetheque/.env``, puis ``.env`` à la
    racine du dépôt (développement). Une variable déjà présente dans
    l'environnement n'est pas remplacée. Pour une clé écrite deux fois, la
    dernière ligne gagne (un « PASSERELLE_CLE= » collé deux fois sur la même
    ligne est réparé par passerelle_auth.py). Renvoie le chemin lu, ou None.
    """
    candidats = [os.environ.get("CINETHEQUE_ENV"), "/etc/cinetheque/.env",
                 str(Path(__file__).resolve().parent.parent / ".env")]
    for chemin in filter(None, candidats):
        try:
            lignes = Path(chemin).read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        lu = {}
        for ligne in lignes:
            ligne = ligne.strip()
            if not ligne or ligne.startswith("#") or "=" not in ligne:
                continue
            cle, _, valeur = ligne.partition("=")
            cle = cle.strip().removeprefix("export ").strip()
            valeur = valeur.strip()
            if len(valeur) >= 2 and valeur[0] == valeur[-1] and valeur[0] in "\"'":
                valeur = valeur[1:-1]
            if cle:
                lu[cle] = valeur
        for cle, valeur in lu.items():
            os.environ.setdefault(cle, valeur)
        return chemin
    return None


class Config(dict):
    """Config = dict fusionné avec les valeurs par défaut, accès par attribut."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


def load():
    path = os.environ.get("PANEL_CONFIG", "/etc/cinetheque/config.json")
    data = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as handle:
            data.update(json.load(handle))
    except FileNotFoundError:
        # Mode dev sans config déployée : on tourne avec les valeurs par défaut
        # et une clé de session éphémère. Suffisant pour lancer en local.
        data.setdefault("secret_key", os.urandom(24).hex())
        for key in ("db_file", "posters_dir", "data_dir"):
            data[key] = str(Path("./.data") / Path(data[key]).name) \
                if key != "posters_dir" else "./.data/posters"
    if "secret_key" not in data:
        data["secret_key"] = os.urandom(24).hex()
    # Surcharges par variables d'environnement (prioritaires sur le JSON).
    for key, env in _ENV_OVERRIDES.items():
        if env in os.environ:
            data[key] = os.environ[env]
    # Compteur « Déconnecter Claude » du MCP : dans le dossier de données
    # (sauvegardé), pas dans le code remplacé à chaque mise à jour.
    os.environ.setdefault("PASSERELLE_MCP_FICHIER",
                          str(Path(data["data_dir"]) / "mcp-oauth.json"))
    return Config(data)
