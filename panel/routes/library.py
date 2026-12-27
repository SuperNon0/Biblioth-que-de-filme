"""Bibliothèque : recherche TMDB, ajout, listing filtré, statuts.

Le cœur de l'app : chercher un titre, l'ajouter, lister sa collection avec
tris/filtres, changer le statut ou le favori, supprimer.
"""
import json
import logging
import threading
import time
import unicodedata
from datetime import date, timedelta

from flask import Blueprint, jsonify, request

import auth
import db
import genres as genres_fr
import settings_store
from context import get_tmdb
from services import memo, propositions, sync, undo
from tmdb import TMDBError, canon_platform

bp = Blueprint("library", __name__, url_prefix="/api")
log = logging.getLogger("cinetheque.library")

STATUTS = {"vu", "a_voir", "en_cours"}
RANGEMENTS = ("cote", "abandon", "actif")
TRIS = {
    "ajout": "date_ajout DESC",
    "titre": "titre COLLATE NOCASE ASC",     # affiné par _alphabet (accents)
    "annee": "annee DESC",
    "note": "note_tmdb DESC",
}


# Colonnes d'une CARTE (grilles bibliothèque/listes, MCP). La fiche complète
# (casting, équipe, résumé, plateformes…) se charge à l'ouverture via
# /api/title/<id> : renvoyer `SELECT *` faisait ~6 Ko par titre, soit ~3 Mo
# pour une bibliothèque de 500 titres à chaque affichage sur téléphone.
CARTE_COLS = ("id", "tmdb_id", "type", "titre", "annee", "affiche", "note_tmdb",
              "genres", "statut", "favori", "date_ajout", "nb_saisons", "date_sortie", "duree")


def carte_cols(alias=""):
    """Liste SQL des colonnes de carte (préfixées par l'alias de table)."""
    return ", ".join(f"{alias}{c}" for c in CARTE_COLS)


def sans_accents(texte):
    """« Élite » → « elite » : SQLite ne connaît que les lettres sans accent."""
    return "".join(c for c in unicodedata.normalize("NFD", str(texte or "").lower())
                   if not unicodedata.combining(c))


def _row(t):
    """Sérialise une ligne de titre pour le front (genres regroupés en français)."""
    t["genres"] = genres_fr.normaliser(db.jload(t.get("genres"), []))
    if "plateformes" in t:
        t["plateformes"] = db.jload(t.get("plateformes"), [])
    t["favori"] = bool(t.get("favori"))
    return t


# Modes d'accès « inclus » dans un abonnement (sans achat ni location).
MODES_INCLUS = {"Abonnement", "Gratuit", "Avec pubs", ""}


def mes_plateformes():
    """Noms canoniques (minuscules) des plateformes auxquelles on est abonné."""
    return {canon_platform(n).lower() for n in settings_store.get("mes_plateformes") or []}


def plateformes_incluses(plateformes, mes):
    """MES plateformes où le titre est inclus : [{nom, logo}], sans doublon."""
    out = {}
    for p in plateformes or []:
        nom = canon_platform(p.get("nom"))
        if nom and nom.lower() in mes and p.get("mode", "") in MODES_INCLUS:
            out.setdefault(nom.lower(), {"nom": nom, "logo": p.get("logo")})
    return list(out.values())


def annotate_cards(rows):
    """Prépare des lignes de titres pour les cartes : genres décodés, « vu ×N »
    des films (nombre de visionnages), progression des séries, date du dernier
    visionnage (``vu_le``) et badge de la plateforme où le titre est inclus dans
    mes abonnements."""
    out = [_row(r) for r in rows]
    film_ids = [r["id"] for r in out if r["type"] == "film"]
    vues = {}
    if film_ids:
        marks = ",".join("?" * len(film_ids))
        # Date du visionnage, pas celle de sa saisie : un film noté « vu le
        # 3 mars » disait « Vu le » jour où on l'avait noté.
        for v in db.q(f"""SELECT titre_id, COUNT(*) AS n, MAX(date) AS dernier
                          FROM visionnages WHERE titre_id IN ({marks})
                          GROUP BY titre_id""", film_ids):
            vues[v["titre_id"]] = v
    # Progression + prochain épisode des séries (barre + « où j'en suis »).
    annotate_series_progress(out)
    for row in out:
        if row["type"] == "film":
            v = vues.get(row["id"]) or {}
            row["nb_vues"] = v.get("n", 0)
            if v.get("dernier"):
                row["vu_le"] = v["dernier"]
    mes = mes_plateformes()
    if mes and out:
        ids = [r["id"] for r in out]
        plats = {}
        for i in range(0, len(ids), 500):  # limite de variables SQLite
            lot = ids[i:i + 500]
            for p in db.q(f"SELECT id, plateformes FROM titres WHERE id IN "
                          f"({','.join('?' * len(lot))})", lot):
                plats[p["id"]] = p["plateformes"]
        for row in out:
            d = plateformes_incluses(db.jload(plats.get(row["id"]), []), mes)
            if d:
                row["dispo"] = d[0]
                if len(d) > 1:           # pour le filtre par plateforme
                    row["dispos"] = [p["nom"] for p in d]
    return out


