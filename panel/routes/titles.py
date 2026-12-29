"""Fiche détaillée d'un titre : film ou série.

- Film : infos + dates de visionnage (multiples) + revisionnages.
- Série : saisons/épisodes (nom, image, résumé, durée), marquage Vu/Revu,
  « marquer la saison » et « marquer la série », prochain épisode.
"""
import json
import logging
import threading
import time
from datetime import date, datetime
from datetime import time as dtime

from flask import Blueprint, jsonify, request

import auth
import db
import genres as genres_fr
from context import get_tmdb
from services import fraicheur, sync, undo
from tmdb import TMDBError

bp = Blueprint("titles", __name__, url_prefix="/api")
log = logging.getLogger("cinetheque.titles")

# Resynchro automatique d'une série à l'ouverture de sa fiche : au plus une
# tentative par heure et par série. Sans ce garde-fou, une saison annoncée sans
# épisode (ou une série sans saison) relançait une synchro à CHAQUE ouverture,
# et la fiche se rechargeait toute seule toutes les 1,5 s, indéfiniment.
_RESYNC_DELAI = 3600
_derniere_resync = {}


def _owns(titre_id):
    """Le titre appartient-il au compte effectif ? (cloisonnement des écritures)"""
    return bool(db.q1("SELECT 1 FROM titres WHERE id = ? AND compte_id = ?",
                      (titre_id, auth.compte_courant_id())))


def _titre(titre_id):
    t = db.q1("SELECT * FROM titres WHERE id = ? AND compte_id = ?",
              (titre_id, auth.compte_courant_id()))
    if t:
        t["genres"] = genres_fr.normaliser(db.jload(t.get("genres"), []))
        t["plateformes"] = db.jload(t.get("plateformes"), [])
        t["casting"] = db.jload(t.get("casting"), [])
        t["equipe"] = db.jload(t.get("equipe"), [])
        t["favori"] = bool(t["favori"])
    return t


def _saisons(titre_id, resumes=True):
    """Épisodes groupés par saison, avec compteurs vus / diffusés / total. Sans
    ``resumes``, chaque épisode dit seulement s'il en a un (``r``) : pour une série
    de mille épisodes, ces textes font les quatre cinquièmes de la fiche et l'on
    n'en lit que deux ou trois (voir ``/title/<id>/resumes``)."""
    texte = "resume" if resumes else "COALESCE(resume, '') != '' AS r"
    eps = sync.flag_diffuses(db.q(
        f"SELECT id, saison, numero, nom, {texte}, duree, date_diff, vu, nb_vues, "
        "derniere_vue FROM episodes WHERE titre_id = ? ORDER BY saison, numero",
        (titre_id,),
    ))
    saisons = {}
    for e in eps:
        e["vu"] = bool(e["vu"])
        s = saisons.setdefault(e["saison"], {"numero": e["saison"],
                                             "episodes": [], "vus": 0, "diffuses": 0})
        s["episodes"].append(e)
        s["vus"] += e["vu"]
        s["diffuses"] += e["diffuse"]
    for s in saisons.values():
        s["total"] = len(s["episodes"])
    return [saisons[k] for k in sorted(saisons)]


@bp.get("/preview")
@auth.login_required
def preview():
    """Aperçu d'un titre TMDB **sans l'ajouter** à la bibliothèque.

    Renvoie la fiche complète (résumé, plateformes, bande-annonce, casting,
    saisons pour les séries). L'ajout ne se fait que si l'utilisateur choisit
    un statut ensuite.
    """
    tmdb_id = request.args.get("tmdb_id")
    typ = request.args.get("type")
    if typ not in ("film", "serie") or not tmdb_id:
        return jsonify(error="Titre invalide."), 400
    tmdb = get_tmdb()
    try:
        detail = (tmdb.movie(int(tmdb_id)) if typ == "film"
                  else tmdb.tv(int(tmdb_id)))
    except (TMDBError, ValueError) as exc:
        return jsonify(error=str(exc)), 502
    detail["genres"] = genres_fr.normaliser(detail.get("genres"))
    if request.args.get("leger") == "1":     # menu rapide et cartes de Swipe
        detail = {k: detail.get(k) for k in ("tmdb_id", "type", "genres", "duree", "nb_saisons", "plateformes")}
    return jsonify(detail)


