"""v31.5 : client TMDB (connexion gardée, reprises, notes vides), fiches tenues à jour, réponses
gardées, affiches téléchargées derrière, journal qui suit les corrections, « Annuler » des listes
et des alertes, clé TMDB jamais renvoyée."""
import gzip
import json
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import poster

import reseau
import tmdb as module_tmdb
from tmdb import TMDB, TMDBError

DEMAIN = (date.today() + timedelta(days=1)).isoformat()


# ------------------------------------------------------------- un petit serveur TMDB
@pytest.fixture()
def serveur(monkeypatch):
    """Répond ce que ``S.reponses`` prévoit : {chemin: [(code, corps, en-têtes), …]}, la
    dernière restant valable. Compte les demandes et les connexions."""
    class S:
        reponses, demandes, connexions = {}, [], 0

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def setup(self):
            super().setup()
            S.connexions += 1

        def do_GET(self):  # noqa: N802
            chemin = self.path.split("?")[0]
            S.demandes.append(chemin)
            suite = S.reponses.get(chemin) or [(404, {}, {})]
            code, corps, entetes = suite.pop(0) if len(suite) > 1 else suite[0]
            brut = corps if isinstance(corps, bytes) else json.dumps(corps).encode()
            if "gzip" in self.headers.get("Accept-Encoding", ""):
                brut, entetes = gzip.compress(brut), {**entetes, "Content-Encoding": "gzip"}
            self.send_response(code)
            for k, v in {**entetes, "Content-Length": len(brut)}.items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(brut)
            if entetes.get("Connection") == "close":
                self.close_connection = True

        def log_message(self, *_):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    S.base = f"http://127.0.0.1:{srv.server_port}"
    monkeypatch.setattr(module_tmdb, "API_BASE", S.base)
    monkeypatch.setattr(module_tmdb, "IMG_BASE", S.base + "/img")
    monkeypatch.setattr(module_tmdb, "_ATTENTE_MAX", 0.02)
    monkeypatch.setattr(reseau.urllib.request, "getproxies", dict)
    module_tmdb._CACHE.clear()
    reseau._fil.__dict__.clear()
    yield S
    srv.shutdown()
    srv.server_close()
    module_tmdb._CACHE.clear()


def film(i=1, **plus):
    return {"id": i, "title": f"Film {i}", "release_date": "2020-05-01", "vote_average": 7.04, "runtime": 100,
            "overview": "Un résumé.", "genres": [{"id": 1, "name": "Drame"}], "poster_path": f"/{i}.jpg", **plus}


# ---------------------------------------------------------------------- client TMDB
def test_note_vide_ne_casse_pas_la_page(serveur):
    serveur.reponses["/trending/all/week"] = [(200, {"results": [
        film(1, media_type="movie", vote_average=None), film(2, media_type="movie")]}, {})]
    serveur.reponses["/movie/1"] = [(200, film(1, vote_average=None, genres=None), {})]
    serveur.reponses["/tv/1"] = [(200, {"id": 1, "name": "S", "vote_average": None, "seasons": [
        {"season_number": None}, {"season_number": 1, "episode_count": 3}]}, {})]
    t = TMDB("cle")
    assert [x["note_tmdb"] for x in t.trending()] == [0, 7.0]
    assert t.movie(1)["note_tmdb"] == 0
    assert [s["numero"] for s in t.tv(1)["saisons"]] == [1]


def test_connexion_gardee_ouverte(serveur):
    for i in range(1, 6):
        serveur.reponses[f"/movie/{i}"] = [(200, film(i), {})]
    t = TMDB("cle", cache=False)
    assert [t.movie(i)["titre"] for i in range(1, 6)] == [f"Film {i}" for i in range(1, 6)]
    assert serveur.connexions == 1 and len(serveur.demandes) == 5


def test_connexion_refermee_par_tmdb(serveur):
    serveur.reponses["/movie/1"] = [(200, film(1), {})]
    t = TMDB("cle", cache=False)
    t.movie(1)
    next(iter(reseau._fil.ouvertes.values())).sock.close()      # coupée sans prévenir
    assert t.movie(1)["titre"] == "Film 1"
    serveur.reponses["/movie/2"] = [(200, film(2), {"Connection": "close"})]
    assert t.movie(2)["titre"] == "Film 2" and t.movie(2)["titre"] == "Film 2"


