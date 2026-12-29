"""Propositions : Swipe, « Pas intéressé », et que regarder après une série finie."""
import random
from datetime import date
from functools import partial

from flask import Blueprint, jsonify, request

import auth
import db
import genres as genres_fr
from context import get_tmdb
from routes.discover import POOL, _bases_perso, _discover_mes_plateformes
from routes.library import annotate_cards, carte_cols, sans_resumes
from services import propositions, statistics
from services.donnees import image_sure
from tmdb import TMDBError

bp = Blueprint("propositions", __name__, url_prefix="/api")

TYPES = ("film", "serie")


# ------------------------------------------------------------ « Pas intéressé »
def _titre_demande():
    """{tmdb_id, type, titre, affiche} du corps de la requête, ou None."""
    d = request.get_json(silent=True) or {}
    try:
        tmdb_id = int(d.get("tmdb_id"))
    except (TypeError, ValueError):
        return None
    if d.get("type") not in TYPES:
        return None
    return {"tmdb_id": tmdb_id, "type": d["type"], "titre": str(d.get("titre") or "")[:300] or None,
            "affiche": image_sure(d.get("affiche")), "raison": d.get("raison") or "non"}


@bp.get("/ecartes")
@auth.login_required
def liste_ecartes():
    """Les titres refusés (« Pas intéressé »), du plus récent au plus ancien."""
    return jsonify(titres=db.q(
        "SELECT tmdb_id, type, titre, affiche, cree FROM ecartes "
        "WHERE compte_id = ? AND raison = 'non' ORDER BY cree DESC, id DESC",
        (auth.compte_courant_id(),)))


@bp.post("/ecartes")
@auth.login_required
def ecarter():
    """Ne plus proposer un titre : ``raison`` = ``non`` (refusé) ou ``passe`` (Swipe)."""
    titre = _titre_demande()
    if not titre or titre["raison"] not in ("non", "passe"):
        return jsonify(error="Titre invalide."), 400
    propositions.ecarter(auth.compte_courant_id(), titre, titre["raison"])
    return jsonify(ok=True)


@bp.post("/ecartes/remettre")
@auth.login_required
def remettre():
    """Annule un « Pas intéressé » (ou un passage dans Swipe)."""
    titre = _titre_demande()
    if not titre:
        return jsonify(error="Titre invalide."), 400
    propositions.remettre(auth.compte_courant_id(), titre["tmdb_id"], titre["type"])
    return jsonify(ok=True)


# ----------------------------------------------------------------------- Swipe
PAR_LOT = 20
_ESSAIS = 3          # tirages au plus, si presque tout est déjà connu


def _tirage(tmdb, medias, mes):
    """Appels TMDB d'un tirage : ce qui ressemble à ce que j'ai aimé, des titres
    connus et des titres bien notés. Avec ``mes`` : seulement mes plateformes."""
    appels, sortis = [], date.today().isoformat()
    for media in medias:
        connus = dict(media=media, sort_by="popularity.desc", vote_count_gte=200, jusqu_a=sortis)
        notes = dict(media=media, sort_by="vote_average.desc", vote_count_gte=800, jusqu_a=sortis)
        if mes:
            appels += [partial(_discover_mes_plateformes, tmdb, dict(connus, page=random.randint(1, 6))),
                       partial(_discover_mes_plateformes, tmdb, dict(notes, page=random.randint(1, 6)))]
            continue
        for base in _bases_perso(media, limit=3 if len(medias) == 1 else 2):
            appels.append(partial(tmdb.recommendations, media, base["tmdb_id"], page=random.randint(1, 2)))
        appels += [partial(tmdb.discover, **connus, page=random.randint(1, 10)),
                   partial(tmdb.discover, **notes, page=random.randint(1, 10))]
    return appels