@bp.get("/preview/season")
@auth.login_required
def preview_season():
    """Épisodes d'une saison d'une série **non ajoutée** (aperçu, lecture seule)."""
    tmdb_id = request.args.get("tmdb_id")
    saison = request.args.get("saison")
    if not tmdb_id or saison is None:
        return jsonify(episodes=[])
    try:
        eps = get_tmdb().season(int(tmdb_id), int(saison))
    except (TMDBError, ValueError):
        return jsonify(episodes=[])
    return jsonify(episodes=eps)


@bp.get("/title/<int:titre_id>")
@auth.login_required
def detail(titre_id):
    t = _titre(titre_id)
    if not t:
        return jsonify(error="Titre introuvable."), 404
    if request.args.get("frais") == "1" and fraicheur.a_relire(t):
        # Claude (MCP) n'a qu'une demande : la fiche est relue avant de répondre.
        try:
            if fraicheur.relire(titre_id, get_tmdb()):
                t = _titre(titre_id)
        except TMDBError:
            pass
    # Fiche trop vieille : l'écran s'ouvre avec ce qu'on a, puis l'interface
    # demande la relecture (« /rafraichir »).
    payload = {"titre": t, "a_relire": fraicheur.a_relire(t)}
    if t["type"] == "film":
        payload["visionnages"] = _visionnages(titre_id)
    else:
        # Détecte une synchronisation incomplète (souvent « seule la saison 1 »
        # à cause d'un appel TMDB qui a échoué) : on compte les saisons présentes
        # et on compare au nombre attendu (nb_saisons). Si c'est incomplet — ou
        # inconnu pour une série ajoutée avant cette détection — on (re)synchronise
        # en arrière-plan et le front affiche « chargement » puis se rafraîchit.
        have = db.q1("SELECT COUNT(DISTINCT saison) AS n FROM episodes "
                     "WHERE titre_id = ?", (titre_id,))["n"] or 0
        expected = t.get("nb_saisons")
        incomplete = have == 0 or expected is None or (expected and have < expected)
        if t["tmdb_id"] and incomplete:
            if sync.is_syncing(titre_id):
                payload["sync_pending"] = True
            elif time.time() - _derniere_resync.get(titre_id, 0) > _RESYNC_DELAI:
                _derniere_resync[titre_id] = time.time()
                _resync_episodes_bg(get_tmdb(), titre_id, t["tmdb_id"])
                payload["sync_pending"] = True
        payload["saisons"] = _saisons(titre_id, resumes=request.args.get("leger") != "1")
        payload["prochain_episode"] = _prochain_episode(titre_id)
        from services import statistics
        payload["temps"] = statistics.temps_serie(titre_id)
        # De côté ou abandonnée : le rangement calculé, comme sur les cartes.
        t["rangement"] = _progression(titre_id)["rangement"]
    payload["alerte"] = db.q1(
        "SELECT canal FROM alertes WHERE titre_id = ? ORDER BY canal", (titre_id,))
    payload["journal"] = _journal(titre_id)
    return jsonify(payload)


@bp.get("/title/<int:titre_id>/resumes")
@auth.login_required
def resumes(titre_id):
    """Résumés des épisodes d'une saison : ``{"resumes": {numéro: texte}}``."""
    if not _owns(titre_id):
        return jsonify(error="Titre introuvable."), 404
    return jsonify(resumes={r["numero"]: r["resume"] for r in db.q(
        "SELECT numero, resume FROM episodes WHERE titre_id = ? AND saison = ? AND resume != ''",
        (titre_id, request.args.get("saison", 0, type=int)))})


