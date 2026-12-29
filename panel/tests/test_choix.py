"""v31.3 : séries mises de côté, plusieurs épisodes à une date, « Pas intéressé », Swipe,
titres déjà vus retirés des propositions, personnes suivies, « Et maintenant ? »."""
import time
from datetime import date, timedelta

import pytest
from conftest import ECRIRE, poster
from tmdb import TMDBError

HIER = (date.today() - timedelta(days=1)).isoformat()
IL_Y_A_3_MOIS = (date.today() - timedelta(days=95)).isoformat()
DEMAIN = (date.today() + timedelta(days=1)).isoformat()


def bref(i, type_="film", sortie="2020-05-01", titre=None):
    return {"tmdb_id": i, "type": type_, "titre": titre or f"Titre {i}", "annee": 2020, "date_sortie": sortie,
            "affiche": f"https://image.tmdb.org/t/p/w500/{i}.jpg", "fond": None, "note_tmdb": 7.0, "resume": ""}


class FauxTMDB:
    """Un petit catalogue : 200 films (1 à 200) et 200 séries (1001 à 1200), 20 par page."""
    region = "FR"

    def __init__(self):
        self.personnes = {}
        self.recos = {}
        self.en_cours = {}

    def _page(self, media, page):
        base, type_ = (0, "film") if media == "movie" else (1000, "serie")
        return [bref(base + i, type_) for i in range((page - 1) * 20 + 1, min(page * 20, 200) + 1)]

    def discover(self, media="movie", page=1, **_):
        return {"results": self._page(media, page), "page": page, "total_pages": 10}

    def recommendations(self, media, tmdb_id, page=1):
        return self.recos.get(tmdb_id, []) if page == 1 else []

    def tv(self, i):
        if i not in self.en_cours:
            raise TMDBError("panne")
        return {"en_cours": self.en_cours[i]}

    def person(self, i):
        return {"films": [], "a_venir": [], "recents": [], "metier": "Interprétation", "photo": None,
                **self.personnes[i]}

    def upcoming_page(self, page=1):
        return {"results": [bref(300, sortie=DEMAIN)], "total_pages": 1}

    def sortie_salles(self, _):
        return None


@pytest.fixture()
def tmdb(monkeypatch):
    faux = FauxTMDB()
    from routes import discover, people, propositions
    from services import scheduler
    for module in (discover, people, propositions, scheduler):
        monkeypatch.setattr(module, "get_tmdb", lambda: faux)
    return faux


def carte(client, tid):
    return client.get(f"/api/library/{tid}").get_json()["titre"]


def vieillir(app, tid, jour, ajout=None):
    """La série n'a pas été regardée depuis ce jour."""
    import db
    with app.app_context():
        db.run("UPDATE episodes SET derniere_vue = ? WHERE titre_id = ? AND vu = 1", (jour, tid))
        db.run("UPDATE titres SET date_ajout = ? WHERE id = ?",
               (ajout or int(time.time()) - 200 * 86400, tid))


# --------------------------------------------------------------- plusieurs épisodes
def test_plusieurs_episodes_hier_soir(client, base):
    tid = base.serie(5)
    r = poster(client, f"/api/title/{tid}/suite?etat=1", {"nombre": 3, "date": HIER}).get_json()
    assert (r["touches"], r["premier"], r["dernier"]) == (3, [1, 1], [1, 3])
    assert r["etat"]["titre"]["next_numero"] == 4 and r["etat"]["titre"]["vu_le"] == HIER
    lignes = base.lire("SELECT label, cree FROM journal WHERE titre_id = ? ORDER BY cree", tid)
    assert [x["label"][:6] for x in lignes] == ["S01E01", "S01E02", "S01E03"]      # dans l'ordre
    assert {date.fromtimestamp(x["cree"]).isoformat() for x in lignes} == {HIER}
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert not base.lire("SELECT 1 FROM journal WHERE titre_id = ?", tid)
    assert not base.lire("SELECT 1 FROM episodes WHERE titre_id = ? AND vu = 1", tid)