@bp.get("/swipe")
@auth.login_required
def swipe():
    """Un paquet de titres à trier : ni dans ma bibliothèque, ni refusés, ni passés
    récemment. ``type`` = film, serie ou tout ; ``mes=1`` = mes plateformes."""
    cid = auth.compte_courant_id()
    typ = request.args.get("type")
    medias = {"film": ["movie"], "serie": ["tv"]}.get(typ, ["movie", "tv"])
    mes = request.args.get("mes") == "1"
    tmdb = get_tmdb()
    caches = propositions.a_cacher(cid, "tout") | propositions.passes(cid)
    aujourd_hui = date.today().isoformat()
    out, erreur = [], None
    for _ in range(_ESSAIS):
        appels = _tirage(tmdb, medias, mes)
        # _discover_mes_plateformes attend elle-même POOL : appelée ici directement,
        # sinon les tâches s'attendraient entre elles.
        taches = [None if mes else POOL.submit(a) for a in appels]
        paquets = []
        for appel, tache in zip(appels, taches):
            try:
                r = tache.result() if tache else appel()
            except TMDBError as exc:
                erreur = erreur or exc
                continue
            if isinstance(r, dict):
                if r.get("sans_plateformes"):
                    return jsonify(results=[], sans_plateformes=True)
                r = r["results"]
            r = [it for it in propositions.garder(r, caches)
                 if it.get("affiche") and (it.get("date_sortie") or "") <= aujourd_hui]
            random.shuffle(r)
            paquets.append(r)
        # Une source après l'autre : films et séries, connus et recommandés se mélangent.
        for rang in range(max((len(p) for p in paquets), default=0)):
            for p in paquets:
                if rang < len(p) and (p[rang]["tmdb_id"], p[rang]["type"]) not in caches:
                    caches.add((p[rang]["tmdb_id"], p[rang]["type"]))
                    out.append(p[rang])
        if len(out) >= PAR_LOT:
            break
    if not out and erreur:
        return jsonify(error=str(erreur)), 502
    return jsonify(results=sans_resumes(out[:PAR_LOT * 2]))


# --------------------------------------------- « Et maintenant ? » (série finie)
@bp.get("/title/<int:titre_id>/et-maintenant")
@auth.login_required
def et_maintenant(titre_id):
    """Trois séries qui ressemblent à celle qu'on vient de finir : d'abord celles de
    « À voir » (recommandées par TMDB, puis de même genre), puis des nouvelles.

    ``finie`` : la série est vraiment terminée (plus de tournage d'après TMDB), pas
    seulement à jour ; ``temps`` : ce qu'on y a passé."""
    cid = auth.compte_courant_id()
    t = db.q1("SELECT id, tmdb_id, type, titre, genres FROM titres WHERE id = ? AND compte_id = ?",
              (titre_id, cid))
    if not t or t["type"] != "serie":
        return jsonify(error="Série introuvable."), 404
    recos, finie = [], False
    if t["tmdb_id"]:
        tmdb = get_tmdb()
        fiche = POOL.submit(tmdb.tv, t["tmdb_id"])
        for tache in [POOL.submit(tmdb.recommendations, "tv", t["tmdb_id"], page=p) for p in (1, 2)]:
            try:
                recos += tache.result()
            except TMDBError:
                pass            # sans TMDB, il reste les séries « À voir » du même genre
        try:
            finie = fiche.result()["en_cours"] is False
        except TMDBError:
            pass                # on ne sait pas : rien à fêter
    rang = {it["tmdb_id"]: i for i, it in reversed(list(enumerate(recos)))}
    genres = set(genres_fr.normaliser(db.jload(t["genres"], [])))
    a_voir = annotate_cards(db.q(
        f"SELECT {carte_cols()} FROM titres WHERE compte_id = ? AND type = 'serie' AND statut = 'a_voir' "
        "AND id != ? AND (date_sortie IS NULL OR date_sortie <= ?)",
        (cid, titre_id, date.today().isoformat())))
    proches = sorted((s for s in a_voir if s["tmdb_id"] in rang), key=lambda s: rang[s["tmdb_id"]])
    # Même genre : au moins deux genres en commun (un seul si la série n'en a qu'un).
    commun = {s["id"]: len(genres & set(s["genres"])) for s in a_voir}
    voisines = sorted((s for s in a_voir if s["tmdb_id"] not in rang and genres
                       and commun[s["id"]] >= min(2, len(genres))),
                      key=lambda s: (-commun[s["id"]], -(s["note_tmdb"] or 0)))
    connues = propositions.a_cacher(cid, "tout")
    nouvelles, deja = [], set()
    for it in propositions.garder(recos, connues):
        if it["tmdb_id"] not in deja and it.get("affiche"):
            deja.add(it["tmdb_id"])
            nouvelles.append(it)
    # Deux « voisines » au plus : il reste une place pour une vraie ressemblance.
    choix = (proches + voisines[:2] + nouvelles + voisines[2:])[:3]
    return jsonify(titre=t["titre"], results=sans_resumes(choix), finie=finie,
                   temps=statistics.temps_serie(titre_id))