@bp.post("/title/<int:titre_id>/rafraichir")
@auth.login_required
def rafraichir(titre_id):
    """Relit la fiche chez TMDB si elle date (plateformes, note, sortie, résumé…).

    ``change`` : les champs qui ont bougé ; ``titre`` : la fiche à jour, seulement
    s'il y en a. Rien de ce qui est à la personne (statut, vues, listes) ne change."""
    t = _titre(titre_id)
    if not t:
        return jsonify(error="Titre introuvable."), 404
    if not fraicheur.a_relire(t):
        return jsonify(ok=True, change=[])
    try:
        change = fraicheur.relire(titre_id, get_tmdb())
    except TMDBError as exc:
        return jsonify(error=str(exc)), 502
    if not change:
        return jsonify(ok=True, change=[])
    etat = etat_titre(titre_id)
    return jsonify(ok=True, change=change, titre=_titre(titre_id), **({"etat": etat} if etat else {}))


def _visionnages(titre_id):
    return db.q("SELECT id, date FROM visionnages WHERE titre_id = ? "
                "ORDER BY date DESC, id DESC", (titre_id,))


def _journal(titre_id):
    """Historique d'un titre (frise de la fiche) : les marquages les plus récents."""
    return db.q("SELECT id, type, label, cree FROM journal WHERE titre_id = ? "
                "ORDER BY cree DESC, id DESC LIMIT 200", (titre_id,))


def etat_titre(titre_id):
    """Ce qu'une action a pu changer sur un titre, joint à sa réponse quand
    l'interface le demande : l'affiche et la fiche se remettent à jour sans
    redemander quoi que ce soit (avant : trois lectures après chaque épisode).

    - ``?etat=1`` : ``{"titre": carte}`` (statut, progression, prochain épisode) ;
    - ``?etat=fiche`` : en plus les épisodes vus, le temps passé, les
      visionnages et l'historique du titre.
    ``titre`` vaut None si le titre n'est plus dans la bibliothèque."""
    from routes.library import carte
    voulu = request.args.get("etat")
    if not voulu:
        return None
    t = carte(titre_id)
    etat = {"titre": t}
    if t and voulu == "fiche":
        if t["type"] == "serie":
            from services import statistics
            etat["episodes"] = [[e["saison"], e["numero"], e["nb_vues"], e["derniere_vue"]]
                                for e in db.q("SELECT saison, numero, nb_vues, derniere_vue "
                                              "FROM episodes WHERE titre_id = ? AND vu = 1", (titre_id,))]
            etat["temps"] = statistics.temps_serie(titre_id)
        else:
            etat["visionnages"] = _visionnages(titre_id)
        etat["journal"] = _journal(titre_id)
    return etat


def _fait(titre_id, lot, **plus):
    """Réponse d'une action : jeton « Annuler », et état à jour si demandé."""
    rep = dict(ok=True, annuler=undo.enregistrer(lot, auth.compte_courant_id()), **plus)
    etat = etat_titre(titre_id)
    if etat:
        rep["etat"] = etat
    return jsonify(rep)


def _resync_episodes_bg(tmdb, titre_id, tmdb_id):
    """(Re)synchronise en arrière-plan tous les épisodes d'une série et met à
    jour ``nb_saisons``. Non bloquant : la fiche s'ouvre tout de suite et le
    front rafraîchit les saisons au fur et à mesure (``sync_pending``)."""
    sync.mark_syncing(titre_id)

    def worker():
        try:
            detail_tv = tmdb.tv(tmdb_id)
            nb = detail_tv.get("nb_saisons")
            if nb:
                db.run("UPDATE titres SET nb_saisons=? WHERE id=?", (nb, titre_id))
            sync.sync_episodes(titre_id, tmdb, tmdb_id, detail_tv.get("saisons", []))
        except TMDBError:
            pass
        except Exception as exc:  # noqa: BLE001 - ex. série supprimée entre-temps
            log.warning("Resynchro de la série %s échouée : %s", titre_id, exc)
        finally:
            sync.done_syncing(titre_id)

    threading.Thread(target=worker, daemon=True).start()