def test_plusieurs_episodes_refus(client, base):
    tid = base.serie(2)
    assert poster(client, f"/api/title/{tid}/suite", {"nombre": 0}).status_code == 400
    assert poster(client, f"/api/title/{tid}/suite", {"nombre": "trois"}).status_code == 400
    assert poster(client, f"/api/title/{tid}/suite", {"nombre": 1, "date": DEMAIN}).status_code == 400
    # Plus que demandé : on s'arrête aux épisodes diffusés, la série est finie.
    r = poster(client, f"/api/title/{tid}/suite?etat=1", {"nombre": 9}).get_json()
    assert r["touches"] == 2 and r["etat"]["titre"]["statut"] == "vu"
    # Déjà toute vue : on la revoit depuis le début.
    r = poster(client, f"/api/title/{tid}/suite", {"nombre": 1}).get_json()
    assert r["premier"] == [1, 1] and base.lire(
        "SELECT nb_vues FROM episodes WHERE titre_id = ? ORDER BY numero", tid)[0]["nb_vues"] == 2


def test_revoir_un_jour_plus_ancien_garde_la_derniere_date(client, base):
    tid = base.serie(1, a_venir=0)
    poster(client, f"/api/title/{tid}/episode/1/1/toggle", {"action": "seen"})
    poster(client, f"/api/title/{tid}/episode/1/1/toggle", {"action": "revu", "date": HIER})
    ep = base.lire("SELECT nb_vues, derniere_vue FROM episodes WHERE titre_id = ?", tid)[0]
    assert ep == {"nb_vues": 2, "derniere_vue": date.today().isoformat()}


def test_episode_deja_vu_sans_date(client, base):
    tid = base.serie(3)
    poster(client, f"/api/title/{tid}/mark-upto", {"saison": 1, "numero": 2, "sans_date": True})
    eps = base.lire("SELECT vu, derniere_vue FROM episodes WHERE titre_id = ? ORDER BY numero", tid)
    assert [e["vu"] for e in eps][:3] == [1, 1, 0] and not any(e["derniere_vue"] for e in eps)
    assert not base.lire("SELECT 1 FROM journal WHERE titre_id = ?", tid)


# ---------------------------------------------------------------- mettre de côté
def test_mise_de_cote_apres_deux_mois(app, client, base):
    tid = base.serie(5)
    poster(client, f"/api/title/{tid}/suite", {"nombre": 2})
    assert "rangement" not in carte(client, tid)
    vieillir(app, tid, IL_Y_A_3_MOIS)
    assert carte(client, tid)["rangement"] == "cote"
    assert client.get(f"/api/title/{tid}").get_json()["titre"]["rangement"] == "cote"   # la fiche dit pareil
    d = client.get("/api/suggestions?bloc=reprendre").get_json()
    assert [t["id"] for t in d["reprendre"]] == [] and [t["id"] for t in d["cote"]] == [tid]
    # « Reprendre » la ramène, sans rien changer à ce qui est vu.
    r = poster(client, f"/api/library/{tid}?etat=1", {"rangement": "actif"}, "patch").get_json()
    assert r["etat"]["titre"].get("rangement") is None and r["etat"]["titre"]["vus_ep"] == 2
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert carte(client, tid)["rangement"] == "cote"
    # Un épisode vu aussi.
    poster(client, f"/api/title/{tid}/suite", {"nombre": 1})
    assert "rangement" not in carte(client, tid)


def test_nouvelle_saison_ramene_la_serie(app, client, base):
    import db
    tid = base.serie(5)
    poster(client, f"/api/title/{tid}/suite", {"nombre": 5})
    vieillir(app, tid, IL_Y_A_3_MOIS)
    with app.app_context():
        db.run("INSERT INTO episodes (titre_id, saison, numero, nom, date_diff) VALUES (?, 2, 1, 'Retour', ?)",
               (tid, HIER))
        db.run("UPDATE titres SET statut = 'en_cours' WHERE id = ?", (tid,))
    assert "rangement" not in carte(client, tid)


