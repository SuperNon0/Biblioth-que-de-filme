#!/usr/bin/env python3
"""Ciné — bibliothèque personnelle de films et séries.

Point d'entrée de l'application Flask. Assemble la configuration, la base de
données SQLite, le **kit de la Passerelle** et les blueprints (pages,
bibliothèque, fiches, découverte, listes, alertes, statistiques, réglages).

Ciné fait partie du panel de la Passerelle (https://super-nono.cc) :
- l'identité vient UNIQUEMENT du kit (``passerelle_kit/``, copié tel quel),
  jamais d'une page de connexion ;
- le kit apporte les adresses communes : ``/parametres`` (dessin commun),
  ``/commun/v1/…``, ``/api/commun/…``, ``/sante``, ``/statut``, le manifeste,
  les icônes, ``/sw.js``, ``/api/mcp`` et son guichet OAuth ;
- l'agent du panel met à jour, sauvegarde et redémarre le site.
Voir ``passerelle.py`` (ce que Ciné déclare au kit) et CLAUDE.md.

Lancement :
    PANEL_CONFIG=/etc/cinetheque/config.json python3 app.py
Les secrets sont lus dans /etc/cinetheque/.env (voir .env.example). En
développement, sans config déployée, l'app tourne avec une base locale dans
./.data/ (PASSERELLE_CLE vide + PASSERELLE_DEV_EMAIL pour être reconnu).
"""
import gzip
import hashlib
import mimetypes
import os
import sys
from pathlib import Path

from flask import Flask, jsonify, request, url_for

# Le kit de la Passerelle vit dans panel/passerelle_kit/ (copié tel quel, jamais modifié).
_KIT = Path(__file__).resolve().parent / "passerelle_kit"
if str(_KIT) not in sys.path:
    sys.path.insert(0, str(_KIT))

import config as config_module  # noqa: E402

config_module.charger_env()  # avant passerelle_auth : il lit os.environ

import auth  # noqa: E402
import db  # noqa: E402
import passerelle  # noqa: E402
import settings_store  # noqa: E402


# Polices servies en fichiers : type correct même sans /etc/mime.types complet.
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("application/manifest+json", ".webmanifest")

# Adresses du guichet de Claude appelées par Claude lui-même (pas de navigateur,
# donc ni Sec-Fetch-Site ni X-Cinetheque) : elles vérifient elles-mêmes un jeton.
# /api/mcp/oauth/autoriser n'y est pas : c'est le formulaire « Autoriser » de la
# personne, posté depuis la même origine (garde normale).
_SANS_CSRF_EXACT = ("/api/mcp", "/api/mcp/oauth/inscription", "/api/mcp/oauth/jeton")


# Réponses en texte (pages, JSON, CSS, JS, icônes) : envoyées compressées, soit
# quatre à six fois moins à faire partir du serveur. Images et polices le sont déjà.
_COMPRESSIBLES = ("text/", "application/json", "application/javascript",
                  "application/manifest+json", "image/svg+xml")
_COMPRESSER_DES = 1024          # octets : en dessous, rien à gagner
_COMPRESSES_MAX = 80            # fichiers gardés compressés en mémoire
_compresses = {}


def compresser(resp):
    """Compresse une réponse en gzip quand le navigateur l'accepte.

    Les fichiers (CSS, JS…) sont gardés compressés en mémoire, repérés par leur
    ETag ; le reste est compressé à la volée. L'ETag devient « faible » : le
    contenu est le même, pas les octets envoyés."""
    if resp.status_code != 200 or resp.headers.get("Content-Encoding") \
            or not (resp.mimetype or "").startswith(_COMPRESSIBLES) \
            or (resp.is_streamed and not resp.direct_passthrough):
        return resp
    resp.vary.add("Accept-Encoding")
    if request.accept_encodings.quality("gzip") <= 0 or "Range" in request.headers \
            or (resp.content_length or _COMPRESSER_DES) < _COMPRESSER_DES:
        return resp
    fichier = resp.direct_passthrough
    etag = resp.get_etag()[0]
    cle = (request.path, etag) if fichier and etag else None
    corps = _compresses.get(cle) if cle else None
    if corps is None:
        resp.direct_passthrough = False
        brut = resp.get_data()
        if len(brut) < _COMPRESSER_DES:
            return resp
        corps = gzip.compress(brut, 9 if cle else 5, mtime=0)
        if cle:
            while len(_compresses) >= _COMPRESSES_MAX:
                _compresses.pop(next(iter(_compresses)), None)
            _compresses[cle] = corps
    else:
        resp.close()                 # le fichier ouvert par send_file ne sert pas
        resp.direct_passthrough = False
    resp.set_data(corps)
    resp.headers["Content-Encoding"] = "gzip"
    if etag:
        resp.set_etag(etag, weak=True)
    return resp