def _mark_seen(titre_id, typ, lot=None, sans_date=False):
    """Fait qu'un titre marqué « vu » compte dans les statistiques.

    - Film : ajoute un visionnage daté d'aujourd'hui s'il n'y en a aucun ; avec
      ``sans_date`` (« déjà vu » dans Swipe), un visionnage sans date, hors du
      journal. Les re-visionnages s'ajoutent depuis la fiche.
    - Série : marque tous les épisodes comme vus (comptent dans le temps passé).

    ``lot`` (facultatif) retient de quoi annuler ces changements.
    """
    lot = lot or undo.Lot()
    if typ == "film":
        if not db.q1("SELECT 1 FROM visionnages WHERE titre_id = ? LIMIT 1", (titre_id,)):
            lot.ajoute("visionnages", db.run(
                "INSERT OR IGNORE INTO visionnages (titre_id, date, cree) VALUES (?,?,?)",
                (titre_id, None if sans_date else time.strftime("%Y-%m-%d"), int(time.time()))))
            if not sans_date:
                lot.ajoute("journal", db.log_event(titre_id, "film"))
    else:
        lot.episodes(titre_id)
        # Épisodes déjà diffusés seulement : une saison à venir cochée d'avance
        # ne reviendrait jamais dans « Reprendre » à sa sortie.
        db.run(f"""UPDATE episodes SET vu = 1,
                   nb_vues = CASE WHEN nb_vues < 1 THEN 1 ELSE nb_vues END
                   WHERE titre_id = ? AND {sync.ep_diffuse_sql()}""", (titre_id,))


# Une série en cours sans épisode vu depuis ce délai se range dans « À reprendre
# un jour » ; un nouvel épisode vu la ramène dans « Reprendre ».
JOURS_PAUSE = 60


def _rangement(serie, prochain, vu_le):
    """Où ranger une série en cours : None (je la regarde), ``cote`` ou ``abandon``.

    Un choix fait à la main l'emporte. Sinon, elle est mise de côté après deux mois
    sans épisode vu, sauf si le prochain épisode vient de sortir (nouvelle saison),
    si elle vient d'être ajoutée ou reprise (« Reprendre » : ``actif``)."""
    if serie["statut"] != "en_cours":
        return None
    if serie["rangement"] in ("cote", "abandon"):
        return serie["rangement"]
    reperes = [vu_le, (prochain or {}).get("date_diff") or ""]
    for ts in (serie["date_ajout"], serie["rangement_le"] if serie["rangement"] == "actif" else None):
        if ts:
            reperes.append(date.fromtimestamp(ts).isoformat())
    return "cote" if max(reperes) < (date.today() - timedelta(days=JOURS_PAUSE)).isoformat() else None


