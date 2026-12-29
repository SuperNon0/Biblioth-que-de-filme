"""Listes : « À voir » (par défaut), « Favoris », et listes personnelles.

Permet de créer des listes, d'y ajouter/retirer des titres, et d'importer
une liste toute prête (ex. « ordre idéal pour voir Marvel ») via une série
de tmdb_id qui sont ajoutés à la bibliothèque puis rangés dans la liste.
"""
import time

from flask import Blueprint, jsonify, request

import auth
import db
from context import get_tmdb
from services import memo, presets, sync, undo
from tmdb import TMDBError

bp = Blueprint("lists", __name__, url_prefix="/api")


# Une entrée = un appel TMDB : plafond par import (quota de la clé commune).
IMPORT_MAX = 200


def _fiche(tmdb, entree):
    typ = entree.get("type", "film")
    return tmdb.movie(entree["tmdb_id"]) if typ == "film" else tmdb.tv(entree["tmdb_id"])


def _import_items(nom, entrees, ordonnee=False):
    """Crée une liste et y range des entrées {tmdb_id, type} dans l'ordre.

    Chaque titre est récupéré depuis TMDB (validé) puis ajouté à la biblio en
    « à voir ». Les fiches sont demandées en parallèle (une liste Marvel prenait
    ~12 s), et les épisodes des séries se remplissent en arrière-plan. Rien n'est
    créé si TMDB ne donne aucun titre. Renvoie (liste_id ou None, nombre ajouté).
    """
    from routes.discover import POOL
    from routes.library import _sync_episodes_bg
    cid = auth.compte_courant_id()
    tmdb = get_tmdb()
    futures = [POOL.submit(_fiche, tmdb, e) for e in entrees]
    fiches = []
    for rang, fut in enumerate(futures):
        try:
            fiches.append((rang, fut.result()))
        except (TMDBError, KeyError, TypeError, ValueError):
            continue
    if not fiches:
        return None, 0
    now, series = int(time.time()), []
    with db.ensemble():
        liste_id = db.run("INSERT INTO listes (compte_id, nom, cree, ordonnee) VALUES (?, ?, ?, ?)",
                          (cid, nom, now, 1 if ordonnee else 0))
        for rang, detail in fiches:
            titre_id = sync.upsert_titre(detail, "a_voir", cid)
            db.run("INSERT OR IGNORE INTO liste_items (liste_id, titre_id, rang, ajoute) "
                   "VALUES (?,?,?,?)", (liste_id, titre_id, rang, now))
            if detail["type"] == "serie" and not db.q1(
                    "SELECT 1 FROM episodes WHERE titre_id = ? LIMIT 1", (titre_id,)):
                series.append((titre_id, detail))
    for titre_id, detail in series:
        _sync_episodes_bg(tmdb, titre_id, detail["tmdb_id"], detail.get("saisons", []), "a_voir")
    return liste_id, len(fiches)


_IMPORT_VIDE = "TMDB n'a donné aucun de ces titres : la liste n'est pas créée. Réessaie dans un instant."


# Listes système : en plus des titres ajoutés à la main, elles reprennent
# automatiquement les titres au statut « à voir » / marqués favoris.
_REGLE_SYSTEME = {"a_voir": "t.statut = 'a_voir'", "favoris": "t.favori = 1"}


def _titres_sql(liste):
    """Requête (sans colonnes) des titres d'une liste, système ou perso."""
    regle = _REGLE_SYSTEME.get(liste.get("systeme"))
    where = "li.liste_id IS NOT NULL" + (f" OR {regle}" if regle else "")
    return (" FROM titres t LEFT JOIN liste_items li "
            "ON li.titre_id = t.id AND li.liste_id = ? "
            f"WHERE t.compte_id = ? AND ({where})",
            (liste["id"], liste["compte_id"]))


_ORDRE = " ORDER BY li.rang IS NULL, li.rang, li.ajoute, t.date_ajout DESC"


def _liste(row):
    """Résumé d'une liste pour sa carte : nombre de titres, combien sont vus
    (barre « 12 / 31 vus ») et ses quatre premières affiches (mosaïque)."""
    row["systeme_flag"] = bool(row.get("systeme"))
    row["ordonnee"] = bool(row.get("ordonnee"))
    sql, params = _titres_sql(row)
    titres = db.q("SELECT t.statut, t.affiche" + sql + _ORDRE, params)
    row["nb"] = len(titres)
    row["vus"] = sum(1 for t in titres if t["statut"] == "vu")
    row["affiches"] = [t["affiche"] for t in titres if t["affiche"]][:4]
    return row


