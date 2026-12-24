"""v31.2 : actions groupées en un seul enregistrement, état joint aux réponses, « Annuler »,
sélection multiple, journal page par page, réponses compressées."""
import gzip
import itertools
import time

import pytest
from conftest import ECRIRE

_n = itertools.count(1)


@pytest.fixture()
def base(app, client, en_tant_que):
    """Une personne toute neuve (bibliothèque vide), et de quoi la remplir."""
    import auth
    import db
    email = f"essai{next(_n)}@exemple.fr"
    en_tant_que(email, admin=False)
    client.get("/api/moi")
    with app.app_context():
        cid = auth.compte_par_email(email)["id"]

    class Base:
        compte_id = cid

        @staticmethod
        def titre(nom="Essai", type_="film", statut="a_voir", date_sortie="2020-01-01"):
            t = int(time.time())
            with app.app_context():
                return db.run("""INSERT INTO titres (type, titre, statut, compte_id, date_ajout, maj, date_sortie)
                                 VALUES (?, ?, ?, ?, ?, ?, ?)""", (type_, nom, statut, cid, t, t, date_sortie))

        @classmethod
        def serie(cls, nb=5, a_venir=1):
            tid = cls.titre("Série", "serie")
            with app.app_context(), db.ensemble():
                for n in range(1, nb + a_venir + 1):
                    db.run("""INSERT INTO episodes (titre_id, saison, numero, nom, duree, date_diff)
                              VALUES (?, 1, ?, ?, 50, ?)""",
                           (tid, n, f"Ép. {n}", "2020-01-01" if n <= nb else "2999-01-01"))
            return tid

        @staticmethod
        def lire(sql, *params):
            with app.app_context():
                return db.q(sql, params)

    return Base


def poster(client, chemin, corps=None, methode="post"):
    return getattr(client, methode)(chemin, json=corps or {}, headers=ECRIRE)


def test_ensemble_tout_ou_rien(app, base):
    import db
    tid = base.titre()
    with app.app_context():
        with pytest.raises(ZeroDivisionError), db.ensemble():
            db.run("UPDATE titres SET titre = 'Changé' WHERE id = ?", (tid,))
            with db.ensemble():                 # imbriqué : n'enregistre rien tout seul
                db.run("UPDATE titres SET favori = 1 WHERE id = ?", (tid,))
            1 / 0
        t = db.q1("SELECT titre, favori FROM titres WHERE id = ?", (tid,))
        assert (t["titre"], t["favori"]) == ("Essai", 0)
        db.run("UPDATE titres SET titre = 'Seul' WHERE id = ?", (tid,))      # hors du bloc : enregistré
        db.rollback_open()
        assert db.q1("SELECT titre FROM titres WHERE id = ?", (tid,))["titre"] == "Seul"


def test_episode_etat_joint_et_annuler(client, base):
    tid = base.serie()
    r = poster(client, f"/api/title/{tid}/episode/1/1/toggle?etat=fiche", {"action": "seen"}).get_json()
    etat = r["etat"]
    assert etat["titre"]["statut"] == "en_cours" and etat["titre"]["vus_ep"] == 1 and etat["titre"]["next_numero"] == 2
    assert [e[:3] for e in etat["episodes"]] == [[1, 1, 1]]
    assert etat["temps"]["texte"] == "50 min" and len(etat["journal"]) == 1
    # L'état joint dit la même chose que la fiche relue en entier.
    fiche = client.get(f"/api/title/{tid}").get_json()
    vus = [[e["saison"], e["numero"], e["nb_vues"], e["derniere_vue"]]
           for s in fiche["saisons"] for e in s["episodes"] if e["vu"]]
    assert vus == etat["episodes"] and fiche["temps"] == etat["temps"] and fiche["journal"] == etat["journal"]
    # « Annuler » rapporte l'état retrouvé.
    r = poster(client, "/api/undo?etat=fiche", {"jeton": r["annuler"], "titre_id": tid}).get_json()
    assert r["etat"]["episodes"] == [] and r["etat"]["journal"] == [] and r["etat"]["titre"]["statut"] == "a_voir"
    # Sans « ?etat », la réponse reste celle d'avant (outils Claude).
    assert "etat" not in poster(client, f"/api/title/{tid}/episode/1/1/toggle", {"action": "seen"}).get_json()


