"""Fiches personnes (acteurs / réalisateurs), et celles que l'on suit.

Depuis la fiche d'un titre, un clic sur un membre du casting ouvre la fiche de
la personne : ses infos et sa filmographie (films et séries), cliquables pour
les ajouter à la bibliothèque. « Suivre » met ses prochains films dans Futur.
"""
from flask import Blueprint, jsonify, request

import auth
from context import get_tmdb
from routes.library import annotate_library, sans_resumes
from services import personnes
from tmdb import TMDBError

bp = Blueprint("people", __name__, url_prefix="/api")


@bp.get("/person/<int:person_id>")
@auth.login_required
def person(person_id):
    try:
        data = get_tmdb().person(person_id)
    except TMDBError as exc:
        return jsonify(error=str(exc)), 502
    # Étiquette le statut (Vu / À voir / En cours) et l'id local des films/séries
    # de la filmographie déjà en bibliothèque → badges + menu rapide fonctionnel.
    data.pop("recents", None)           # sert aux annonces de sortie, pas à cette page
    data["films"] = annotate_library(sans_resumes(data.get("films", [])))
    data["a_venir"] = annotate_library(sans_resumes(data.get("a_venir", [])))
    suivi = next((p for p in personnes.suivies(auth.compte_courant_id()) if p["id"] == person_id), None)
    data["suivie"], data["notifier"] = bool(suivi), bool(suivi and suivi["notifier"])
    return jsonify(data)


@bp.get("/people/suivies")
@auth.login_required
def suivies():
    """Les personnes que je suis."""
    return jsonify(personnes=personnes.suivies(auth.compte_courant_id()))


@bp.post("/person/<int:person_id>/suivre")
@auth.login_required
def suivre(person_id):
    """Suit une personne ; ``notifier`` : prévenir le jour de la sortie de ses films."""
    try:
        fiche = get_tmdb().person(person_id)
    except TMDBError as exc:
        return jsonify(error=str(exc)), 502
    notifier = bool((request.get_json(silent=True) or {}).get("notifier"))
    personnes.suivre(auth.compte_courant_id(), dict(fiche, id=person_id), notifier)
    return jsonify(ok=True, suivie=True, notifier=notifier, a_venir=len(fiche["a_venir"]))


@bp.delete("/person/<int:person_id>/suivre")
@auth.login_required
def ne_plus_suivre(person_id):
    if not personnes.ne_plus_suivre(auth.compte_courant_id(), person_id):
        return jsonify(error="Tu ne suis pas cette personne."), 404
    return jsonify(ok=True, suivie=False)