def annotate_series_progress(rows):
    """Ajoute à des lignes de séries : progression (``total_ep``/``vus_ep``),
    prochain épisode (``next_saison``/``next_numero``) — pour « où j'en suis » — et
    ``rangement`` (``cote`` ou ``abandon``) si elle n'est plus regardée.

    Le « prochain épisode » gère aussi le **re-visionnage** : s'il ne reste aucun
    épisode non vu, on propose le premier épisode **moins revu que le maximum**
    (``revoit=True``), pour pouvoir enchaîner une série déjà vue."""
    ids = [r["id"] for r in rows if r.get("type") == "serie"]
    if not ids:
        return rows
    marks = ",".join("?" * len(ids))
    eps_by = {}
    for e in db.q(f"""SELECT titre_id, saison, numero, nom, duree, vu, nb_vues, date_diff,
                             derniere_vue
                      FROM episodes WHERE titre_id IN ({marks})
                      ORDER BY titre_id, saison, numero""", ids):
        eps_by.setdefault(e["titre_id"], []).append(e)
    series = {s["id"]: s for s in db.q(
        f"SELECT id, statut, rangement, rangement_le, date_ajout FROM titres WHERE id IN ({marks})", ids)}
    today = date.today().isoformat()
    for r in rows:
        if r.get("type") != "serie":
            continue
        tous = eps_by.get(r["id"])
        if not tous:
            continue
        # Progression sur les épisodes DÉJÀ DIFFUSÉS : une saison annoncée ne
        # fait pas d'une série terminée une série « en cours ».
        eps = [e for e in sync.flag_diffuses(tous, today) if e["diffuse"]]
        if len(eps) < len(tous):
            r["a_venir"] = len(tous) - len(eps)
        if not eps:
            continue
        total = len(eps)
        vus = sum(1 for e in eps if e["vu"])
        vu_le = max((e["derniere_vue"] or "" for e in eps if e["vu"]), default="")
        if vu_le:
            r["vu_le"] = vu_le
        maxi = max((e["nb_vues"] or 0) for e in eps)
        mini = min((e["nb_vues"] or 0) for e in eps)
        r["total_ep"] = total
        r["vus_ep"] = vus
        # Prochain épisode : d'abord un non-vu (1er visionnage) ; sinon, le
        # premier moins revu que le max (re-visionnage en cours).
        nxt = next((e for e in eps if not e["vu"]), None)
        if nxt is None and maxi > 0:
            nxt = next((e for e in eps if (e["nb_vues"] or 0) < maxi), None)
            if nxt is not None:
                r["revoit"] = True
        if nxt is not None:
            r["next_saison"] = nxt["saison"]
            r["next_numero"] = nxt["numero"]
            r["next_nom"] = nxt["nom"]
            r["next_duree"] = nxt["duree"]
        rangement = _rangement(series[r["id"]], nxt, vu_le)
        if rangement:
            r["rangement"] = rangement
        # Prochaine diffusion annoncée (saison à venir) : date du 1er épisode.
        futur = next((e for e in tous if e.get("date_diff") and e["date_diff"] > today), None)
        if futur is not None:
            r["prochaine_diffusion"] = {"saison": futur["saison"], "numero": futur["numero"],
                                        "date": futur["date_diff"]}
        # Série entièrement vue N fois (min des revisionnages) → « ↻ ×N ».
        if total and vus >= total:
            r["nb_vues"] = mini
    return rows


def sans_resumes(items):
    """Retire les résumés des affiches (accueil, Découvrir, Swipe) : aucun de ces
    écrans ne les montre, et ils faisaient la moitié de la réponse. Claude, lui,
    les garde : ils l'aident à conseiller un titre."""
    if not auth.appel_interne():
        for it in items:
            it.pop("resume", None)
    return items


def annotate_library(items):
    """Ajoute le statut local + l'id aux résultats TMDB déjà en bibliothèque.

    Permet au front d'afficher le badge de statut sur les cartes et le menu
    rapide (« déjà dans ta bibliothèque : … »).
    """
    if not items:
        return items
    lib = {(r["tmdb_id"], r["type"]): r for r in db.q(
        """SELECT id, tmdb_id, type, statut, date_ajout,
                  favori, (SELECT COUNT(*) FROM visionnages v WHERE v.titre_id = t.id) AS nb_vues,
                  (SELECT MAX(date) FROM visionnages v WHERE v.titre_id = t.id) AS vu_le
           FROM titres t WHERE tmdb_id IS NOT NULL AND compte_id = ?""",
        (auth.compte_courant_id(),))}
    for it in items:
        row = lib.get((it.get("tmdb_id"), it.get("type")))
        if row:
            it["statut"] = row["statut"]
            it["local_id"] = row["id"]
            it["nb_vues"] = row["nb_vues"]
            it["date_ajout"] = row["date_ajout"]
            it["favori"] = bool(row["favori"])
            it["vu_le"] = row["vu_le"]
    # Progression des séries (X/Y, prochain épisode, re-visionnage) sur TOUS les
    # écrans qui affichent des résultats TMDB (suggestions, découverte, similaires,
    # sagas, page acteur…), pour que le menu rapide montre « En cours » et
    # « Épisode suivant » partout. annotate_series_progress attend la clé « id ».
    in_lib = [it for it in items if it.get("local_id")]
    for it in in_lib:
        it["id"] = it["local_id"]
    annotate_series_progress(in_lib)
    for it in in_lib:
        it.pop("id", None)
    return items