def test_serie_abandonnee(client, base):
    tid = base.serie(5)
    poster(client, f"/api/title/{tid}/suite", {"nombre": 2})
    poster(client, f"/api/library/{tid}", {"rangement": "abandon"}, "patch")
    d = client.get("/api/suggestions?bloc=reprendre").get_json()
    assert d == {"reprendre": [], "cote": []}
    assert carte(client, tid)["rangement"] == "abandon" and carte(client, tid)["vus_ep"] == 2
    r = poster(client, f"/api/title/{tid}/episode/1/3/toggle", {"action": "seen"}).get_json()
    assert r["serie"]["rangement"] is None                      # regardée de nouveau
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert carte(client, tid)["rangement"] == "abandon"
    film = base.titre()
    assert poster(client, f"/api/library/{film}", {"rangement": "cote"}, "patch").status_code == 400
    assert poster(client, f"/api/library/{tid}", {"rangement": "ailleurs"}, "patch").status_code == 400


# ------------------------------------------------------------------- propositions
def connus(app, base, *ids, type_="film", statut="vu"):
    import db
    for i in ids:
        tid = base.titre(f"Titre {i}", type_, statut)
        with app.app_context():
            db.run("UPDATE titres SET tmdb_id = ? WHERE id = ?", (i, tid))


def test_decouvrir_sans_mes_titres(app, client, base, tmdb):
    connus(app, base, *range(1, 13))
    connus(app, base, 13, statut="a_voir")
    d = client.get("/api/discover?type=film").get_json()
    ids = [t["tmdb_id"] for t in d["results"]]
    assert not set(ids) & set(range(1, 14)) and len(ids) >= 16      # complétée par la page 2
    assert (d["page"], d["caches"]) == (2, 13)
    poster(client, "/api/prefs", {"masquer": "vus"})
    assert 13 in [t["tmdb_id"] for t in client.get("/api/discover?type=film").get_json()["results"]]
    poster(client, "/api/prefs", {"masquer": "rien"})
    d = client.get("/api/discover?type=film").get_json()
    assert d["page"] == 1 and d["results"][0]["statut"] == "vu"


def test_pas_interesse(client, base, tmdb):
    poster(client, "/api/ecartes", {"tmdb_id": 2, "type": "film", "titre": "Titre 2"})
    assert 2 not in [t["tmdb_id"] for t in client.get("/api/discover?type=film").get_json()["results"]]
    assert [t["titre"] for t in client.get("/api/ecartes").get_json()["titres"]] == ["Titre 2"]
    # Passé dans Swipe ensuite : il reste refusé.
    poster(client, "/api/ecartes", {"tmdb_id": 2, "type": "film", "raison": "passe"})
    assert len(client.get("/api/ecartes").get_json()["titres"]) == 1
    poster(client, "/api/ecartes/remettre", {"tmdb_id": 2, "type": "film"})
    assert 2 in [t["tmdb_id"] for t in client.get("/api/discover?type=film").get_json()["results"]]
    assert poster(client, "/api/ecartes", {"tmdb_id": 2, "type": "livre"}).status_code == 400


def test_pas_interesse_reste_chez_soi(client, base, tmdb, en_tant_que):
    poster(client, "/api/ecartes", {"tmdb_id": 5, "type": "film"})
    en_tant_que("autre@exemple.fr", admin=False)
    assert client.get("/api/ecartes").get_json()["titres"] == []


def test_swipe(app, client, base, tmdb):
    connus(app, base, *range(1, 101), statut="a_voir")
    for i in range(101, 121):
        poster(client, "/api/ecartes", {"tmdb_id": i, "type": "film", "raison": "passe"})
    ids = [t["tmdb_id"] for t in client.get("/api/swipe?type=film").get_json()["results"]]
    assert ids and len(ids) == len(set(ids)) and min(ids) > 120
    types = {t["type"] for t in client.get("/api/swipe?type=tout").get_json()["results"]}
    assert "serie" in types


