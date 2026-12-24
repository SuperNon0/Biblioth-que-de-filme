"""Réglages propres à Ciné : Mes plateformes, test de la clé TMDB, version,
« Réparer les données » et « Tout remettre à zéro » (Paramètres → Entretien).

Le reste est commun à tous les sites et vient du kit de la Passerelle :
réglages TMDB (section TMDB), Mes données (``services/donnees.py``), Mise à
jour (l'agent du panel), notifications (le hub, puis BotPanel).
"""
import time

from flask import Blueprint, jsonify, request

import auth
import db
import passerelle
import settings_store
from context import cfg, get_tmdb
from tmdb import TMDBError

bp = Blueprint("settings", __name__, url_prefix="/api")

@bp.get("/settings")
@auth.login_required
def get_settings():
    return jsonify(settings_store.all_public())


@bp.get("/moi")
@auth.login_required
def moi():
    """Qui est connecté (Passerelle) et quel compte de Ciné lui correspond."""
    u, c = auth.utilisateur(), auth.compte_reel()
    return jsonify(email=(u.email if u else c["email"]), nom=(u.nom if u else ""),
                   groupes=(u.groupes if u else []), admin=auth.is_super_admin(),
                   compte={"id": c["id"]} if c else None)


@bp.post("/settings")
@auth.super_admin_required
def set_settings():
    """Réglages propres à Ciné (Mes plateformes). TMDB : réglages du kit (Paramètres → TMDB)."""
    data = request.get_json(silent=True) or {}
    values = {}
    if "mes_plateformes" in data:
        raw = data["mes_plateformes"] if isinstance(data["mes_plateformes"], list) else []
        seen, clean = set(), []
        for x in raw:
            s = str(x).strip()
            if s and s not in seen:
                seen.add(s)
                clean.append(s)
        values["mes_plateformes"] = clean
    settings_store.update(values)
    if values:
        db.audit("reglages", acteur=auth.acteur(), detail=", ".join(sorted(values)))
    return jsonify(ok=True, **settings_store.all_public())


@bp.post("/settings/tmdb-test")
@auth.login_required
def test_tmdb():
    """Vérifie que la clé TMDB fonctionne (petite recherche témoin)."""
    tmdb = get_tmdb()
    tmdb.cache = False  # un vrai appel : une réponse en cache ne prouve rien
    try:
        tmdb.trending("all", "week")
        return jsonify(ok=True)
    except TMDBError as exc:
        return jsonify(error=str(exc), erreur=str(exc)), 502


def numero_version():
    """Version du site (« 31.0.0 ») : première entrée de nouveautes.json."""
    return passerelle.version_fichier()


@bp.get("/version")
@auth.login_required
def version():
    """Version déployée et titre de la dernière nouveauté."""
    try:
        import json
        derniere = json.loads((passerelle.RACINE / "nouveautes.json").read_text(encoding="utf-8"))[0]
        message = derniere.get("titre")
    except (OSError, ValueError, IndexError, AttributeError):
        message = None
    return jsonify(version=numero_version(), message=message)


@bp.post("/repair")
@auth.login_required
def repair_data():
    """Vérifie et répare les incohérences de la base (sans rien supprimer) :

    - Film marqué « vu » mais sans aucun visionnage → ajoute un visionnage
      « déjà vu » sans date (on ne sait pas quand il a été vu ; sinon il ne
      compte pas dans les statistiques et paraît « non sauvegardé »).
    - Épisode marqué vu sans compteur (ou l'inverse) → remet le compteur cohérent.
    Renvoie le détail de ce qui a été corrigé. ``{"simulation": true}`` :
    compte seulement, sans rien écrire (aperçu, utilisé par le connecteur MCP).
    """
    cid = auth.compte_courant_id()
    simulation = bool((request.get_json(silent=True) or {}).get("simulation"))
    fixes = {"films_vu_sans_visionnage": 0, "episodes_incoherents": 0}
    # 1. Films « vu » sans visionnage (de ce compte uniquement).
    orphelins = db.q(
        """SELECT id FROM titres WHERE type='film' AND statut='vu' AND compte_id = ?
           AND id NOT IN (SELECT titre_id FROM visionnages)""", (cid,))
    fixes["films_vu_sans_visionnage"] = len(orphelins)
    # 2. Épisodes incohérents (vu sans compteur, ou compteur sans vu), de ce compte.
    scope = ("titre_id IN (SELECT id FROM titres WHERE compte_id = ?)")
    fixes["episodes_incoherents"] = db.q1(
        f"SELECT COUNT(*) AS n FROM episodes "
        f"WHERE ((vu=0 AND nb_vues>0) OR (vu=1 AND nb_vues<1)) AND {scope}", (cid,))["n"]
    if simulation:
        return jsonify(ok=True, simulation=True, fixes=fixes)
    for f in orphelins:
        db.run("INSERT INTO visionnages (titre_id, date, cree) VALUES (?,?,?)",
               (f["id"], None, int(time.time())))
    db.run(f"UPDATE episodes SET vu=1 WHERE vu=0 AND nb_vues>0 AND {scope}", (cid,))
    db.run(f"UPDATE episodes SET nb_vues=1 WHERE vu=1 AND nb_vues<1 AND {scope}", (cid,))
    return jsonify(ok=True, fixes=fixes)


@bp.post("/reset")
@auth.login_required
def reset_data():
    """Réinitialise la bibliothèque DE CE COMPTE (titres → cascade visionnages,
    épisodes, alertes, liste_items ; + listes perso, titres écartés et
    personnes suivies). Conserve les listes
    système « À voir » et « Favoris »."""
    cid = auth.compte_courant_id()
    # Une sauvegarde de toute la base d'abord (data/sauvegardes/), gardée sur le serveur.
    try:
        db.sauvegarde_datee(cfg()["db_file"], numero_version(), motif=f"avant-remise-a-zero-{cid}")
    except Exception as exc:  # noqa: BLE001 - sans sauvegarde, on n'efface rien
        return jsonify(error=f"Sauvegarde impossible, rien n'est effacé : {exc}"), 500
    conn = db.connect()
    try:
        # Supprimer les titres du compte suffit : les enfants sont en CASCADE.
        conn.execute("DELETE FROM titres WHERE compte_id = ?", (cid,))
        conn.execute("DELETE FROM listes WHERE compte_id = ? AND systeme IS NULL", (cid,))
        conn.execute("DELETE FROM ecartes WHERE compte_id = ?", (cid,))
        conn.execute("DELETE FROM personnes_suivies WHERE compte_id = ?", (cid,))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        return jsonify(error=str(exc)), 500
    db.audit("reinitialisation", acteur=auth.acteur(), cible=str(cid))
    return jsonify(ok=True)