def empreintes(dossier):
    """Empreinte du CONTENU de chaque fichier statique, calculée une fois au démarrage."""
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
        # Garde-fou sur la taille des envois (import d'un export JSON).
        MAX_CONTENT_LENGTH=64 * 1024 * 1024,
    )

    # Sauvegarde datée de la base AVANT toute migration (une par version du site).
    sauvegarde = db.sauvegarde_datee(cfg["db_file"], passerelle.version_fichier())
    if sauvegarde:
        app.logger.warning("Base sauvegardée avant migration : %s", sauvegarde)
    db.init(cfg["db_file"])
    with app.app_context():
        # Cloisonne le contenu existant (idempotent, aucune donnée supprimée).
        db.bootstrap_accounts(superadmin_email=cfg.get("superadmin_email") or "")
        settings_store.migrer_ancien_fichier()

    # Le kit de la Passerelle : identité, adresses communes, Paramètres,
    # notifications, Claude (MCP), Mes données. AVANT les blueprints : ses
    # adresses passent alors avant toute ancienne route du même nom.
    kit = passerelle.creer(app, cfg)
    auth.brancher(kit)
    with app.app_context():
        passerelle.reprendre_reglages()   # valeurs d'avant le kit, reprises une fois
        settings_store.appliquer_fuseau(settings_store.get("timezone"))

    # Mises à jour visibles tout de suite : ?v=<empreinte du contenu>.
    app.config["EMPREINTES"] = empreintes(app.static_folder)
    app.config["EMPREINTE_SITE"] = hashlib.sha256(
        "".join(f"{k}:{v}" for k, v in app.config["EMPREINTES"].items()).encode()).hexdigest()[:10]

    @app.template_global()
    def asset(filename):
        v = app.config["EMPREINTES"].get(filename, app.config["EMPREINTE_SITE"])
        return url_for("static", filename=filename) + f"?v={v}"

    # Anti-CSRF : un formulaire posté depuis un autre site n'est pas accepté.
    # Les navigateurs signalent l'origine d'une requête (Sec-Fetch-Site) ; ceux
    # qui ne le font pas doivent poser un en-tête que seul notre propre JS
    # envoie (X-Cinetheque, ou X-Site pour l'interface commune) : un formulaire
    # ne le peut pas, un autre site pas sans CORS.
    # Passent aussi :
    # - les appels du hub (Authorization: Bearer …, jeton vérifié par le kit) :
    #   un formulaire d'un autre site ne peut pas poser cet en-tête non plus ;
    # - le guichet de Claude (/api/mcp, inscription, jeton, /.well-known/…).
    @app.before_request
    def _anti_csrf():
        if request.method in ("GET", "HEAD", "OPTIONS") or request.path in _SANS_CSRF_EXACT \
                or request.path.startswith("/.well-known/"):
            return None
        if request.headers.get("Authorization", "").startswith("Bearer "):
            return None
        site = request.headers.get("Sec-Fetch-Site")
        if site in ("cross-site", "same-site"):
            return jsonify(ok=False, error="Requête venue d'un autre site refusée.",
                           erreur="Requête venue d'un autre site refusée."), 403
        if site is None and request.path.startswith("/api/") \
                and "1" not in (request.headers.get("X-Cinetheque"), request.headers.get("X-Site")):
            return jsonify(ok=False, error="Requête refusée (en-tête X-Cinetheque manquant).",
                           erreur="Requête refusée (en-tête X-Cinetheque manquant)."), 403
        return None

    # Le fuseau horaire se change dans Paramètres → TMDB (réglage du kit) : on
    # l'applique dès qu'il change, sans attendre un redémarrage.
    @app.before_request
    def _fuseau():
        settings_store.suivre_fuseau()

    # Filet de sécurité : jamais de transaction (donc de verrou d'écriture)
    # laissée ouverte par une requête en erreur sur la connexion du thread.
    @app.teardown_request
    def _db_cleanup(_exc):
        db.rollback_open()

    # Contexte partagé des templates : état TMDB, bandeau « voir en tant que »,
    # rôle courant, préférences d'affichage propres à Ciné.
    @app.context_processor
    def _inject():
        imp = None
        if auth.impersonation_active():
            c = auth.current_compte()
            imp = {"email": (c["email"] if c and c["email"] else "cette personne")}
        from routes import prefs
        reel = auth.compte_reel()
        return {"tmdb_ok": bool(settings_store.get("tmdb_api_key")),
                "impersonation": imp,
                "is_super_admin": auth.is_super_admin(),
                "moi": (reel["email"] or "") if reel else "",
                "kit": kit,
                "prefs": prefs.lire(auth.compte_courant_id())}

    _register_blueprints(app)

    # Cache : API jamais ; fichiers statiques en cache long SEULEMENT avec la
    # bonne empreinte (?v=…), sinon « no-cache ». Pages : no-cache.
    @app.after_request
    def _headers(resp):
        if resp.mimetype == "application/json":
            resp.headers["Cache-Control"] = "no-store"
        elif request.path.startswith("/static/"):
            nom = request.path[len("/static/"):]
            bonne = app.config["EMPREINTES"].get(nom)
            if resp.status_code == 200 and bonne and request.args.get("v") == bonne:
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                resp.headers["Cache-Control"] = "no-cache"
        elif resp.mimetype == "text/html":
            resp.headers.setdefault("Cache-Control", "no-cache")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return compresser(resp)

    # Planificateur de notifications (nouveaux épisodes, sorties) en arrière-plan.
    if os.environ.get("CINE_SANS_PLANIFICATEUR") != "1":
        from services import scheduler
        scheduler.start(app)

    return app


def _register_blueprints(app):
    from routes import (accounts_routes, alerts, discover, library, lists, pages,
                        people, prefs, propositions, settings, stats, titles)
    for module in (pages, accounts_routes, library, titles, discover, propositions, lists,
                   alerts, people, stats, settings, prefs):
        app.register_blueprint(module.bp)


app = create_app()

if __name__ == "__main__":
    cfg = app.config["APP_CONFIG"]
    host, port = cfg.get("bind", "0.0.0.0"), int(cfg.get("panel_port", 8080))
    try:
        # Serveur de production (paquet apt python3-waitress) quand il est là ;
        # sinon serveur de développement de Flask.
        from waitress import serve
    except ImportError:
        app.run(host=host, port=port, threaded=True)
    else:
        serve(app, host=host, port=port, threads=16, ident="cinetheque")