def _prochain_episode(titre_id):
    today = date.today().isoformat()
    return db.q1(
        """SELECT saison, numero, nom, date_diff FROM episodes
           WHERE titre_id = ? AND date_diff >= ?
           ORDER BY date_diff, saison, numero LIMIT 1""",
        (titre_id, today),
    )


# --- quand un titre a été vu -------------------------------------------------
def _jour_vu(corps):
    """Jour donné par la demande : ``date`` (AAAA-MM-JJ, aujourd'hui par défaut), ou
    None avec ``sans_date`` (« déjà vu », on ne sait plus quand)."""
    corps = corps or {}
    if corps.get("sans_date"):
        return None
    brut = str(corps.get("date") or "").strip()
    if not brut:
        return date.today().isoformat()
    try:
        jour = date.fromisoformat(brut[:10])
    except ValueError:
        raise ValueError("Date invalide (AAAA-MM-JJ).") from None
    if jour > date.today():
        raise ValueError("Cette date n'est pas encore passée.")
    return jour.isoformat()


HEURE_SOIR = 21


def _noter_journal(lot, titre_id, type_, label, jour, rang=0):
    """Ajoute une ligne au journal, au jour où c'était vu : maintenant pour
    aujourd'hui, le soir pour un autre jour (``rang`` garde l'ordre des épisodes
    d'une même soirée). Sans jour, le journal n'en parle pas."""
    if jour is None:
        return
    cree = None
    if jour != date.today().isoformat():
        cree = int(datetime.combine(date.fromisoformat(jour), dtime(HEURE_SOIR)).timestamp()) + rang
    lot.ajoute("journal", db.log_event(titre_id, type_, label, cree))


def _oublier(lot, titre_id, cond, params=(), une=False):
    """Retire du journal les lignes d'un marquage défait (``une`` : la plus récente
    seulement) : un épisode décoché restait « vu mardi » dans l'historique."""
    lignes = db.q(f"SELECT * FROM journal WHERE titre_id = ? AND {cond} "
                  f"ORDER BY cree DESC, id DESC{' LIMIT 1' if une else ''}", (titre_id, *params))
    lot.supprime("journal", lignes)
    for ligne in lignes:
        db.run("DELETE FROM journal WHERE id = ?", (ligne["id"],))


def _oublier_visionnage(lot, v):
    """La ligne du journal d'un visionnage de film : celle du même jour, la plus proche."""
    meme_jour = "date(cree, 'unixepoch', 'localtime') = ?"
    lignes = db.q(f"SELECT id FROM journal WHERE titre_id = ? AND type = 'film' AND (cree = ? OR {meme_jour}) "
                  f"ORDER BY {meme_jour} DESC, ABS(cree - ?) LIMIT 1",
                  (v["titre_id"], v["cree"], v["date"], v["date"], v["cree"] or 0))
    if lignes:
        _oublier(lot, v["titre_id"], "id = ?", (lignes[0]["id"],))