def test_jusqu_ici_et_serie_sans_les_episodes_a_venir(client, base):
    tid = base.serie(nb=5, a_venir=2)
    r = poster(client, f"/api/title/{tid}/mark-upto?etat=1", {"saison": 1, "numero": 3}).get_json()
    assert r["touches"] == 3 and r["etat"]["titre"]["vus_ep"] == 3 and "episodes" not in r["etat"]
    r = poster(client, f"/api/title/{tid}/mark?etat=1", {"action": "seen"}).get_json()
    assert r["touches"] == 2 and r["etat"]["titre"]["statut"] == "vu"
    assert base.lire("SELECT COUNT(*) AS n FROM episodes WHERE titre_id = ? AND vu = 1", tid)[0]["n"] == 5
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert base.lire("SELECT COUNT(*) AS n FROM episodes WHERE titre_id = ? AND vu = 1", tid)[0]["n"] == 3


def test_film_vu_un_autre_jour_garde_sa_date(client, base):
    tid = base.titre("Film")
    r = poster(client, f"/api/title/{tid}/watch?etat=fiche", {"date": "2026-03-03"}).get_json()
    assert r["etat"]["titre"]["vu_le"] == "2026-03-03" and r["etat"]["visionnages"][0]["date"] == "2026-03-03"
    r = poster(client, f"/api/library/{tid}?etat=1", methode="delete").get_json()
    assert client.get(f"/api/library/{tid}").status_code == 404
    r = poster(client, "/api/undo?etat=fiche", {"jeton": r["annuler"], "titre_id": tid}).get_json()
    assert r["etat"]["titre"]["id"] == tid and len(r["etat"]["visionnages"]) == 1


def test_selection_multiple_un_seul_annuler(client, base):
    films = [base.titre(f"Film {i}") for i in range(3)]
    deja = base.titre("Déjà vu", statut="vu")
    serie = base.serie()
    r = poster(client, "/api/library/lot", {"ids": [*films, deja, serie], "action": "vu"}).get_json()
    assert r["touches"] == 4 and {t["statut"] for t in r["titres"]} == {"vu"}
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    statuts = {t["id"]: t["statut"] for t in client.get("/api/library").get_json()["titres"]}
    assert all(statuts[i] == "a_voir" for i in [*films, serie]) and statuts[deja] == "vu"

    liste = poster(client, "/api/lists", {"nom": "Ma liste"}).get_json()["id"]
    r = poster(client, "/api/library/lot", {"ids": films, "action": "liste", "liste_id": liste}).get_json()
    assert r["touches"] == 3
    r = poster(client, "/api/library/lot", {"ids": films, "action": "retirer"}).get_json()
    assert r["touches"] == 3 and len(client.get("/api/library").get_json()["titres"]) == 2
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert [t["id"] for t in client.get(f"/api/lists/{liste}").get_json()["titres"]] == films

    for corps in ({"ids": [], "action": "vu"}, {"ids": "1", "action": "vu"}, {"ids": films, "action": "autre"}):
        assert poster(client, "/api/library/lot", corps).status_code == 400
    assert poster(client, "/api/library/lot", {"ids": films, "action": "liste", "liste_id": 0}).status_code == 404


def test_lot_et_journal_cloisonnes(client, base, en_tant_que):
    tid = base.titre("À moi")
    poster(client, f"/api/title/{tid}/watch")
    ligne = client.get("/api/journal").get_json()["events"][0]["id"]
    en_tant_que("voisin@exemple.fr", admin=False)
    client.get("/api/moi")
    r = poster(client, "/api/library/lot", {"ids": [tid], "action": "retirer"}).get_json()
    assert r["touches"] == 0 and r["titres"] == []
    assert poster(client, "/api/journal/retirer", {"ids": [ligne]}).status_code == 404
    assert client.get(f"/api/title/{tid}").status_code == 404
    assert len(base.lire("SELECT id FROM titres WHERE id = ?", tid)) == 1
    assert len(base.lire("SELECT id FROM journal WHERE id = ?", ligne)) == 1