@pytest.mark.parametrize("code", [429, 500, 503])
def test_tmdb_debordé_on_redemande(serveur, code):
    serveur.reponses["/movie/1"] = [(code, {}, {"Retry-After": "1"}), (200, film(1), {})]
    assert TMDB("cle").movie(1)["titre"] == "Film 1"
    assert len(serveur.demandes) == 2


def test_refus_sans_insister(serveur):
    with pytest.raises(TMDBError, match="404"):
        TMDB("cle").movie(9)
    serveur.reponses["/movie/8"] = [(401, {}, {})]
    with pytest.raises(TMDBError, match="Clé API TMDB invalide"):
        TMDB("cle").movie(8)
    assert len(serveur.demandes) == 2


def test_tmdb_en_panne_la_derniere_reponse_sert(serveur, monkeypatch):
    serveur.reponses["/movie/1"] = [(200, film(1), {}), (503, {}, {})]
    t = TMDB("cle")
    t.movie(1)
    monkeypatch.setattr(module_tmdb.time, "time", lambda reel=time.time: reel() + 3600)      # périmée
    assert t.movie(1)["titre"] == "Film 1"
    serveur.reponses["/movie/1"] = [(200, b"<html>panne</html>", {})]
    assert t.movie(1)["titre"] == "Film 1"
    with pytest.raises(TMDBError, match="ne répond pas"):
        TMDB("autre cle").movie(1)


def test_chacun_sa_copie_du_cache(serveur):
    serveur.reponses["/genre/movie/list"] = [(200, {"genres": [{"id": 1, "name": "Drame"}]}, {})]
    t = TMDB("cle")
    t.genres()[0]["name"] = "Modifié"
    assert t.genres() == [{"id": 1, "name": "Drame"}] and len(serveur.demandes) == 1


# ------------------------------------------------------------------ fiches à jour
class FauxTMDB:
    def __init__(self, **fiche):
        self.fiche, self.appels = fiche, 0

    def movie(self, i):
        self.appels += 1
        if isinstance(self.fiche.get("erreur"), Exception):
            raise self.fiche["erreur"]
        return {"tmdb_id": i, "type": "film", "titre": f"Film {i}", "annee": 2020, "date_sortie": "2020-05-01",
                "resume": "Neuf", "genres": ["Drame"], "duree": 120, "affiche": None, "note_tmdb": 8.0, "generique": "",
                "plateformes": [{"nom": "Netflix", "logo": None, "mode": "Abonnement"}], "casting": [], **self.fiche}

    tv = movie


@pytest.fixture()
def vieux(app, base):
    """Un film de la bibliothèque dont la fiche n'a jamais été relue."""
    tid = base.titre("Vieux titre", statut="vu")
    _regler(app, tid, tmdb_id=77, resume="Ancien résumé", note_tmdb=7.0, plateformes="[]",
            casting='[{"id": 1, "nom": "Lui"}]')
    return tid


def _regler(app, tid, **cols):
    import db
    with app.app_context():
        db.run(f"UPDATE titres SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?", [*cols.values(), tid])


def test_fiche_relue_a_l_ouverture(client, base, vieux, monkeypatch):
    from routes import titles
    faux = FauxTMDB()
    monkeypatch.setattr(titles, "get_tmdb", lambda: faux)
    assert client.get(f"/api/title/{vieux}").get_json()["a_relire"] is True
    assert faux.appels == 0                                   # la fiche s'ouvre sans attendre TMDB
    avant = base.lire("SELECT statut, date_ajout, maj FROM titres WHERE id = ?", vieux)
    r = poster(client, f"/api/title/{vieux}/rafraichir?etat=1").get_json()
    assert {"plateformes", "note_tmdb", "resume", "duree"} <= set(r["change"])
    assert r["titre"]["plateformes"][0]["nom"] == "Netflix" and r["etat"]["titre"]["note_tmdb"] == 8.0
    assert r["titre"]["casting"] == [{"id": 1, "nom": "Lui"}]          # TMDB n'en a plus : gardé
    assert base.lire("SELECT statut, date_ajout, maj FROM titres WHERE id = ?", vieux) == avant
    assert client.get(f"/api/title/{vieux}").get_json()["a_relire"] is False
    assert poster(client, f"/api/title/{vieux}/rafraichir").get_json() == {"ok": True, "change": []}
    assert faux.appels == 1