# --- visionnages de films --------------------------------------------------
@bp.post("/title/<int:titre_id>/watch")
@auth.login_required
def add_watch(titre_id):
    """Enregistre un visionnage (« vu » / « revu ») à la date du jour par défaut."""
    row = db.q1("SELECT type FROM titres WHERE id = ? AND compte_id = ?",
                (titre_id, auth.compte_courant_id()))
    if not row:
        return jsonify(error="Titre introuvable."), 404
    if row["type"] != "film":
        # Une série se suit par épisode : un « visionnage » global fausserait
        # les statistiques (il comptait comme un film revu).
        return jsonify(error="Pour une série, marque les épisodes vus."), 400
    try:
        jour = _jour_vu(request.get_json(silent=True))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    lot = undo.Lot()
    with db.ensemble():
        lot.colonnes("titres", titre_id, ["statut"])
        lot.ajoute("visionnages", db.run("INSERT INTO visionnages (titre_id, date, cree) "
                                         "VALUES (?,?,?)", (titre_id, jour, int(time.time()))))
        db.run("UPDATE titres SET statut = 'vu' WHERE id = ?", (titre_id,))
        _noter_journal(lot, titre_id, "film", "", jour)
    return _fait(titre_id, lot)


@bp.delete("/watch/<int:watch_id>")
@auth.login_required
def del_watch(watch_id):
    row = db.q1("SELECT titre_id FROM visionnages WHERE id = ?", (watch_id,))
    if not row or not _owns(row["titre_id"]):
        return jsonify(error="Visionnage introuvable."), 404
    titre_id = row["titre_id"]
    lot = undo.Lot()
    with db.ensemble():
        lot.colonnes("titres", titre_id, ["statut"])
        vues = db.q("SELECT * FROM visionnages WHERE id = ?", (watch_id,))
        lot.supprime("visionnages", vues)
        _oublier_visionnage(lot, vues[0])
        db.run("DELETE FROM visionnages WHERE id = ?", (watch_id,))
        # S'il n'y a plus aucun visionnage, le film n'est plus « vu » (correction
        # d'un marquage par erreur) : on repasse le statut à « à voir ».
        if not db.q1("SELECT 1 FROM visionnages WHERE titre_id = ? LIMIT 1", (titre_id,)):
            db.run("UPDATE titres SET statut = 'a_voir' WHERE id = ? AND type = 'film'",
                   (titre_id,))
    return _fait(titre_id, lot)


# --- épisodes de séries ----------------------------------------------------
def _set_episode(ep_id, vu):
    if vu:
        db.run(
            """UPDATE episodes SET vu = 1, nb_vues = nb_vues + 1,
               derniere_vue = ? WHERE id = ?""",
            (date.today().isoformat(), ep_id),
        )
    else:
        db.run("UPDATE episodes SET vu = 0, nb_vues = 0, derniere_vue = NULL "
               "WHERE id = ?", (ep_id,))


EP_ACTIONS = ("seen", "revu", "remove", "unmark")


def _apply_ep(ep, action, jour=None):
    """Applique une action à un épisode, renvoie True s'il a changé (``jour`` : quand
    il a été vu, None = date inconnue) :
    - ``seen`` : le marque vu (×1) SANS incrémenter s'il l'était déjà ;
    - ``revu`` : le marque vu (×1), ou ajoute un visionnage s'il l'était déjà (×N+1) ;
    - ``remove`` : retire un visionnage (×N-1) ; à 0 l'épisode redevient non vu ;
    - ``unmark`` : le décoche entièrement (×0)."""
    if action == "unmark":
        if not ep["vu"] and not ep["nb_vues"]:
            return False
        _set_episode(ep["id"], False)
    elif action == "remove":
        if not ep["vu"] and not ep["nb_vues"]:
            return False
        nb = (ep["nb_vues"] or 0) - 1
        if nb <= 0:
            db.run("UPDATE episodes SET vu = 0, nb_vues = 0, derniere_vue = NULL "
                   "WHERE id = ?", (ep["id"],))
        else:
            db.run("UPDATE episodes SET nb_vues = ? WHERE id = ?", (nb, ep["id"]))
    elif action == "seen":
        # Marquage simple : garantit ×1, sans gonfler le compteur si déjà vu.
        if ep["vu"]:
            return False
        db.run("UPDATE episodes SET vu = 1, "
               "nb_vues = CASE WHEN nb_vues < 1 THEN 1 ELSE nb_vues END, "
               "derniere_vue = ? WHERE id = ?", (jour, ep["id"]))
    else:  # revu (marque ou +1)
        nb = (ep["nb_vues"] or 0) + 1 if ep["vu"] else 1
        # Revu un jour plus ancien que le dernier visionnage : celui-ci reste.
        db.run("UPDATE episodes SET vu = 1, nb_vues = ?, "
               "derniere_vue = NULLIF(MAX(COALESCE(derniere_vue, ''), ?), '') WHERE id = ?",
               (nb, jour or "", ep["id"]))
    return True


