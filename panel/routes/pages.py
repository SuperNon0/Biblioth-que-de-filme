"""Pages HTML et médias.

L'appli est une seule page (``index.html``, une ancre par écran : #accueil,
#bibliotheque…). ``/parametres`` est la même page, ouverte sur Paramètres : la
page commune du kit y est dessinée (``<div data-commun-parametres>``), avec les
sections propres à Ciné (``js/parametres.js``).

Le manifeste, les icônes, ``/sw.js``, ``/sante`` et ``/statut`` viennent du kit
de la Passerelle (ouverts sans connexion).
"""
from pathlib import Path

from flask import Blueprint, redirect, render_template

import auth
import passerelle_auth as pa
from context import cfg

bp = Blueprint("pages", __name__)


@bp.get("/")
@auth.login_required
def index():
    return render_template("index.html", page_initiale=None)


@bp.get("/parametres")
@auth.login_required
def parametres():
    """Page Paramètres commune (kit), dans le cadre de Ciné (menu, barre du bas)."""
    return render_template("index.html", page_initiale="parametres")


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    """« Se déconnecter » : de tous les sites, par la Passerelle."""
    from flask import session
    session.clear()
    return redirect(pa.LIEN_DECONNEXION)


@bp.get("/media/<path:name>")
@auth.login_required
def media(name):
    """Sert une affiche/image mise en cache localement."""
    from flask import send_from_directory
    posters_dir = Path(cfg()["posters_dir"]).resolve()
    resp = send_from_directory(posters_dir, name)
    # Le nom du fichier dérive de l'URL d'origine : son contenu ne change jamais.
    if resp.status_code in (200, 304):
        resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return resp
