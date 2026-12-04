"""Pages HTML, fichiers de l'appli (manifeste, icônes, service worker) et médias.

Les adresses de l'appli sur l'écran d'accueil sont celles que la passerelle
laisse toujours passer sans connexion (un téléphone les lit sans cookie, voir
SKIP_APPLI dans le hub) : ``/manifest.webmanifest``, ``/apple-touch-icon*.png``,
``/favicon*``, ``/icones/*.png``. Ne pas les déplacer : sinon le raccourci prend
l'icône de la page de connexion. Elles ne lisent aucune identité.
"""
import json
import os
from pathlib import Path

from flask import (Blueprint, abort, current_app, jsonify, redirect, render_template,
                   request, send_from_directory, session, url_for)

import auth
import passerelle_auth as pa
import settings_store
from context import cfg

bp = Blueprint("pages", __name__)


@bp.get("/")
@auth.login_required
def index():
    # Première installation : si la clé TMDB n'est pas encore configurée, on
    # dirige vers l'accueil de configuration (sauf si l'admin a choisi « plus tard »).
    if not settings_store.get("tmdb_api_key") and not session.get("onboarding_skip"):
        return redirect(url_for("pages.bienvenue"))
    return render_template("index.html")


@bp.get("/bienvenue")
@auth.login_required
def bienvenue():
    """Fiche d'aide de première installation : créer et saisir la clé TMDB."""
    if request.args.get("skip"):
        session["onboarding_skip"] = True
        return redirect(url_for("pages.index"))
    return render_template("bienvenue.html")


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    """« Se déconnecter » : de tous les sites, par la passerelle."""
    session.clear()
    return redirect(pa.LIEN_DECONNEXION)


@bp.get("/sante")
def sante():
    """Surveillance et verifier-site.sh : répond « ok » sans connexion, sans rien lire."""
    resp = current_app.response_class("ok", mimetype="text/plain")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/sw.js")
def service_worker():
    """Sert le service worker à la racine (portée « / » pour la PWA).

    Le nom de sa copie locale suit la version du site et l'empreinte du
    contenu des fichiers (« cinetheque-30.0-3fa2c1d8e0 ») : à chaque mise à
    jour, l'ancienne copie est effacée toute seule."""
    from routes.settings import numero_version
    chemin = Path(current_app.static_folder) / "sw.js"
    version = f"{numero_version() or '0'}-{current_app.config['EMPREINTE_SITE']}"
    resp = current_app.response_class(
        chemin.read_text(encoding="utf-8").replace("__VERSION__", version),
        mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


def _accent(valeur):
    from routes.prefs import ACCENTS
    return valeur if valeur in ACCENTS else "lavande"


def _icone(nom):
    """Sert un fichier de static/icones/ sans connexion, avec un cache court."""
    dossier = Path(current_app.static_folder) / "icones"
    if not (dossier / nom).is_file():
        abort(404)
    resp = send_from_directory(dossier, nom)
    resp.headers["Cache-Control"] = "public, max-age=86400" if request.args.get("v") \
        else "no-cache"
    return resp


@bp.get("/manifest.webmanifest")
def manifest():
    """Manifeste de l'app (Android, ordinateur) aux couleurs de l'accent.

    L'accent arrive dans l'adresse (``?a=lavande``), posée par la page : pas
    besoin de session, la requête du manifeste part sans cookie."""
    a = _accent(request.args.get("a", ""))
    v = current_app.config["EMPREINTE_SITE"]
    icone = lambda nom, t, but: {"src": f"/icones/{nom}.png?v={v}",  # noqa: E731
                                 "sizes": f"{t}x{t}", "type": "image/png", "purpose": but}
    corps = {
        "id": "/", "name": "cinéthèque", "short_name": "cinéthèque",
        "description": "Ma bibliothèque de films et séries",
        "lang": "fr", "start_url": "/", "scope": "/", "display": "standalone",
        "orientation": "portrait",
        "background_color": "#0b0f17", "theme_color": "#0b0f17",
        "icons": [icone(f"{a}-192", 192, "any"), icone(f"{a}-512", 512, "any"),
                  icone(f"{a}-maskable-512", 512, "maskable")],
    }
    resp = current_app.response_class(json.dumps(corps, ensure_ascii=False),
                                      mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.get("/icones/<nom>.png")
def icone_png(nom):
    """Icônes de l'appli : /icones/<accent>-192.png, -512.png, -maskable-512.png, -180.png."""
    return _icone(f"{os.path.basename(nom)}.png")


@bp.get("/apple-touch-icon.png")
@bp.get("/apple-touch-icon-precomposed.png")
@bp.get("/apple-touch-icon-<accent>.png")
def apple_touch_icon(accent="lavande"):
    """Icône iPhone 180×180, PNG plein (sans transparence), à la couleur d'accent."""
    return _icone(f"{_accent(accent)}-180.png")


@bp.get("/favicon.svg")
@bp.get("/favicon-<accent>.svg")
def favicon_svg(accent="lavande"):
    return _icone(f"{_accent(accent)}.svg")


@bp.get("/favicon.ico")
@bp.get("/favicon.png")
def favicon_png():
    return _icone("lavande-192.png")


@bp.get("/media/<path:name>")
@auth.login_required
def media(name):
    """Sert une affiche/image mise en cache localement."""
    posters_dir = Path(cfg()["posters_dir"]).resolve()
    resp = send_from_directory(posters_dir, name)
    # Le nom du fichier dérive de l'URL d'origine : son contenu ne change jamais.
    # Sans cela (no-cache par défaut), chaque affiche était revalidée auprès du
    # serveur à chaque ouverture de la bibliothèque (le service worker ne met
    # pas /media/ en cache). « private » : pas de cache partagé.
    if resp.status_code in (200, 304):
        resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return resp