@bp.post("/episode/<int:ep_id>/toggle")
@auth.login_required
def toggle_episode(ep_id):
    """Action sur un épisode : ``revu`` (marque / +1) ou ``remove`` (-1)."""
    ep = db.q1("SELECT id, titre_id, vu, nb_vues, nom, saison, numero "
               "FROM episodes WHERE id = ?", (ep_id,))
    if not ep or not _owns(ep["titre_id"]):
        return jsonify(error="Épisode introuvable."), 404
    return _action_episode(ep["titre_id"], ep)


def _action_episode(titre_id, ep):
    """Applique l'action demandée à un épisode, journalise, et renvoie la
    progression de la série + un jeton « Annuler »."""
    corps = request.get_json(silent=True) or {}
    action = corps.get("action", "revu")
    if action not in EP_ACTIONS:
        return jsonify(error="Action inconnue."), 400
    try:
        jour = _jour_vu(corps)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    lot = undo.Lot()
    with db.ensemble():
        # Journal seulement si l'épisode a vraiment changé (un « seen » sur un
        # épisode déjà vu ne crée plus de doublon dans l'historique).
        _marquer(titre_id, [ep], action, lot, jour, detail=True)
    return _fait(titre_id, lot, serie=_progression(titre_id))


def _marquer(titre_id, eps, action, lot, jour, detail=False):
    """Marque des épisodes et remet le statut de la série à jour ; retient de quoi
    annuler. ``detail`` : une ligne de journal par épisode. Voir ou revoir un
    épisode ramène dans « Reprendre » une série mise de côté ou abandonnée.
    Renvoie le nombre d'épisodes changés."""
    lot.episodes(titre_id, {e["id"] for e in eps})
    lot.colonnes("titres", titre_id, ["statut", "rangement", "rangement_le"])
    touches = 0
    for e in eps:
        if not _apply_ep(e, action, jour):
            continue
        if detail and action in ("seen", "revu"):
            _noter_journal(lot, titre_id, "episode", _ep_label(e), jour, touches)
        elif detail:             # décoché : toutes ses lignes ; un visionnage de moins : la dernière
            code = _ep_label({**e, "nom": None})
            _oublier(lot, titre_id, "type = 'episode' AND (label = ? OR label LIKE ?)",
                     (code, code + " %"), une=action == "remove")
        touches += 1
    if touches and action in ("seen", "revu"):
        db.run("UPDATE titres SET rangement = NULL WHERE id = ?", (titre_id,))
    _refresh_serie_statut(titre_id)
    return touches


@bp.post("/title/<int:titre_id>/episode/<int:saison>/<int:numero>/toggle")
@auth.login_required
def toggle_episode_num(titre_id, saison, numero):
    """Comme ci-dessus mais repéré par (saison, numéro) — utile après un ajout
    depuis l'aperçu, où le front ne connaît pas encore l'id local de l'épisode."""
    if not _owns(titre_id):
        return jsonify(error="Épisode introuvable."), 404
    ep = db.q1(
        "SELECT id, vu, nb_vues, nom, saison, numero FROM episodes "
        "WHERE titre_id = ? AND saison = ? AND numero = ?",
        (titre_id, saison, numero),
    )
    if not ep:
        return jsonify(error="Épisode introuvable."), 404
    return _action_episode(titre_id, ep)


