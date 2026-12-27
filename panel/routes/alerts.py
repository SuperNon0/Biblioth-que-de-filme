"""Alertes de sortie (cinéma / streaming).

Poser une alerte sur un film à venir : le film est ajouté à la bibliothèque
(statut « à voir ») puis marqué comme suivi. L'info ciné/streaming est
affichée sur la page Futur et sur la fiche.
"""
import time

from flask import Blueprint, jsonify, request

import auth
import db
from context import get_tmdb
from services import sync, undo
from tmdb import TMDBError

bp = Blueprint("alerts", __name__, url_prefix="/api")


@bp.post("/alerts")
@auth.login_required
def create():
    data = request.get_json(silent=True) or {}
    titre_id = data.get("titre_id")
    canal = data.get("canal", "cine")
    canal = canal if canal in ("cine", "streaming") else "cine"
    cid, lot, detail = auth.compte_courant_id(), undo.Lot(), None
    # Depuis la page Futur, le film n'est pas encore en base : on l'ajoute.
    if not titre_id and data.get("tmdb_id"):
        typ = data.get("type", "film")
        existant = db.q1("SELECT id FROM titres WHERE compte_id = ? AND tmdb_id = ? AND type = ?",
                         (cid, data["tmdb_id"], typ))
        titre_id = existant["id"] if existant else None
        if not titre_id:
            tmdb = get_tmdb()
            try:
                detail = tmdb.movie(data["tmdb_id"]) if typ == "film" else tmdb.tv(data["tmdb_id"])
            except TMDBError as exc:
                return jsonify(error=str(exc)), 502
    with db.ensemble():
        if detail:
            titre_id = sync.upsert_titre(detail, "a_voir", cid)
            lot.ajoute("titres", titre_id)       # « Annuler » retire aussi le film ajouté
        elif not db.q1("SELECT id FROM titres WHERE id = ? AND compte_id = ?", (titre_id, cid)):
            return jsonify(error="Titre introuvable."), 404
        deja = db.q1("SELECT id FROM alertes WHERE titre_id = ? AND canal = ?", (titre_id, canal))
        if deja:                                 # reposée : elle préviendra à nouveau
            lot.colonnes("alertes", deja["id"], ["vue", "cree"])
            db.run("UPDATE alertes SET vue = 0, cree = ? WHERE id = ?", (int(time.time()), deja["id"]))
        else:
            lot.ajoute("alertes", db.run("INSERT INTO alertes (titre_id, canal, cree) VALUES (?,?,?)",
                                         (titre_id, canal, int(time.time()))))
    if detail and detail["type"] == "serie":
        from routes.library import _sync_episodes_bg
        _sync_episodes_bg(tmdb, titre_id, data["tmdb_id"], detail.get("saisons", []), "a_voir")
    return _fait(titre_id, lot, id=titre_id)


@bp.delete("/alerts/<int:titre_id>")
@auth.login_required
def delete(titre_id):
    lignes = db.q("SELECT a.* FROM alertes a JOIN titres t ON t.id = a.titre_id "
                  "WHERE t.id = ? AND t.compte_id = ?", (titre_id, auth.compte_courant_id()))
    if not lignes:
        return jsonify(error="Alerte introuvable."), 404
    lot = undo.Lot()
    lot.supprime("alertes", lignes)
    db.run("DELETE FROM alertes WHERE titre_id = ?", (titre_id,))
    return _fait(titre_id, lot, id=titre_id)


def _fait(titre_id, lot, **plus):
    from routes.titles import _fait as fait      # import local : les deux modules se citent
    return fait(titre_id, lot, **plus)