@bp.get("/lists")
@auth.login_required
@memo.lecture
def lists():
    db.ensure_system_lists(auth.compte_courant_id())  # « À voir »/« Favoris » du compte
    rows = db.q("SELECT * FROM listes WHERE compte_id = ? "
                "ORDER BY systeme IS NULL, nom COLLATE NOCASE",
                (auth.compte_courant_id(),))
    listes = [_liste(r) for r in rows]
    # ?titre_id=… : dans quelles listes est déjà ce titre (feuille « Ajouter à
    # une liste », cases cochées d'avance).
    titre_id = request.args.get("titre_id", type=int)
    if titre_id:
        dedans = {r["liste_id"] for r in db.q(
            "SELECT liste_id FROM liste_items WHERE titre_id = ?", (titre_id,))}
        t = db.q1("SELECT statut, favori FROM titres WHERE id = ? AND compte_id = ?",
                  (titre_id, auth.compte_courant_id())) or {}
        regle = {"a_voir": t.get("statut") == "a_voir", "favoris": bool(t.get("favori"))}
        for liste in listes:
            liste["contient"] = bool(t) and (liste["id"] in dedans
                                             or regle.get(liste["systeme"], False))
    return {"listes": listes}


@bp.patch("/lists/<int:liste_id>")
@auth.login_required
def update(liste_id):
    """Renomme une liste perso, ou la passe « dans l'ordre » (titres numérotés)."""
    cid = auth.compte_courant_id()
    row = db.q1("SELECT systeme FROM listes WHERE id = ? AND compte_id = ?", (liste_id, cid))
    if not row:
        return jsonify(error="Liste introuvable."), 404
    data = request.get_json(silent=True) or {}
    if "nom" in data:
        nom = str(data["nom"] or "").strip()
        if not nom:
            return jsonify(error="Nom de liste requis."), 400
        if row["systeme"]:
            return jsonify(error="Les listes système ne se renomment pas."), 400
        db.run("UPDATE listes SET nom = ? WHERE id = ?", (nom, liste_id))
    if "ordonnee" in data:
        db.run("UPDATE listes SET ordonnee = ? WHERE id = ?",
               (1 if data["ordonnee"] else 0, liste_id))
    return jsonify(ok=True)


@bp.put("/lists/<int:liste_id>/ordre")
@auth.login_required
def reorder(liste_id):
    """Range les titres d'une liste perso dans l'ordre donné (glisser-déposer)."""
    cid = auth.compte_courant_id()
    row = db.q1("SELECT systeme FROM listes WHERE id = ? AND compte_id = ?", (liste_id, cid))
    if not row:
        return jsonify(error="Liste introuvable."), 404
    if row["systeme"]:
        return jsonify(error="L'ordre des listes système suit tes titres."), 400
    ids = (request.get_json(silent=True) or {}).get("titres")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return jsonify(error="Ordre invalide."), 400
    with db.ensemble():
        for rang, titre_id in enumerate(ids):
            db.run("UPDATE liste_items SET rang = ? WHERE liste_id = ? AND titre_id = ?",
                   (rang, liste_id, titre_id))
    return jsonify(ok=True)


@bp.post("/lists")
@auth.login_required
def create():
    nom = str((request.get_json(silent=True) or {}).get("nom") or "").strip()
    if not nom:
        return jsonify(error="Nom de liste requis."), 400
    liste_id = db.run("INSERT INTO listes (compte_id, nom, cree) VALUES (?, ?, ?)",
                      (auth.compte_courant_id(), nom, int(time.time())))
    return jsonify(ok=True, id=liste_id)


@bp.delete("/lists/<int:liste_id>")
@auth.login_required
def delete(liste_id):
    row = db.q1("SELECT systeme FROM listes WHERE id = ? AND compte_id = ?",
                (liste_id, auth.compte_courant_id()))
    if not row:
        return jsonify(error="Liste introuvable."), 404
    if row["systeme"]:
        return jsonify(error="Les listes système ne peuvent pas être supprimées."), 400
    db.run("DELETE FROM listes WHERE id = ? AND compte_id = ?",
           (liste_id, auth.compte_courant_id()))
    return jsonify(ok=True)


@bp.get("/lists/<int:liste_id>")
@auth.login_required
def items(liste_id):
    liste = db.q1("SELECT * FROM listes WHERE id = ? AND compte_id = ?",
                  (liste_id, auth.compte_courant_id()))
    if not liste:
        return jsonify(error="Liste introuvable."), 404
    from routes.library import annotate_cards, carte_cols
    sql, params = _titres_sql(liste)
    rows = db.q(f"SELECT {carte_cols('t.')}" + sql + _ORDRE, params)
    liste["systeme_flag"] = bool(liste.get("systeme"))
    liste["ordonnee"] = bool(liste.get("ordonnee"))
    return jsonify(liste=liste, titres=annotate_cards(rows))


@bp.post("/lists/<int:liste_id>/items")
@auth.login_required
def add_item(liste_id):
    cid = auth.compte_courant_id()
    titre_id = (request.get_json(silent=True) or {}).get("titre_id")
    liste = liste_du_compte(liste_id)
    if not liste:
        return jsonify(error="Liste introuvable."), 404
    if not _du_compte(titre_id, cid):
        return jsonify(error="Titre introuvable."), 404
    lot = undo.Lot()
    with db.ensemble():
        ranger(liste, titre_id, lot)
    return jsonify(ok=True, annuler=undo.enregistrer(lot, cid))