def test_deja_vu_sans_date(client, base, monkeypatch):
    from routes import library
    monkeypatch.setattr(library, "get_tmdb", lambda: type("T", (), {
        "movie": lambda self, i: {**bref(i), "genres": [], "affiche": None}})())
    r = poster(client, "/api/library?etat=fiche", {"tmdb_id": 50, "type": "film", "statut": "vu",
                                                   "sans_date": True}).get_json()
    assert r["etat"]["titre"]["statut"] == "vu" and r["etat"]["titre"]["nb_vues"] == 1
    assert r["etat"]["visionnages"][0]["date"] is None and r["etat"]["journal"] == []


def test_deja_vu_sans_date_dans_ma_bibliotheque(client, base):
    """Swipe dans ma bibliothèque : « Déjà vu », puis « Revenir »."""
    tid = base.titre()
    r = client.patch(f"/api/library/{tid}?etat=fiche", json={"statut": "vu", "sans_date": True}, headers=ECRIRE).get_json()
    assert r["etat"]["titre"]["statut"] == "vu" and r["etat"]["titre"]["nb_vues"] == 1
    assert r["etat"]["visionnages"][0]["date"] is None and r["etat"]["journal"] == []
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert carte(client, tid)["statut"] == "a_voir"
    assert not base.lire("SELECT 1 FROM visionnages WHERE titre_id = ?", tid)


def test_et_maintenant(app, client, base, tmdb):
    import db
    finie = base.serie(1, a_venir=0)
    connus(app, base, 1001, 1002, type_="serie", statut="a_voir")
    connus(app, base, 1003, type_="serie", statut="vu")
    with app.app_context():
        db.run("UPDATE titres SET tmdb_id = 1050, genres = '[\"Drame\", \"Crime\"]' WHERE id = ?", (finie,))
        db.run("UPDATE titres SET genres = '[\"Crime\", \"Drame\"]' WHERE tmdb_id = 1001 AND compte_id = ?",
               (base.compte_id,))
    tmdb.recos[1050] = [bref(i, "serie") for i in (1003, 1060, 1002, 1061)]
    d = client.get(f"/api/title/{finie}/et-maintenant").get_json()
    # À voir et recommandée, puis à voir du même genre, puis une nouvelle ; jamais une déjà vue.
    assert [t["tmdb_id"] for t in d["results"]] == [1002, 1001, 1060]
    assert d["finie"] is False                      # TMDB ne répond pas : rien à fêter
    assert client.get(f"/api/title/{base.titre()}/et-maintenant").status_code == 404


# --------------------------------------------------------------- personnes suivies
def test_suivre_une_personne(client, base, tmdb):
    tmdb.personnes[7] = {"id": 7, "nom": "Ada Réal", "a_venir": [bref(300, sortie=DEMAIN), bref(301, sortie="2999-01-01")]}
    assert client.get("/api/person/7").get_json()["suivie"] is False
    assert poster(client, "/api/person/7/suivre").get_json()["a_venir"] == 2
    assert client.get("/api/person/7").get_json()["suivie"] is True
    futur = {t["tmdb_id"]: t.get("avec") for t in client.get("/api/upcoming").get_json()["results"]}
    assert futur == {300: ["Ada Réal"], 301: ["Ada Réal"]}
    assert client.delete("/api/person/7/suivre", headers=ECRIRE).status_code == 200
    assert client.delete("/api/person/7/suivre", headers=ECRIRE).status_code == 404
    assert client.get("/api/people/suivies").get_json()["personnes"] == []