@bp.get("/search")
@auth.login_required
def search():
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify(results=[])
    try:
        # annotate_library annote aussi la progression des séries (X/Y, prochain
        # épisode) → le menu rapide « épisode suivant » marche depuis la recherche.
        items = annotate_library(get_tmdb().search(query))
    except TMDBError as exc:
        return jsonify(error=str(exc)), 502
    return jsonify(results=items)


@bp.get("/library")
@auth.login_required
@memo.lecture
def library():
    """Liste la bibliothèque avec filtres (statut, type, genre) et tri."""
    where, params = ["compte_id = ?"], [auth.compte_courant_id()]
    statut = request.args.get("statut")
    if statut in STATUTS:
        where.append("statut = ?")
        params.append(statut)
    typ = request.args.get("type")
    if typ in ("film", "serie"):
        where.append("type = ?")
        params.append(typ)
    genre = request.args.get("genre")
    if genre:
        # « Action » retrouve aussi les séries classées « Action & Adventure ».
        noms = genres_fr.variantes(genre)
        where.append("(" + " OR ".join("genres LIKE ?" for _ in noms) + ")")
        params.extend(f'%"{g}"%' for g in noms)
    if request.args.get("favori") == "1":
        where.append("favori = 1")
    tri = request.args.get("tri", "ajout")
    order = TRIS.get(tri, TRIS["ajout"])
    rows = db.q(
        f"SELECT {carte_cols()} FROM titres WHERE {' AND '.join(where)} ORDER BY {order}",
        params,
    )
    recherche = sans_accents(request.args.get("q", "").strip())
    if recherche:
        rows = [r for r in rows if recherche in sans_accents(r["titre"])]
    if tri == "titre":
        rows.sort(key=lambda r: sans_accents(r["titre"]))     # « Élite » avec les E, pas après Z
    return {"titres": annotate_cards(rows)}


@bp.get("/library/genres")
@auth.login_required
@memo.lecture
def library_genres():
    """Genres présents dans la bibliothèque (regroupés, en français), avec le
    nombre de titres de chacun : sert au filtre « Genre » de la bibliothèque."""
    compte = {}
    for r in db.q("SELECT genres FROM titres WHERE compte_id = ?", (auth.compte_courant_id(),)):
        for g in genres_fr.normaliser(db.jload(r["genres"], [])):
            compte[g] = compte.get(g, 0) + 1
    out = [{"nom": g, "n": n} for g, n in compte.items()]
    out.sort(key=lambda x: (-x["n"], x["nom"]))
    return {"genres": out}


