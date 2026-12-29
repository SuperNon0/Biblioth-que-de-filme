"""Fiches tenues à jour : plateformes, note, date de sortie, résumé…

Une fiche était copiée de TMDB à l'ajout, puis plus jamais relue : un film ajouté
avant sa sortie n'avait toujours aucune plateforme des mois plus tard, et « Sur
mes plateformes » se trompait. Deux relectures, une seule demande à TMDB chacune :

- à l'ouverture d'une fiche, si elle date de plus de ``JOURS_OUVERTURE`` jours
  (``POST /api/title/<id>/rafraichir``, l'interface le fait derrière) ;
- quelques titres à chaque cycle du planificateur, ceux « à voir » d'abord :
  c'est eux que l'on choisit ce soir.

Ce qui appartient à la personne (statut, favori, vues, listes, date d'ajout) n'est
jamais touché, et une donnée que TMDB n'a plus ne remplace pas celle qu'on a.
"""
import json
import logging
import time
from datetime import date, timedelta

from flask import current_app

import db
from services import posters
from tmdb import TMDBError

log = logging.getLogger("cinetheque.fraicheur")

JOUR = 86400
JOURS_OUVERTURE = 2           # fiche ouverte : relue si elle est plus vieille que ça
JOURS_A_VOIR = 7              # titres à voir ou en cours, et films tout juste sortis
JOURS_VUS = 45                # titres vus : presque plus rien n'y change
PAR_CYCLE = 60                # titres relus au plus par cycle (toutes les 6 h)

# Colonnes relues : (nom, valeur vide acceptée). Les plateformes peuvent
# redevenir vides (le film a quitté Netflix), une scène après le générique aussi
# (signalée par erreur) ; un résumé, non.
_CHAMPS = (("titre", False), ("annee", False), ("date_sortie", False), ("resume", False),
           ("genres", False), ("duree", False), ("fond", False), ("bande_annonce", False),
           ("note_tmdb", False), ("pays", False), ("plateformes", True), ("casting", False),
           ("equipe", False), ("nb_saisons", False), ("generique", True))
_JSON = ("genres", "plateformes", "casting", "equipe")


def a_relire(titre, jours=JOURS_OUVERTURE):
    """La fiche de ce titre est-elle trop vieille, ou d'avant qu'on demande s'il y a
    une scène après le générique ?"""
    return bool(titre.get("tmdb_id")) and (
        (titre.get("fiche_maj") or 0) < time.time() - jours * JOUR
        or (titre["type"] == "film" and titre.get("generique") is None))


def relire(titre_id, tmdb):
    """Relit la fiche d'un titre chez TMDB et enregistre ce qui a changé. Renvoie
    les noms des colonnes changées. Lève ``TMDBError`` si TMDB ne répond pas."""
    t = db.q1("SELECT * FROM titres WHERE id = ?", (titre_id,))
    if not t or not t["tmdb_id"]:
        return []
    maintenant = int(time.time())
    try:
        d = tmdb.movie(t["tmdb_id"]) if t["type"] == "film" else tmdb.tv(t["tmdb_id"])
    except TMDBError as exc:
        if getattr(exc, "code", 0) == 404:       # retiré de TMDB : on garde ce qu'on a
            db.run("UPDATE titres SET fiche_maj = ?, generique = COALESCE(generique, '') WHERE id = ?",
                   (maintenant, titre_id))
            return []
        raise
    # Une alerte « au cinéma » pose la date des salles françaises : la date
    # principale de TMDB (souvent celle des États-Unis) ne la remplace pas.
    garder_date = db.q1("SELECT 1 FROM alertes WHERE titre_id = ? AND canal = 'cine'", (titre_id,))
    neuf = {}
    for nom, vide in _CHAMPS:
        v = d.get(nom)
        if (not v and not vide) or (nom == "date_sortie" and garder_date):
            continue
        if nom in _JSON:
            if v == db.jload(t[nom], None):
                continue
            v = json.dumps(v or [], ensure_ascii=False)
        elif v == t[nom]:
            continue
        neuf[nom] = v
    affiche = _affiche(t, d)
    if affiche:
        neuf["affiche_url"] = affiche
    cols = {**neuf, "fiche_maj": maintenant}
    db.run(f"UPDATE titres SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?",
           [*cols.values(), titre_id])
    if affiche or (t["affiche_url"] and not str(t["affiche"] or "").startswith("/media/")):
        posters.plus_tard(current_app, affiche or t["affiche_url"], titre_id)
    return list(neuf)


def _affiche(t, d):
    """Nouvelle affiche à prendre, sinon None. Elle ne change que si le titre n'en
    avait pas, ou autour de sa sortie (l'affiche provisoire laisse la place à la
    vraie) : une bibliothèque qui change de visage toute seule déroute."""
    nouvelle = d.get("affiche")
    if not nouvelle or nouvelle == t["affiche_url"]:
        return None
    recent = (date.today() - timedelta(days=60)).isoformat()
    if not t["affiche"] or (t["type"] == "film" and (t["date_sortie"] or "9999") >= recent):
        return nouvelle
    return None


def titres_a_relire(limite=PAR_CYCLE):
    """Les titres dont la fiche a le plus besoin d'être relue, tous comptes confondus."""
    maintenant = time.time()
    recent = (date.today() - timedelta(days=120)).isoformat()
    return [r["id"] for r in db.q(
        """SELECT id FROM titres
           WHERE tmdb_id IS NOT NULL AND (COALESCE(fiche_maj, 0) <
                 CASE WHEN statut != 'vu' OR date_sortie >= ? THEN ? ELSE ? END
                 OR (type = 'film' AND generique IS NULL))
           ORDER BY statut = 'vu', COALESCE(fiche_maj, 0), date_ajout DESC LIMIT ?""",
        (recent, maintenant - JOURS_A_VOIR * JOUR, maintenant - JOURS_VUS * JOUR, limite))]


def cycle(tmdb, limite=PAR_CYCLE):
    """Relit quelques fiches (planificateur). Renvoie le nombre de fiches relues."""
    faits = 0
    for titre_id in titres_a_relire(limite):
        try:
            relire(titre_id, tmdb)
            faits += 1
        except TMDBError as exc:
            log.info("Fiches pas relues, TMDB ne répond pas : %s", exc)
            break                      # inutile d'insister : au prochain cycle
        except Exception as exc:  # noqa: BLE001 - ex. titre retiré entre-temps
            db.rollback_open()
            log.warning("Fiche du titre %s pas relue : %s", titre_id, exc)
    return faits