def test_fiche_relue_sans_reponse_de_tmdb(app, client, base, vieux, monkeypatch):
    from routes import titles
    faux = FauxTMDB(erreur=TMDBError("panne"))
    monkeypatch.setattr(titles, "get_tmdb", lambda: faux)
    assert poster(client, f"/api/title/{vieux}/rafraichir").status_code == 502
    assert client.get(f"/api/title/{vieux}").get_json()["a_relire"] is True         # réessayée plus tard
    faux.fiche["erreur"] = module_tmdb._Reponse(404)                                # retiré de TMDB
    assert poster(client, f"/api/title/{vieux}/rafraichir").get_json()["change"] == []
    assert base.lire("SELECT resume FROM titres WHERE id = ?", vieux)[0]["resume"] == "Ancien résumé"


def test_relecture_reservee_au_proprietaire(client, vieux, en_tant_que):
    en_tant_que("quelquun@exemple.fr", admin=False)
    assert poster(client, f"/api/title/{vieux}/rafraichir").status_code == 404
    assert client.get(f"/api/title/{vieux}/resumes?saison=1").status_code == 404


def test_date_de_l_alerte_gardee(app, client, base, vieux):
    import db
    from services import fraicheur
    with app.app_context():
        db.run("UPDATE titres SET date_sortie = '2020-06-15' WHERE id = ?", (vieux,))
        db.run("INSERT INTO alertes (titre_id, canal) VALUES (?, 'cine')", (vieux,))
        fraicheur.relire(vieux, FauxTMDB())
    assert base.lire("SELECT date_sortie FROM titres WHERE id = ?", vieux)[0]["date_sortie"] == "2020-06-15"


def test_cycle_les_a_voir_d_abord(app, base, vieux):
    from services import fraicheur
    import db
    with app.app_context():
        db.run("UPDATE titres SET fiche_maj = ?, generique = '' WHERE compte_id != ?", (int(time.time()), base.compte_id))
    a_voir, recente = base.titre("À voir"), base.titre("Relue hier")
    _regler(app, a_voir, tmdb_id=78)
    _regler(app, recente, tmdb_id=79, fiche_maj=int(time.time()) - 86400, generique="")
    base.titre("Ajout manuel")
    with app.app_context():
        assert fraicheur.titres_a_relire() == [a_voir, vieux]
        faux = FauxTMDB()
        assert fraicheur.cycle(faux, limite=1) == 1 and faux.appels == 1
        assert fraicheur.titres_a_relire() == [vieux]
        assert fraicheur.cycle(FauxTMDB(erreur=TMDBError("panne"))) == 0
        assert fraicheur.titres_a_relire() == [vieux]


# --------------------------------------------------------------- affiches derrière
def test_affiche_telechargee_derriere(app, client, base, serveur, monkeypatch):
    from routes import library
    monkeypatch.setattr(library, "get_tmdb", lambda: TMDB("cle"))
    serveur.reponses["/movie/501"] = [(200, film(501), {})]
    serveur.reponses["/img/w500/501.jpg"] = [(200, b"image", {"Content-Type": "image/jpeg"})]
    r = poster(client, "/api/library?etat=1", {"tmdb_id": 501, "type": "film"}).get_json()
    assert r["etat"]["titre"]["affiche"] == f"{serveur.base}/img/w500/501.jpg"     # celle de TMDB, tout de suite
    for _ in range(100):
        affiche = base.lire("SELECT affiche FROM titres WHERE id = ?", r["id"])[0]["affiche"]
        if affiche.startswith("/media/"):
            break
        time.sleep(0.02)
    assert client.get(affiche).data == b"image"
    # Une autre personne ajoute le même film : l'affiche est déjà là.
    n = len(serveur.demandes)
    with app.app_context():
        from services import sync
        from tmdb import TMDB as Client
        tid = sync.upsert_titre(Client("cle").movie(501), "a_voir", None)
        assert base.lire("SELECT affiche FROM titres WHERE id = ?", tid)[0]["affiche"] == affiche
        import db
        db.run("DELETE FROM titres WHERE id = ?", (tid,))
    assert "/img/w500/501.jpg" not in serveur.demandes[n:]