@bp.post("/library")
@auth.login_required
def add():
    """Ajoute un titre depuis TMDB (par tmdb_id + type) à la bibliothèque."""
    data = request.get_json(silent=True) or {}
    tmdb_id, typ = data.get("tmdb_id"), data.get("type")
    statut = data.get("statut", "a_voir")
    if typ not in ("film", "serie") or not tmdb_id:
        return jsonify(error="Titre invalide."), 400
    if statut not in STATUTS:
        return jsonify(error="Statut invalide (a_voir, en_cours ou vu)."), 400
    sans_date = bool(data.get("sans_date"))   # « déjà vu », on ne sait plus quand
    tmdb = get_tmdb()
    try:
        detail = tmdb.movie(tmdb_id) if typ == "film" else tmdb.tv(tmdb_id)
    except TMDBError as exc:
        return jsonify(error=str(exc)), 502
    cid = auth.compte_courant_id()
    lot = undo.Lot()
    existant = db.q1("SELECT id FROM titres WHERE compte_id = ? AND tmdb_id = ? AND type = ?",
                     (cid, tmdb_id, typ))
    if existant:
        lot.colonnes("titres", existant["id"], ["statut"])
    titre_id = sync.upsert_titre(detail, statut, cid)
    if not existant:
        lot.ajoute("titres", titre_id)  # « Annuler » retire le titre ajouté
    # Applique le statut choisi même si le titre existait déjà (upsert ne le
    # change pas à la mise à jour) — utile depuis le menu rapide. Sans statut
    # explicite, un titre déjà présent garde le sien : « ajoute Inception »
    # ne doit pas remettre « à voir » un film déjà vu.
    if "statut" in data:
        db.run("UPDATE titres SET statut = ? WHERE id = ?", (statut, titre_id))
    if typ == "serie":
        # Les épisodes (un appel TMDB par saison) se remplissent en arrière-plan
        # pour que l'ajout réponde instantanément, même pour les longues séries.
        if existant and statut == "vu" and "statut" in data:
            # Ses épisodes sont déjà là : marqués tout de suite, pour que
            # « Annuler » sache les remettre comme avant.
            with db.ensemble():
                _mark_seen(titre_id, typ, lot)
        _sync_episodes_bg(tmdb, titre_id, tmdb_id, detail.get("saisons", []), statut)
    elif statut == "vu":
        with db.ensemble():
            _mark_seen(titre_id, typ, lot if existant else None, sans_date)
    return _reponse(titre_id, lot, id=titre_id)


def _reponse(titre_id, lot, **plus):
    from routes.titles import _fait   # import local : les deux modules se citent
    return _fait(titre_id, lot, **plus)


def _sync_episodes_bg(tmdb, titre_id, tmdb_id, saisons, statut):
    """Remplit les épisodes d'une série dans un thread détaché (non bloquant).

    Le client TMDB et ``db`` ne dépendent pas du contexte de requête : on peut
    donc travailler hors requête. La fiche affiche « chargement… » tant que
    ``sync.is_syncing`` est vrai.
    """
    from datetime import date

    sync.mark_syncing(titre_id)

    def worker():
        try:
            sync.sync_episodes(titre_id, tmdb, tmdb_id, saisons)
            # Baseline anti-spam : les épisodes déjà diffusés ne déclenchent pas
            # de notification « nouvel épisode ». Seuls les futurs le feront.
            db.run("UPDATE episodes SET notifie=1 WHERE titre_id=? AND "
                   "date_diff IS NOT NULL AND date_diff <= ?",
                   (titre_id, date.today().isoformat()))
            if statut == "vu":
                _mark_seen(titre_id, "serie")
                db.run("UPDATE titres SET statut='vu' WHERE id=?", (titre_id,))
        except TMDBError:
            pass  # les épisodes se compléteront à l'ouverture de la fiche
        except Exception as exc:  # noqa: BLE001 - ex. ajout annulé pendant le remplissage
            db.rollback_open()
            log.warning("Épisodes de la série %s pas remplis : %s", titre_id, exc)
        finally:
            sync.done_syncing(titre_id)

    threading.Thread(target=worker, daemon=True).start()


@bp.post("/library/manual")
@auth.login_required
def add_manual():
    """Ajout manuel d'un titre absent de TMDB."""
    data = request.get_json(silent=True) or {}
    titre = (data.get("titre") or "").strip()
    typ = data.get("type")
    if not titre or typ not in ("film", "serie"):
        return jsonify(error="Titre et type requis."), 400
    statut = data.get("statut") if data.get("statut") in STATUTS else "a_voir"
    try:
        annee = int(data["annee"]) if data.get("annee") not in (None, "") else None
        duree = int(data["duree"]) if data.get("duree") not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify(error="Année et durée doivent être des nombres."), 400
    now = int(time.time())
    with db.ensemble():
        titre_id = db.run(
            """INSERT INTO titres (compte_id, type, titre, annee, resume, duree, statut,
                                   ajout_manuel, date_ajout, maj)
               VALUES (?,?,?,?,?,?,?,1,?,?)""",
            (auth.compte_courant_id(), typ, titre, annee, data.get("resume"),
             duree, statut, now, now),
        )
        if typ == "film" and statut == "vu":
            # Sans visionnage, un film « vu » ne compte pas dans les statistiques.
            db.run("INSERT INTO visionnages (titre_id, date, cree) VALUES (?,?,?)",
                   (titre_id, None, now))
    return jsonify(ok=True, id=titre_id)