def test_sortie_d_une_personne_suivie_annoncee_une_fois(app, client, base, tmdb, monkeypatch):
    from services import notifications, scheduler
    email = base.lire("SELECT email FROM comptes WHERE id = ?", base.compte_id)[0]["email"]
    aujourd_hui = date.today().isoformat()
    tmdb.personnes[8] = {"id": 8, "nom": "Bo Joue", "recents": [bref(400, sortie=aujourd_hui, titre="Le Film")]}
    envois = []
    monkeypatch.setattr(notifications, "envoyer", lambda slug, **v: envois.append((slug, v["titre"])) or True)
    poster(client, "/api/person/8/suivre")
    with app.app_context():
        scheduler._check_personnes({email})
    assert envois == []                                          # la cloche n'est pas posée
    poster(client, "/api/person/8/suivre", {"notifier": True})
    with app.app_context():
        scheduler._check_personnes({email})
        scheduler._check_personnes({email})
        scheduler._check_personnes(set())
    assert envois == [("cine", "Le Film · Bo Joue")]


# ------------------------------------------------------------- réglages et données
def test_nouvelle_rangee_a_sa_place():
    from routes.prefs import _rangees
    choix = [{"id": k, "on": k != "top"} for k in ("tendances", "reprendre", "top")]
    ids = [r["id"] for r in _rangees(choix)]
    assert ids[0] == "tendances" and ids.index("cote") == ids.index("reprendre") + 1
    assert len(ids) == len(set(ids)) and [r["on"] for r in _rangees(choix) if r["id"] == "top"] == [False]


def test_export_et_import_des_choix(app, client, base, tmdb):
    from services import donnees
    tmdb.personnes[9] = {"id": 9, "nom": "Cléo"}
    poster(client, "/api/ecartes", {"tmdb_id": 3, "type": "film", "titre": "Titre 3",
                                    "affiche": "javascript:alert(1)"})
    poster(client, "/api/person/9/suivre", {"notifier": True})
    with app.test_request_context("/"):
        import auth
        from unittest import mock
        with mock.patch.object(auth, "compte_courant_id", lambda: base.compte_id):
            dump = donnees.exporter()
            assert dump["ecartes"][0]["affiche"] is None
            donnees.importer({**dump, "ecartes": [], "personnes_suivies": dump["personnes_suivies"]}, True)
            assert donnees.exporter()["ecartes"] == []
            ancien = {k: v for k, v in dump.items() if k not in donnees.TABLES_COMPTE}
            donnees.importer(ancien, True)                       # fichier d'avant la v31.3
    assert [p["nom"] for p in client.get("/api/people/suivies").get_json()["personnes"]] == ["Cléo"]


# ------------------------------------------- v31.6 : fêter la fin, générique, acteurs
@pytest.mark.parametrize("en_cours, finie", [(False, True), (True, False)])
def test_serie_vraiment_finie(app, client, base, tmdb, en_cours, finie):
    import db
    tid = base.serie(3, a_venir=0)
    with app.app_context():
        db.run("UPDATE titres SET tmdb_id = 1070 WHERE id = ?", (tid,))
    tmdb.en_cours[1070] = en_cours
    poster(client, f"/api/title/{tid}/suite", {"nombre": 3})
    d = client.get(f"/api/title/{tid}/et-maintenant").get_json()
    assert d["finie"] is finie and d["results"] == []
    assert d["temps"]["episodes"] == 3 and d["temps"]["texte"] == "2 h 30"


def _mots(*mots):
    return {"id": 1, "title": "Film", "keywords": {"keywords": [{"id": i, "name": n} for i, n in mots]}}


@pytest.mark.parametrize("fiche, attendu", [
    (_mots((179430, "aftercreditsstinger")), "apres"),
    (_mots((179431, "duringcreditsstinger"), (9, "heist")), "pendant"),
    (_mots((179431, "during"), (179430, "after")), "deux"),
    (_mots((9, "aftercreditsstinger")), "apres"),
    (_mots((9, "heist")), ""),
    ({"id": 1, "title": "Film"}, ""),
])
def test_scene_apres_le_generique(monkeypatch, fiche, attendu):
    from tmdb import TMDB
    demandes = []
    t = TMDB("cle")
    monkeypatch.setattr(t, "_get", lambda chemin, **p: demandes.append(p) or fiche)
    assert t.movie(1)["generique"] == attendu
    assert "keywords" in demandes[0]["append_to_response"]