@bp.post("/title/<int:titre_id>/mark-upto")
@auth.login_required
def mark_upto(titre_id):
    """« Vu jusqu'ici » : marque vus tous les épisodes déjà diffusés jusqu'à
    (saison, numéro) inclus qui ne l'étaient pas encore."""
    if not _owns(titre_id):
        return jsonify(error="Titre introuvable."), 404
    data = request.get_json(silent=True) or {}
    try:
        cible = (int(data["saison"]), int(data["numero"]))
    except (KeyError, TypeError, ValueError):
        return jsonify(error="Épisode invalide."), 400
    try:
        jour = _jour_vu(data)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    eps = [e for e in _episodes_serie(titre_id)
           if e["diffuse"] and not e["vu"] and (e["saison"], e["numero"]) <= cible]
    if not eps:
        return jsonify(error="Rien à marquer : tout est déjà vu jusqu'ici."), 400
    lot = undo.Lot()
    with db.ensemble():
        _marquer(titre_id, eps, "seen", lot, jour, detail=True)
    return _fait(titre_id, lot, touches=len(eps), serie=_progression(titre_id))


@bp.post("/title/<int:titre_id>/suite")
@auth.login_required
def mark_suite(titre_id):
    """« J'en ai vu 5 hier soir » : marque les ``nombre`` prochains épisodes, au jour
    ``date`` (AAAA-MM-JJ, aujourd'hui par défaut). Série déjà vue en entier : ce
    sont les prochains à revoir."""
    if not _owns(titre_id):
        return jsonify(error="Titre introuvable."), 404
    data = request.get_json(silent=True) or {}
    try:
        nombre = int(data.get("nombre"))
    except (TypeError, ValueError):
        nombre = 0
    if nombre < 1:
        return jsonify(error="Indique combien d'épisodes."), 400
    try:
        jour = _jour_vu(data)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    diffuses = [e for e in _episodes_serie(titre_id) if e["diffuse"]]
    eps, action = [e for e in diffuses if not e["vu"]], "seen"
    if not eps and diffuses:
        maxi = max(e["nb_vues"] or 0 for e in diffuses)
        eps, action = [e for e in diffuses if (e["nb_vues"] or 0) < maxi] or diffuses, "revu"
    eps = eps[:nombre]
    if not eps:
        return jsonify(error="Aucun épisode déjà diffusé à marquer."), 400
    lot = undo.Lot()
    with db.ensemble():
        touches = _marquer(titre_id, eps, action, lot, jour, detail=True)
    return _fait(titre_id, lot, touches=touches, serie=_progression(titre_id),
                 premier=[eps[0]["saison"], eps[0]["numero"]], dernier=[eps[-1]["saison"], eps[-1]["numero"]])


def _progression(titre_id):
    """Progression à jour d'une série (statut, épisodes vus/total, prochain
    épisode) : le front rafraîchit une carte sans recharger toute la fiche."""
    from routes.library import annotate_series_progress
    row = db.q1("SELECT id, type, statut FROM titres WHERE id = ?", (titre_id,))
    if not row:
        return None
    annotate_series_progress([row])
    return {k: row.get(k) for k in ("statut", "rangement", "vus_ep", "total_ep", "next_saison",
                                    "next_numero", "next_nom", "next_duree", "revoit",
                                    "a_venir", "nb_vues")}


def _ep_label(ep):
    """Libellé d'un épisode pour le journal : « S02E05 — Le sentier »."""
    code = f"S{ep['saison']:02d}E{ep['numero']:02d}"
    return code + (f" — {ep['nom']}" if ep.get("nom") else "")


def _mark_action(body):
    """Détermine l'action de marquage groupé (saison/série) à partir du corps.
    Rétrocompatible : ``vu:true`` → « seen » (marque sans gonfler), ``vu:false``
    → « unmark »."""
    body = body or {}
    if "action" in body:
        return body["action"]
    return "seen" if body.get("vu", True) else "unmark"