def liste_du_compte(liste_id):
    return db.q1("SELECT id, systeme FROM listes WHERE id = ? AND compte_id = ?",
                 (liste_id, auth.compte_courant_id()))


def ranger(liste, titre_id, lot=None):
    """Range un titre du compte dans une liste ; False s'il y était déjà.
    ``lot`` (facultatif) retient de quoi annuler."""
    lot = lot or undo.Lot()
    if liste["systeme"] == "favoris":
        # « Favoris » suit la seule règle du cœur : pas de ligne en plus, qui
        # gardait le titre dans la liste une fois le cœur décoché.
        lot.colonnes("titres", titre_id, ["favori"])
        return bool(db.run_n("UPDATE titres SET favori = 1 WHERE id = ? AND favori = 0",
                             (titre_id,)))
    rang = db.q1("SELECT COALESCE(MAX(rang),0)+1 AS r FROM liste_items "
                 "WHERE liste_id = ?", (liste["id"],))["r"]
    if not db.run_n("INSERT OR IGNORE INTO liste_items (liste_id, titre_id, rang, ajoute) "
                    "VALUES (?,?,?,?)", (liste["id"], titre_id, rang, int(time.time()))):
        return False
    lot.retire_item(liste["id"], titre_id)
    return True


@bp.delete("/lists/<int:liste_id>/items/<int:titre_id>")
@auth.login_required
def remove_item(liste_id, titre_id):
    cid = auth.compte_courant_id()
    liste = db.q1("SELECT systeme FROM listes WHERE id = ? AND compte_id = ?",
                  (liste_id, cid))
    if not liste:
        return jsonify(error="Liste introuvable."), 404
    lot = undo.Lot()
    lot.supprime("liste_items", db.q("SELECT * FROM liste_items WHERE liste_id = ? AND titre_id = ?",
                                     (liste_id, titre_id)))
    if liste["systeme"] == "favoris" and _du_compte(titre_id, cid):
        lot.colonnes("titres", titre_id, ["favori"])
    retires = db.run_n("DELETE FROM liste_items WHERE liste_id = ? AND titre_id = ?",
                       (liste_id, titre_id))
    if liste["systeme"] == "favoris":
        retires += db.run_n("UPDATE titres SET favori = 0 WHERE id = ? AND compte_id = ? "
                            "AND favori = 1", (titre_id, cid))
    elif liste["systeme"] == "a_voir" and db.q1(
            "SELECT 1 FROM titres WHERE id = ? AND compte_id = ? AND statut = 'a_voir'",
            (titre_id, cid)):
        # Ce titre est dans « À voir plus tard » par son statut : le retirer de
        # la liste sans changer ce statut ne ferait rien.
        return jsonify(error="Ce titre est « à voir » : change son statut pour le "
                             "retirer de cette liste."), 400
    if not retires:
        return jsonify(error="Ce titre n'est pas dans cette liste."), 404
    return jsonify(ok=True, annuler=undo.enregistrer(lot, cid))


def _du_compte(titre_id, cid):
    return db.q1("SELECT id FROM titres WHERE id = ? AND compte_id = ?", (titre_id, cid))


@bp.post("/lists/import")
@auth.login_required
def import_list():
    """Crée une liste à partir d'entrées {tmdb_id, type}, dans l'ordre fourni."""
    data = request.get_json(silent=True) or {}
    nom = (data.get("nom") or "Liste importée").strip()
    entrees = data.get("items") or []
    if not isinstance(entrees, list) or not entrees:
        return jsonify(error="Aucun élément à importer."), 400
    if len(entrees) > IMPORT_MAX:
        return jsonify(error=f"{IMPORT_MAX} titres maximum par import."), 400
    entrees = [e for e in entrees if isinstance(e, dict)]
    liste_id, ajoutes = _import_items(nom, entrees)
    if not liste_id:
        return jsonify(error=_IMPORT_VIDE), 502
    return jsonify(ok=True, id=liste_id, ajoutes=ajoutes)


@bp.get("/lists/presets")
@auth.login_required
def presets_list():
    """Listes toutes prêtes disponibles (Marvel, Star Wars…)."""
    return jsonify(presets=presets.liste())


@bp.post("/lists/import-preset")
@auth.login_required
def import_preset():
    """Importe une liste toute prête par sa clé (ex. « marvel_films »)."""
    cle = (request.get_json(silent=True) or {}).get("cle")
    preset = presets.PRESETS.get(cle)
    if not preset:
        return jsonify(error="Liste prête inconnue."), 404
    # Les listes prêtes sont des sagas : elles se regardent dans l'ordre.
    liste_id, ajoutes = _import_items(preset["nom"], preset["items"], ordonnee=True)
    if not liste_id:
        return jsonify(error=_IMPORT_VIDE), 502
    return jsonify(ok=True, id=liste_id, ajoutes=ajoutes)