def _fiche(i, **plus):
    return {"tmdb_id": i, "type": "film", "titre": f"Film {i}", "annee": 2020, "date_sortie": "2020-05-01",
            "resume": "", "genres": [], "duree": 100, "affiche": None, "generique": "", **plus}


def test_generique_enregistre_puis_relu(app, client, base):
    from services import fraicheur, sync

    class Un:
        fiche = _fiche(501, generique="apres")

        def movie(self, _):
            return self.fiche
    with app.test_request_context():
        tid = sync.upsert_titre(Un.fiche, compte_id=base.compte_id)
    lu = lambda: client.get(f"/api/title/{tid}").get_json()     # noqa: E731
    assert lu()["titre"]["generique"] == "apres" and lu()["a_relire"] is False
    import db
    with app.app_context():
        db.run("UPDATE titres SET generique = NULL WHERE id = ?", (tid,))       # un film d'avant la v31.6
    assert lu()["a_relire"] is True
    with app.app_context():
        assert "generique" in fraicheur.relire(tid, Un())
        Un.fiche = _fiche(501)                              # signalée par erreur, puis retirée
        assert "generique" in fraicheur.relire(tid, Un())
    assert lu()["titre"]["generique"] == "" and lu()["a_relire"] is False


def test_acteurs_et_realisateurs(app, client, base):
    import db
    import json
    def fiche(tid, acteurs, equipe=()):
        with app.app_context():
            db.run("UPDATE titres SET casting = ?, equipe = ? WHERE id = ?",
                   (json.dumps([{"id": i, "nom": f"P{i}", "photo": None} for i in acteurs]),
                    json.dumps([{"id": i, "nom": f"R{i}", "poste": p} for i, p in equipe]), tid))
    R, M = "Réalisateur", "Musique"
    fiche(base.titre(statut="vu"), [1, 2, 3], [(50, R), (60, M)])
    fiche(base.titre(statut="vu"), [2, 1, 1], [(50, R), (60, M)])        # deux rôles : un seul titre
    serie = base.serie(2, a_venir=0)
    fiche(serie, [2, 4])
    fiche(base.titre(statut="a_voir"), [1, 3], [(50, R)])                 # pas vu : ne compte pas
    noms = lambda: client.get("/api/stats").get_json()["personnes"]      # noqa: E731
    assert [(p["id"], p["n"]) for p in noms()["acteurs"]] == [(1, 2), (2, 2)]
    assert [(p["id"], p["n"]) for p in noms()["realisateurs"]] == [(50, 2)]
    poster(client, f"/api/title/{serie}/suite", {"nombre": 1})            # dès le premier épisode
    assert [(p["id"], p["n"]) for p in noms()["acteurs"]] == [(2, 3), (1, 2)]


def test_filmographie_sans_les_talk_shows(monkeypatch):
    from tmdb import TMDB
    def c(i, media, role, genres, pop):
        return {"id": i, "media_type": media, "character": role, "genre_ids": genres, "popularity": pop,
                "vote_count": pop, "title": f"T{i}", "name": f"T{i}", "release_date": "2010-01-01"}
    credits = [c(1, "tv", "Self - Guest", [10767], 900), c(2, "tv", "", [10763], 800), c(3, "movie", "Lee", [28], 10),
               c(4, "tv", "Self - Host", [10767], 5), c(5, "movie", "Self", [99], 4), c(6, "tv", "Bob", [35], 3)]
    t = TMDB("cle")
    monkeypatch.setattr(t, "_get", lambda *_a, **_k: {"id": 7, "name": "Ada", "combined_credits": {"cast": credits}})
    assert [f["tmdb_id"] for f in t.person(7)["films"]] == [3, 4, 5, 6]