def test_journal_pages_sans_trou_et_retrait_annulable(app, client, base):
    import db
    tid = base.serie(nb=9, a_venir=0)
    with app.app_context(), db.ensemble():
        for i in range(9):                       # marqués d'un coup : tous à la même seconde
            db.run("INSERT INTO journal (titre_id, type, label, cree) VALUES (?, 'episode', ?, 1700000000)",
                   (tid, f"S01E{i + 1:02d}"))
    vus, der = [], None
    for _ in range(5):
        suite = f"&avant={der['cree']}&avant_id={der['id']}" if der else ""
        d = client.get(f"/api/journal?limite=4{suite}").get_json()
        vus += [e["id"] for e in d["events"]]
        if not d["suite"]:
            break
        der = d["events"][-1]
    assert len(vus) == len(set(vus)) == 9
    r = poster(client, "/api/journal/retirer", {"ids": vus[:3]}).get_json()
    assert r["touches"] == 3 and len(client.get("/api/journal").get_json()["events"]) == 6
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert len(client.get("/api/journal").get_json()["events"]) == 9


def test_ordre_de_liste_valeur_fausse_refusee(client, base):
    ids = [base.titre(f"T{i}") for i in range(3)]
    liste = poster(client, "/api/lists", {"nom": "Saga"}).get_json()["id"]
    poster(client, "/api/library/lot", {"ids": ids, "action": "liste", "liste_id": liste})
    assert poster(client, f"/api/lists/{liste}/ordre", {"titres": ["x", None]}, "put").status_code == 400
    assert poster(client, f"/api/lists/{liste}/ordre", {"titres": ids[::-1]}, "put").status_code == 200
    assert [t["id"] for t in client.get(f"/api/lists/{liste}").get_json()["titres"]] == ids[::-1]


def test_au_hasard_jamais_un_film_pas_encore_sorti(client, base):
    sorti = base.titre("Sorti")
    base.titre("Pas encore", date_sortie="2999-01-01")
    for _ in range(4):
        r = client.get("/api/roulette?source=library&count=8").get_json()["results"]
        assert [t["id"] for t in r] == [sorti]


def test_reprendre_sans_tmdb(client, base):
    tid = base.serie()
    poster(client, f"/api/title/{tid}/episode/1/1/toggle", {"action": "seen"})
    r = client.get("/api/suggestions?bloc=reprendre")
    assert r.status_code == 200 and [t["id"] for t in r.get_json()["reprendre"]] == [tid]


@pytest.mark.parametrize("minutes, texte, converti", [
    (45, "45 min", "45 min"), (1440, "24 h", "1 jour"), (2160, "36 h", "1,5 jour"),
    (12600, "210 h", "8,8 jours"), (173202, "2886 h 42", "4 mois"), (788400, "13140 h", "1,5 an")])
def test_durees_en_francais(minutes, texte, converti):
    from services.statistics import duree_lisible
    d = duree_lisible(minutes)
    assert (d["texte"], d["converti"]) == (texte, converti)


def test_reponses_compressees(client):
    page = client.get("/", headers={"Accept-Encoding": "gzip"})
    assert page.headers["Content-Encoding"] == "gzip" and "Accept-Encoding" in page.headers["Vary"]
    assert "Ciné" in gzip.decompress(page.data).decode()
    normal = client.get("/static/js/fiche.js")
    assert "Content-Encoding" not in normal.headers
    for _ in range(2):                           # la seconde fois, gardé en mémoire
        r = client.get("/static/js/fiche.js", headers={"Accept-Encoding": "gzip"})
        assert gzip.decompress(r.data) == normal.data and len(r.data) < len(normal.data) / 2
    # Déjà chez le navigateur : rien n'est renvoyé.
    r = client.get("/static/js/fiche.js", headers={"Accept-Encoding": "gzip", "If-None-Match": r.headers["ETag"]})
    assert r.status_code == 304 and not r.data
    # Les petites réponses et les images partent telles quelles.
    assert "Content-Encoding" not in client.get("/sante", headers={"Accept-Encoding": "gzip"}).headers
