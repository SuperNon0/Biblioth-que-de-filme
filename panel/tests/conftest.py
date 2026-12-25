"""Essais de Ciné avec le kit de la Passerelle : une base neuve dans un dossier temporaire.

Lancer : cd panel && python3 -m pytest tests
"""
import itertools
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

ICI = Path(__file__).resolve().parent.parent
_TMP = Path(tempfile.mkdtemp(prefix="cine-essais-"))
(_TMP / "config.json").write_text(json.dumps({
    "secret_key": "essais", "data_dir": str(_TMP / "data"), "db_file": str(_TMP / "data" / "library.db"),
    "posters_dir": str(_TMP / "data" / "posters")}))
os.environ.update({
    "PANEL_CONFIG": str(_TMP / "config.json"), "CINETHEQUE_ENV": str(_TMP / "absent.env"),
    "PASSERELLE_SITE_JSON": str(_TMP / "site.json"), "PASSERELLE_CLE": "",
    "CINE_SANS_PLANIFICATEUR": "1", "PASSERELLE_DEV_EMAIL": "moi@exemple.fr", "PASSERELLE_DEV_ADMIN": "1",
    "TZ": "Europe/Paris",
})
time.tzset()                     # le fuseau de l'app, dès le calcul de HIER et DEMAIN
sys.path.insert(0, str(ICI))


@pytest.fixture(scope="session")
def app():
    import app as module
    module.app.config["TESTING"] = True
    return module.app


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def en_tant_que(monkeypatch):
    """Change la personne connectée (mode dev du kit)."""
    def changer(email, admin=True):
        monkeypatch.setenv("PASSERELLE_DEV_EMAIL", email)
        monkeypatch.setenv("PASSERELLE_DEV_ADMIN", "1" if admin else "")
    return changer


ECRIRE = {"X-Cinetheque": "1"}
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