# --------------------------------------------------------------- réponses gardées
def test_bibliotheque_inchangee_en_une_ligne(client, base, en_tant_que):
    tid = base.titre("Un film")
    d = client.get("/api/library?tri=ajout").get_json()
    assert client.get(f"/api/library?tri=ajout&si={d['sig']}").get_json() == {"pareil": True, "sig": d["sig"]}
    poster(client, f"/api/library/{tid}", {"favori": True}, "patch")
    neuf = client.get(f"/api/library?tri=ajout&si={d['sig']}").get_json()
    assert neuf["titres"][0]["favori"] is True and neuf["sig"] != d["sig"]
    # Annulé : c'est de nouveau la même bibliothèque, la première signature revient.
    poster(client, f"/api/library/{tid}", {"favori": False}, "patch")
    assert client.get(f"/api/library?tri=ajout&si={d['sig']}").get_json().get("pareil") is True
    en_tant_que("autre-memo@exemple.fr", admin=False)
    assert client.get("/api/library?tri=ajout").get_json()["titres"] == []


def test_reponse_gardee_compressee_ou_non(client, base):
    for i in range(30):
        base.titre(f"Film {i}")
    simple = client.get("/api/library")
    serre = client.get("/api/library", headers={"Accept-Encoding": "gzip"})
    assert "Content-Encoding" not in simple.headers and serre.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(serre.data) == simple.data
    assert serre.headers["Cache-Control"] == "no-store" and "Accept-Encoding" in serre.headers["Vary"]


def test_annuler_perime_la_reponse_gardee(client, base):
    tid = base.titre("Un film")
    r = poster(client, f"/api/library/{tid}", {"statut": "vu"}, "patch").get_json()
    assert client.get("/api/library").get_json()["titres"][0]["statut"] == "vu"
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert client.get("/api/library").get_json()["titres"][0]["statut"] == "a_voir"


def test_resumes_d_episodes_a_la_demande(app, client, base):
    import db
    tid = base.serie(3)
    with app.app_context():
        db.run("UPDATE episodes SET resume = 'Il se passe tout.' WHERE titre_id = ? AND numero = 2", (tid,))
    leger = client.get(f"/api/title/{tid}?leger=1").get_json()["saisons"][0]["episodes"]
    assert [bool(e["r"]) for e in leger] == [False, True, False, False] and "resume" not in leger[1]
    assert client.get(f"/api/title/{tid}/resumes?saison=1").get_json() == {"resumes": {"2": "Il se passe tout."}}
    assert client.get(f"/api/title/{tid}").get_json()["saisons"][0]["episodes"][1]["resume"] == "Il se passe tout."


# ------------------------------------------------------------- recherche et tri
def test_accents_dans_la_recherche_et_le_tri(client, base):
    for nom in ("Zorro", "Élite", "Dune", "Fargo"):
        base.titre(nom)
    assert [t["titre"] for t in client.get("/api/library?tri=titre").get_json()["titres"]] == \
        ["Dune", "Élite", "Fargo", "Zorro"]
    for q in ("elite", "ÉLITE", "éli"):
        assert [t["titre"] for t in client.get(f"/api/library?q={q}").get_json()["titres"]] == ["Élite"]


# ---------------------------------------------------- le journal suit les corrections
def journal(base, tid):
    return [j["label"] for j in base.lire("SELECT label FROM journal WHERE titre_id = ? ORDER BY id", tid)]


def test_episode_decoche_quitte_le_journal(client, base):
    tid = base.serie()
    for n in (1, 2):
        poster(client, f"/api/title/{tid}/episode/1/{n}/toggle", {"action": "seen"})
    poster(client, f"/api/title/{tid}/episode/1/1/toggle", {"action": "revu"})
    assert journal(base, tid) == ["S01E01 — Ép. 1", "S01E02 — Ép. 2", "S01E01 — Ép. 1"]
    r = poster(client, f"/api/title/{tid}/episode/1/1/toggle", {"action": "remove"}).get_json()
    assert journal(base, tid) == ["S01E01 — Ép. 1", "S01E02 — Ép. 2"]
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert len(journal(base, tid)) == 3
    poster(client, f"/api/title/{tid}/episode/1/1/toggle", {"action": "unmark"})
    assert journal(base, tid) == ["S01E02 — Ép. 2"]


def test_saison_et_serie_decochees_quittent_le_journal(client, base):
    tid = base.serie()
    poster(client, f"/api/title/{tid}/season/1/mark", {"action": "seen"})
    poster(client, f"/api/title/{tid}/season/1/mark", {"action": "revu"})
    assert journal(base, tid) == ["Saison 1", "Saison 1"]
    poster(client, f"/api/title/{tid}/season/1/mark", {"action": "remove"})
    assert journal(base, tid) == ["Saison 1"]
    poster(client, f"/api/title/{tid}/episode/1/3/toggle", {"action": "revu"})
    r = poster(client, f"/api/title/{tid}/mark", {"action": "unmark"}).get_json()
    assert journal(base, tid) == []
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert journal(base, tid) == ["Saison 1", "S01E03 — Ép. 3"]