def carte(titre_id):
    """Carte à jour d'un titre du compte (None s'il n'y est pas), avec ses
    plateformes pour la ligne « Où regarder » du menu rapide."""
    row = db.q1(f"SELECT {carte_cols()}, plateformes FROM titres WHERE id = ? AND compte_id = ?",
                (titre_id, auth.compte_courant_id()))
    return annotate_cards([row])[0] if row else None


@bp.get("/library/<int:titre_id>")
@auth.login_required
def card(titre_id):
    """Carte à jour d'un seul titre (statut, progression, prochain épisode)."""
    t = carte(titre_id)
    if not t:
        return jsonify(error="Titre introuvable."), 404
    return jsonify(titre=t)


@bp.patch("/library/<int:titre_id>")
@auth.login_required
def update(titre_id):
    """Change le statut, le favori ou le rangement d'un titre.

    ``rangement`` (série en cours) : ``cote`` = à reprendre un jour, ``abandon`` =
    abandonnée, ``actif`` = je la regarde. Rien de ce qui est vu ne change.
    ``sans_date`` avec ``statut`` = vu : « déjà vu » dans Swipe, on ne sait plus quand."""
    data = request.get_json(silent=True) or {}
    cid = auth.compte_courant_id()
    row = db.q1("SELECT id, type FROM titres WHERE id = ? AND compte_id = ?", (titre_id, cid))
    if not row:
        return jsonify(error="Titre introuvable."), 404
    if "statut" in data and data["statut"] not in STATUTS:
        return jsonify(error="Statut invalide (a_voir, en_cours ou vu)."), 400
    if "rangement" in data and (row["type"] != "serie" or data["rangement"] not in RANGEMENTS):
        return jsonify(error="Rangement invalide : cote, abandon ou actif, pour une série."), 400
    lot = undo.Lot()
    with db.ensemble():
        lot.colonnes("titres", titre_id, ["statut", "favori", "rangement", "rangement_le"])
        if "statut" in data:
            db.run("UPDATE titres SET statut = ?, rangement = NULL WHERE id = ? AND compte_id = ?",
                   (data["statut"], titre_id, cid))
            if data["statut"] == "vu":
                _mark_seen(titre_id, row["type"], lot, bool(data.get("sans_date")))
        if "rangement" in data:
            db.run("UPDATE titres SET rangement = ?, rangement_le = ? WHERE id = ? AND compte_id = ?",
                   (data["rangement"], int(time.time()), titre_id, cid))
        if "favori" in data:
            db.run("UPDATE titres SET favori = ? WHERE id = ? AND compte_id = ?",
                   (1 if data["favori"] else 0, titre_id, cid))
            if not data["favori"]:
                # Ancien ajout manuel dans « Favoris » : le titre y restait affiché
                # alors que le cœur était décoché.
                lot.supprime("liste_items", db.q(
                    "SELECT * FROM liste_items WHERE titre_id = ? AND liste_id IN "
                    "(SELECT id FROM listes WHERE compte_id = ? AND systeme = 'favoris')",
                    (titre_id, cid)))
                db.run("DELETE FROM liste_items WHERE titre_id = ? AND liste_id IN "
                       "(SELECT id FROM listes WHERE compte_id = ? AND systeme = 'favoris')",
                       (titre_id, cid))
    return _reponse(titre_id, lot)


@bp.delete("/library/<int:titre_id>")
@auth.login_required
def delete(titre_id):
    row = db.q1("SELECT titre FROM titres WHERE id = ? AND compte_id = ?",
                (titre_id, auth.compte_courant_id()))
    if not row:
        return jsonify(error="Titre introuvable."), 404
    lot = undo.Lot()
    with db.ensemble():
        _retirer(titre_id, row["titre"], lot)
    return jsonify(ok=True, annuler=undo.enregistrer(lot, auth.compte_courant_id()))


def _retirer(titre_id, nom, lot):
    lot.titre_complet(titre_id)
    db.run("DELETE FROM titres WHERE id = ? AND compte_id = ?",
           (titre_id, auth.compte_courant_id()))
    db.audit("supprimer_titre", acteur=auth.acteur(), cible=nom)


