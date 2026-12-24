"""Ce que Ciné propose, et ce qu'il ne propose plus.

- « Pas intéressé » sur une affiche et les titres passés dans Swipe sont rangés
  dans la table ``ecartes`` (raison ``non`` ou ``passe``) ;
- la préférence ``masquer`` retire de l'accueil, de Découvrir et des tirages au
  sort ce qui est déjà vu (``vus``) ou déjà dans la bibliothèque (``tout``).

Un titre est repéré par ``(tmdb_id, type)`` : un film et une série peuvent
porter le même numéro TMDB.
"""
import time

import db

# Un titre passé dans Swipe peut revenir au bout de ce délai (il n'est pas refusé).
JOURS_PASSE = 90


def ecartes(compte_id):
    """Titres refusés (« Pas intéressé »)."""
    return {(r["tmdb_id"], r["type"]) for r in db.q(
        "SELECT tmdb_id, type FROM ecartes WHERE compte_id = ? AND raison = 'non'", (compte_id,))}


def passes(compte_id):
    """Titres passés dans Swipe il y a peu."""
    return {(r["tmdb_id"], r["type"]) for r in db.q(
        "SELECT tmdb_id, type FROM ecartes WHERE compte_id = ? AND raison = 'passe' AND cree > ?",
        (compte_id, int(time.time()) - JOURS_PASSE * 86400))}


def bibliotheque(compte_id, vus_seulement=False):
    """Titres de la bibliothèque (ou seulement ceux déjà vus ou commencés)."""
    filtre = " AND statut IN ('vu', 'en_cours')" if vus_seulement else ""
    return {(r["tmdb_id"], r["type"]) for r in db.q(
        f"SELECT tmdb_id, type FROM titres WHERE compte_id = ? AND tmdb_id IS NOT NULL{filtre}",
        (compte_id,))}


def a_cacher(compte_id, masquer):
    """Tout ce qui ne doit pas être proposé, d'après la préférence ``masquer``."""
    out = ecartes(compte_id)
    if masquer in ("vus", "tout"):
        out |= bibliotheque(compte_id, vus_seulement=masquer == "vus")
    return out


def garder(items, caches):
    """Les propositions sans celles à cacher (l'ordre reste)."""
    return [it for it in items or [] if (it.get("tmdb_id"), it.get("type")) not in caches]


def ecarter(compte_id, titre, raison):
    """Note un titre à ne plus proposer. Un refus ne redevient pas un simple « passé »."""
    db.run("""INSERT INTO ecartes (compte_id, tmdb_id, type, titre, affiche, raison, cree)
              VALUES (?,?,?,?,?,?,?)
              ON CONFLICT(compte_id, tmdb_id, type) DO UPDATE SET cree = excluded.cree,
                raison = CASE WHEN ecartes.raison = 'non' THEN 'non' ELSE excluded.raison END""",
           (compte_id, titre["tmdb_id"], titre["type"], titre.get("titre"), titre.get("affiche"),
            raison, int(time.time())))


def remettre(compte_id, tmdb_id, type_):
    """Le titre peut de nouveau être proposé."""
    return db.run_n("DELETE FROM ecartes WHERE compte_id = ? AND tmdb_id = ? AND type = ?",
                    (compte_id, tmdb_id, type_))