def test_visionnage_retire_quitte_le_journal(client, base):
    tid = base.titre("Un film")
    poster(client, f"/api/title/{tid}/watch", {"date": "2024-03-02"})
    poster(client, f"/api/title/{tid}/watch")
    ancien = base.lire("SELECT id FROM visionnages WHERE titre_id = ? AND date = '2024-03-02'", tid)[0]["id"]
    r = poster(client, f"/api/watch/{ancien}", methode="delete").get_json()
    reste = base.lire("SELECT date(cree, 'unixepoch', 'localtime') AS j FROM journal WHERE titre_id = ?", tid)
    assert [x["j"] for x in reste] == [date.today().isoformat()]
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert len(journal(base, tid)) == 2 and len(base.lire("SELECT 1 FROM visionnages WHERE titre_id = ?", tid)) == 2


# ----------------------------------------------------------- listes et alertes
def test_annuler_dans_une_liste(client, base):
    a, b = base.titre("A"), base.titre("B")
    lid = poster(client, "/api/lists", {"nom": "Ma liste"}).get_json()["id"]
    dedans = lambda: [t["titre"] for t in client.get(f"/api/lists/{lid}").get_json()["titres"]]  # noqa: E731
    poster(client, f"/api/lists/{lid}/items", {"titre_id": a})
    r = poster(client, f"/api/lists/{lid}/items", {"titre_id": b}).get_json()
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert dedans() == ["A"]
    poster(client, f"/api/lists/{lid}/items", {"titre_id": b})
    r = poster(client, f"/api/lists/{lid}/items/{a}", methode="delete").get_json()
    assert dedans() == ["B"]
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert dedans() == ["A", "B"]                                # à la même place
    assert poster(client, f"/api/lists/{lid}/items", {"titre_id": a}).get_json()["annuler"] is None


def test_annuler_un_favori_retire_de_la_liste(client, base):
    tid = base.titre("A")
    poster(client, f"/api/library/{tid}", {"favori": True}, "patch")
    fav = next(x["id"] for x in client.get("/api/lists").get_json()["listes"] if x["systeme"] == "favoris")
    r = poster(client, f"/api/lists/{fav}/items/{tid}", methode="delete").get_json()
    assert base.lire("SELECT favori FROM titres WHERE id = ?", tid)[0]["favori"] == 0
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert base.lire("SELECT favori FROM titres WHERE id = ?", tid)[0]["favori"] == 1


def test_import_sans_tmdb_ne_laisse_pas_de_liste_vide(client, base, monkeypatch):
    from routes import lists
    monkeypatch.setattr(lists, "get_tmdb", lambda: FauxTMDB(erreur=TMDBError("panne")))
    avant = len(client.get("/api/lists").get_json()["listes"])
    r = poster(client, "/api/lists/import", {"nom": "Saga", "items": [{"tmdb_id": 1, "type": "film"}]})
    assert r.status_code == 502 and len(client.get("/api/lists").get_json()["listes"]) == avant
    monkeypatch.setattr(lists, "get_tmdb", lambda: FauxTMDB())
    r = poster(client, "/api/lists/import", {"nom": "Saga", "items": [
        {"tmdb_id": 2, "type": "film"}, {"type": "film"}, {"tmdb_id": 1, "type": "film"}]}).get_json()
    assert r["ajoutes"] == 2
    assert [t["titre"] for t in client.get(f"/api/lists/{r['id']}").get_json()["titres"]] == ["Film 2", "Film 1"]


def test_annuler_une_alerte(client, base, monkeypatch):
    from routes import alerts
    faux = FauxTMDB(date_sortie=DEMAIN)
    monkeypatch.setattr(alerts, "get_tmdb", lambda: faux)
    pose = lambda: poster(client, "/api/alerts?etat=1", {"tmdb_id": 5, "type": "film"}).get_json()  # noqa: E731
    nb = lambda t: base.lire(f"SELECT COUNT(*) AS n FROM {t} WHERE " + (  # noqa: E731
        "compte_id = ?" if t == "titres" else "titre_id IN (SELECT id FROM titres WHERE compte_id = ?)"),
        base.compte_id)[0]["n"]
    r = pose()
    assert (nb("titres"), nb("alertes")) == (1, 1) and r["etat"]["titre"]["statut"] == "a_voir"
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert (nb("titres"), nb("alertes")) == (0, 0)               # le film ajouté pour l'alerte s'en va aussi
    tid = pose()["id"]
    r = poster(client, f"/api/alerts/{tid}", methode="delete").get_json()
    assert nb("alertes") == 0
    poster(client, "/api/undo", {"jeton": r["annuler"]})
    assert nb("alertes") == 1
    pose()
    assert (nb("titres"), nb("alertes")) == (1, 1) and faux.appels == 2       # déjà là : TMDB n'est pas relu


