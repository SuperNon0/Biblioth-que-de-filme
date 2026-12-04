#!/usr/bin/env python3
"""cinéthèque — bibliothèque personnelle de films et séries.

Point d'entrée de l'application Flask. Assemble la configuration, la base de
données SQLite et les blueprints (pages, bibliothèque, fiches, découverte,
listes, alertes, statistiques, paramètres).

Le site est publié derrière la passerelle Authentik de super-nono.cc :
l'identité vient de ``passerelle_auth.py`` (kit de la passerelle, copié tel
quel), jamais d'une page de connexion. Voir docs/passerelle.md.

Lancement :
    PANEL_CONFIG=/etc/cinetheque/config.json python3 app.py
Les secrets de la passerelle sont lus dans /etc/cinetheque/.env (voir
.env.example). En développement, sans config déployée, l'app tourne avec des
valeurs par défaut et une base locale dans ./.data/ (PASSERELLE_CLE vide +
PASSERELLE_DEV_EMAIL pour être reconnu).
"""
import hashlib
import mimetypes
import os
import time
from pathlib import Path

from flask import Flask, jsonify, request, url_for

import config as config_module

config_module.charger_env()  # avant passerelle_auth : il lit os.environ

import auth  # noqa: E402
import db  # noqa: E402
import passerelle_auth as pa  # noqa: E402
import permissions  # noqa: E402
import settings_store  # noqa: E402


# Polices servies en fichiers : type correct même sans /etc/mime.types complet.
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("application/manifest+json", ".webmanifest")

# Chemins ouverts au public dans le hub, appelés par des machines (Claude, scripts) :
# pas d'en-tête anti-CSRF possible, ils vérifient eux-mêmes un jeton.
_SANS_CSRF_EXACT = ("/api/mcp", "/api/mcp/oauth/inscription", "/api/mcp/oauth/jeton")