LOT_MAX = 2000


@bp.post("/library/lot")
@auth.login_required
def lot_titres():
    """La même action pour plusieurs titres choisis (sélection multiple), en une
    requête et avec un seul « Annuler » :

    - ``vu`` : films et séries pas encore vus (pas de revisionnage en lot) ;
    - ``retirer`` : les retire de la bibliothèque ;
    - ``liste`` : les range dans la liste ``liste_id``.
    Renvoie ``touches`` et les cartes à jour (``titres``)."""
    from routes import lists as lists_mod, titles as titles_mod
    data = request.get_json(silent=True) or {}
    action, ids = data.get("action"), data.get("ids")
    if action not in ("vu", "retirer", "liste"):
        return jsonify(error="Action inconnue."), 400
    if not isinstance(ids, list) or not ids or len(ids) > LOT_MAX \
            or not all(isinstance(i, int) for i in ids):
        return jsonify(error="Aucun titre choisi."), 400
    cid = auth.compte_courant_id()
    marks = ",".join("?" * len(ids))
    rows = {r["id"]: r for r in db.q(
        f"SELECT id, type, titre, statut FROM titres WHERE compte_id = ? AND id IN ({marks})",
        [cid, *ids])}
    lot, touches = undo.Lot(), 0
    if action == "liste":
        liste = lists_mod.liste_du_compte(data.get("liste_id"))
        if not liste:
            return jsonify(error="Liste introuvable."), 404
    with db.ensemble():
        for i in dict.fromkeys(ids):
            row = rows.get(i)
            if not row:
                continue
            if action == "retirer":
                _retirer(i, row["titre"], lot)
            elif action == "liste":
                if not lists_mod.ranger(liste, i, lot):
                    continue
            elif row["statut"] == "vu":
                continue
            elif row["type"] == "serie":
                eps = [e for e in titles_mod._episodes_serie(i) if e["diffuse"]]
                if not eps or not titles_mod.marquer_groupe(
                        i, eps, "seen", lot, jour=date.today().isoformat()):
                    continue
            else:
                lot.colonnes("titres", i, ["statut"])
                db.run("UPDATE titres SET statut = 'vu' WHERE id = ?", (i,))
                _mark_seen(i, "film", lot)
            touches += 1
    cartes = [] if action == "retirer" else annotate_cards(db.q(
        f"SELECT {carte_cols()} FROM titres WHERE compte_id = ? AND id IN ({marks})", [cid, *ids]))
    return jsonify(ok=True, touches=touches, titres=cartes,
                   annuler=undo.enregistrer(lot, cid))


@bp.post("/undo")
@auth.login_required
def annuler():
    """Annule la dernière action désignée par son jeton (« Annuler », 5 s).
    ``titre_id`` + ``?etat=…`` : renvoie aussi l'état retrouvé de ce titre."""
    from routes.titles import etat_titre
    data = request.get_json(silent=True) or {}
    jeton = str(data.get("jeton") or "")
    if not jeton or not undo.annuler(jeton, auth.compte_courant_id()):
        return jsonify(error="Trop tard pour annuler cette action."), 410
    etat = etat_titre(data["titre_id"]) if isinstance(data.get("titre_id"), int) else None
    return jsonify(ok=True, **({"etat": etat} if etat else {}))


@bp.get("/to-add")
@auth.login_required
def to_add():
    """Suggestions de films connus/classiques à ajouter (remplir vite).

    Renvoie des populaires/mieux notés en excluant ce qui est déjà en base.
    """
    from routes.discover import POOL  # import local : discover importe ce module
    tmdb = get_tmdb()
    top, pop = POOL.submit(tmdb.top_rated, "movie"), POOL.submit(tmdb.popular, "movie")
    try:
        pool = top.result() + pop.result()
    except TMDBError as exc:
        return jsonify(error=str(exc)), 502
    connus = propositions.a_cacher(auth.compte_courant_id(), "tout")
    seen, out = set(), []
    for r in propositions.garder(pool, connus):
        if r["tmdb_id"] in seen:
            continue
        seen.add(r["tmdb_id"])
        out.append(r)
    return jsonify(results=sans_resumes(out[:30]))