# ---------------------------------------------------------------------- secrets
def test_la_cle_tmdb_ne_ressort_jamais(client, en_tant_que):
    import passerelle
    en_tant_que("moi@exemple.fr")
    kit, cle = passerelle.kit, "0123456789abcdef0123456789abcdef"
    avant = kit.reglage("tmdb_api_key")
    try:
        r = client.put("/api/commun/reglages", json={"valeurs": {"tmdb_api_key": cle}}, headers={"X-Site": "1"})
        assert r.status_code == 200
        for reponse in (r, client.get("/api/commun/reglages"), client.get("/api/commun/contrat")):
            texte = reponse.get_data(as_text=True)
            assert cle not in texte and "enregistr" in texte
        assert kit.reglage("tmdb_api_key") == cle
        # Le masque renvoyé tel quel ne remplace pas la clé ; un morceau de masque est refusé.
        client.put("/api/commun/reglages", headers={"X-Site": "1"},
                   json={"valeurs": {"tmdb_api_key": passerelle.MASQUE, "tmdb_region": "FR"}})
        assert kit.reglage("tmdb_api_key") == cle
        assert client.put("/api/commun/reglages", json={"valeurs": {"tmdb_api_key": "••••abc"}},
                          headers={"X-Site": "1"}).status_code == 422
    finally:
        kit.enregistrer({"tmdb_api_key": avant or ""})


# -------------------------------------------------------------------- migration
def test_ancienne_base_la_colonne_s_ajoute(app, tmp_path, monkeypatch):
    import sqlite3
    import db
    conn = sqlite3.connect(tmp_path / "v31_4.db")
    conn.executescript(db.SCHEMA.replace("    fiche_maj     INTEGER,", "    --").replace("    generique     TEXT,", "    --"))
    conn.execute("INSERT INTO titres (type, titre) VALUES ('film', 'Gardé')")
    assert not {"fiche_maj", "generique"} & {r[1] for r in conn.execute("PRAGMA table_info(titres)")}
    db._migrate(conn)
    db._migrate(conn)
    assert conn.execute("SELECT titre, fiche_maj, generique FROM titres").fetchall() == [("Gardé", None, None)]


# ------------------------------------------------------------------ réponses allégées
def test_listes_de_propositions_sans_resume(client, base, monkeypatch):
    from routes import discover, titles

    class Faux(FauxTMDB):
        def recommendations(self, *_a, **_k):
            return [{"tmdb_id": 9, "type": "film", "titre": "Proche", "resume": "Long texte", "fond": "f.jpg"}]
    faux = Faux()
    for module in (discover, titles):
        monkeypatch.setattr(module, "get_tmdb", lambda: faux)
    r = client.get("/api/similar?type=film&tmdb_id=1").get_json()["results"]
    assert r[0]["titre"] == "Proche" and "resume" not in r[0] and r[0]["fond"] == "f.jpg"
    entier = client.get("/api/preview?type=film&tmdb_id=1").get_json()
    leger = client.get("/api/preview?type=film&tmdb_id=1&leger=1").get_json()
    assert entier["resume"] == "Neuf" and "casting" in entier
    assert leger["genres"] == ["Drame"] and leger["duree"] == 120 and leger["plateformes"]
    assert not {"resume", "casting", "videos"} & set(leger)


def test_claude_garde_les_resumes(app):
    """Les outils de Claude relisent les mêmes adresses, avec les résumés."""
    import auth
    from routes.library import sans_resumes
    with app.test_request_context("/"):
        assert sans_resumes([{"titre": "A", "resume": "x"}]) == [{"titre": "A"}]
    with app.test_request_context("/", headers={auth.ENTETE_INTERNE: auth.INTERNE}):
        assert sans_resumes([{"titre": "A", "resume": "x"}]) == [{"titre": "A", "resume": "x"}]
