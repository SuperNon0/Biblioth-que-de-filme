"""Essais de Ciné avec le kit de la Passerelle : une base neuve dans un dossier temporaire.

Lancer : cd panel && python3 -m pytest tests
"""
import json
import os
import sys
import tempfile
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
})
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