def _episodes_serie(titre_id):
    """Tous les épisodes d'une série, triés, avec le drapeau ``diffuse``."""
    return sync.flag_diffuses(db.q(
        "SELECT id, saison, numero, nom, vu, nb_vues, date_diff FROM episodes "
        "WHERE titre_id = ? ORDER BY saison, numero", (titre_id,)))


def _mark_groupe(titre_id, saison=None):
    """Marquage groupé d'une saison (``saison``) ou de toute la série."""
    serie = db.q1("SELECT type FROM titres WHERE id = ? AND compte_id = ?",
                  (titre_id, auth.compte_courant_id()))
    if not serie:
        return jsonify(error="Titre introuvable."), 404
    if serie["type"] != "serie":
        return jsonify(error="Ce titre est un film : enregistre plutôt un visionnage."), 400
    corps = request.get_json(silent=True)
    action = _mark_action(corps)
    if action not in EP_ACTIONS:
        return jsonify(error="Action inconnue."), 400
    try:
        jour = _jour_vu(corps)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    eps = [e for e in _episodes_serie(titre_id) if saison is None or e["saison"] == saison]
    if action in ("seen", "revu"):
        # On ne coche que ce qui est déjà sorti : les épisodes à venir restent
        # à voir et reviendront dans « Reprendre » à leur sortie.
        eps = [e for e in eps if e["diffuse"]]
        if not eps:
            return jsonify(error="Aucun épisode déjà diffusé à marquer."), 400
    lot = undo.Lot()
    with db.ensemble():
        touches = marquer_groupe(titre_id, eps, action, lot, saison, jour)
    return _fait(titre_id, lot if touches else undo.Lot(), touches=touches,
                 serie=_progression(titre_id))


def marquer_groupe(titre_id, eps, action, lot, saison=None, jour=None):
    """Marque des épisodes (toute la série, ou une saison), note l'historique et
    de quoi annuler dans ``lot``. Renvoie le nombre d'épisodes changés."""
    touches = _marquer(titre_id, eps, action, lot, jour)
    if touches and action in ("seen", "revu"):
        _noter_journal(lot, titre_id, "serie" if saison is None else "saison",
                       "Série entière" if saison is None else f"Saison {saison}", jour)
    elif touches and action == "remove":
        _oublier(lot, titre_id, "type = ?" if saison is None else "type = ? AND label = ?",
                 ("serie",) if saison is None else ("saison", f"Saison {saison}"), une=True)
    elif touches:
        _oublier(lot, titre_id, "type != 'film'" if saison is None else "(label = ? OR label LIKE ?)",
                 () if saison is None else (f"Saison {saison}", f"S{saison:02d}E%"))
    return touches


@bp.post("/title/<int:titre_id>/season/<int:saison>/mark")
@auth.login_required
def mark_season(titre_id, saison):
    """Marque une saison entière : seen (×1), revu (+1), remove (-1) ou unmark."""
    return _mark_groupe(titre_id, saison)


@bp.post("/title/<int:titre_id>/mark")
@auth.login_required
def mark_series(titre_id):
    """Marque la série entière : seen (×1), revu (+1), remove (-1) ou unmark."""
    return _mark_groupe(titre_id)


def _refresh_serie_statut(titre_id):
    """Ajuste le statut de la série selon la progression des épisodes DÉJÀ
    DIFFUSÉS : vue quand tout ce qui est sorti est vu (une saison annoncée ne la
    garde pas « en cours »). Sans effet sur un film."""
    eps = _episodes_serie(titre_id)
    diffuses = [e for e in eps if e["diffuse"]]
    if diffuses and all(e["vu"] for e in diffuses):
        statut = "vu"
    elif any(e["vu"] for e in eps):
        statut = "en_cours"
    else:
        statut = "a_voir"
    db.run("UPDATE titres SET statut = ? WHERE id = ? AND type = 'serie'",
           (statut, titre_id))