def empreintes(dossier):
    """Empreinte du CONTENU de chaque fichier statique (pas du commit git : il
    n'y a pas toujours de .git), calculée une fois au démarrage."""
    out = {}
    racine = Path(dossier)
    for f in sorted(racine.rglob("*")):
        if f.is_file():
            out[f.relative_to(racine).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()[:10]
    return out


def create_app():
    cfg = config_module.load()
    app = Flask(__name__)
    app.secret_key = cfg["secret_key"]
    app.config.update(
        APP_CONFIG=cfg,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_HTTPONLY=True,
        JSON_AS_ASCII=False,
        # Garde-fou sur la taille des envois (import d'une sauvegarde JSON).
        MAX_CONTENT_LENGTH=64 * 1024 * 1024,
    )

    # Sauvegarde datée de la base AVANT toute migration (une par version du site).
    from routes.settings import numero_version_dossier
    sauvegarde = db.sauvegarde_datee(cfg["db_file"], numero_version_dossier(cfg))
    if sauvegarde:
        app.logger.warning("Base sauvegardée avant migration : %s", sauvegarde)
    db.init(cfg["db_file"])
    # Amorce le super-admin de base (installation neuve) + cloisonne le contenu
    # existant (idempotent, aucune donnée supprimée). Plus de mot de passe.
    with app.app_context():
        db.bootstrap_accounts(superadmin_email=cfg.get("superadmin_email") or "")
        settings_store.migrer_ancien_fichier()
        # Fuseau du site (« aujourd'hui » des épisodes diffusés, des alertes…) :
        # un LXC tourne souvent en UTC, soit la veille entre minuit et 2 h à Paris.
        settings_store.appliquer_fuseau(settings_store.get("timezone"))

    # Mises à jour visibles tout de suite : ?v=<empreinte du contenu>, calculée
    # au démarrage. Cache long seulement pour la bonne empreinte (voir _headers).
    app.config["EMPREINTES"] = empreintes(app.static_folder)
    app.config["EMPREINTE_SITE"] = hashlib.sha256(
        "".join(f"{k}:{v}" for k, v in app.config["EMPREINTES"].items()).encode()).hexdigest()[:10]

    @app.template_global()
    def asset(filename):
        v = app.config["EMPREINTES"].get(filename, app.config["EMPREINTE_SITE"])
        return url_for("static", filename=filename) + f"?v={v}"

    @app.template_global()
    def empreinte_site():
        return app.config["EMPREINTE_SITE"]

    # Anti-CSRF : un formulaire posté depuis un autre site n'est pas accepté.
    # Les navigateurs signalent l'origine d'une requête (Sec-Fetch-Site) ; ceux
    # qui ne le font pas doivent poser un en-tête que seul notre propre JS
    # envoie (un formulaire ne le peut pas, un autre site pas sans CORS).
    # Exceptions : les adresses du MCP appelées par Claude ou une machine, qui
    # vérifient elles-mêmes un jeton (aucune identité de navigateur dessus).
    @app.before_request
    def _anti_csrf():
        if request.method in ("GET", "HEAD", "OPTIONS") or request.path.startswith("/mcp") \
                or request.path in _SANS_CSRF_EXACT:
            return None
        site = request.headers.get("Sec-Fetch-Site")
        if site in ("cross-site", "same-site"):
            return jsonify(error="Requête venue d'un autre site refusée."), 403
        if site is None and request.path.startswith("/api/") \
                and request.headers.get("X-Cinetheque") != "1":
            return jsonify(error="Requête refusée (en-tête X-Cinetheque manquant)."), 403
        return None

    # Filet de sécurité : jamais de transaction (donc de verrou d'écriture)
    # laissée ouverte par une requête en erreur sur la connexion du thread.
    @app.teardown_request
    def _db_cleanup(_exc):
        db.rollback_open()

    # Contexte partagé des templates : état TMDB, bandeau d'impersonation,
    # helper de permissions `can(...)`, rôle courant.
    @app.context_processor
    def _inject():
        imp = None
        if auth.impersonation_active():
            c = auth.current_compte()
            imp = {"email": (c["email"] if c and c["email"] else "ce membre")}
        from routes import prefs
        # Compte réel (l'impersonateur pendant un « voir en tant que ») : son
        # e-mail s'affiche au pied du menu de gauche.
        reel = auth.compte_reel()
        u = auth.utilisateur()
        return {"tmdb_ok": bool(settings_store.get("tmdb_api_key")),
                "impersonation": imp,
                "can": permissions.has_capability,
                "is_super_admin": auth.is_super_admin(),
                "moi": (reel["email"] or "") if reel else "",
                # Nom et e-mail tels qu'Authentik les donne (Réglages → Mon compte).
                "passerelle": {"nom": u.nom if u else "", "email": u.email if u else "",
                               "admin": bool(u and u.admin),
                               "groupes": u.groupes if u else []},
                "lien_deconnexion": pa.LIEN_DECONNEXION,
                "lien_mon_compte": os.environ.get("PASSERELLE_LIEN_COMPTE",
                                                  "https://auth.super-nono.cc/if/user/"),
                "adresse_site": os.environ.get("PASSERELLE_URL_SITE", "").rstrip("/"),
                # Accent et thème posés sur <html> dès le rendu (pas de flash).
                "prefs": prefs.lire(auth.compte_courant_id())}

    _register_blueprints(app)

    # Connecteur Claude : guichet OAuth du kit de la passerelle (fiches,
    # inscription, « Autoriser ? », jeton, « Déconnecter Claude »).
    pa.brancher_mcp(app, nom="cinéthèque")

    def _compte_permis(email):
        # Vérifié à chaque appel MCP : un compte bloqué ou refusé coupe Claude.
        c = db.q1("SELECT etat FROM comptes WHERE email = ?", ((email or "").lower(),))
        return c is None or c["etat"] == "actif"
    pa.regle_mcp = _compte_permis

    # Cache : API jamais ; fichiers statiques en cache long SEULEMENT avec la
    # bonne empreinte (?v=…), sinon « no-cache » (le navigateur revérifie et
    # ne garde jamais un vieux JS après une mise à jour). Pages : no-cache.
    @app.after_request
    def _headers(resp):
        if resp.mimetype == "application/json":
            resp.headers["Cache-Control"] = "no-store"
        elif request.path.startswith("/static/"):
            nom = request.path[len("/static/"):]
            bonne = app.config["EMPREINTES"].get(nom)
            # Polices : versionnées à la main dans fonts.css (?v=1), contenu figé.
            police = nom.startswith("fonts/") and request.args.get("v")
            if resp.status_code == 200 and (police or (bonne and request.args.get("v") == bonne)):
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                resp.headers["Cache-Control"] = "no-cache"
        elif resp.mimetype == "text/html":
            resp.headers.setdefault("Cache-Control", "no-cache")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return resp

    # Planificateur de notifications (nouveaux épisodes, sorties) en arrière-plan.
    from services import scheduler
    scheduler.start(app)

    return app


def _register_blueprints(app):
    from routes import (accounts_routes, alerts, auth_routes, discover, library,
                        lists, mcp, pages, people, prefs, settings, stats, titles)
    for module in (pages, auth_routes, accounts_routes, library, titles,
                   discover, lists, alerts, people, stats, settings, prefs, mcp):
        app.register_blueprint(module.bp)


app = create_app()

if __name__ == "__main__":
    cfg = app.config["APP_CONFIG"]
    host, port = cfg.get("bind", "0.0.0.0"), int(cfg.get("panel_port", 8080))
    try:
        # Serveur de production (paquet apt python3-waitress) quand il est là ;
        # sinon serveur de développement de Flask, comme avant.
        from waitress import serve
    except ImportError:
        app.run(host=host, port=port, threaded=True)
    else:
        serve(app, host=host, port=port, threads=16, ident="cinetheque")
