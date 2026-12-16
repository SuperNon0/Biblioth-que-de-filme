"""Ciné branché sur le kit : outils Claude, Mes données, bouton « Marquer vu », cloisonnement."""
import json
import time

from conftest import ECRIRE

# Les outils Claude d'avant le kit (v30), avec leurs paramètres. etat_du_site, verifier_site,
# mettre_a_jour_site et journal sont remplacés par l'outil commun « site » du kit.
OUTILS_V30 = {
    "chercher": {"q", "limite"},
    "lister_bibliotheque": {"statut", "type", "genre", "favori", "recherche", "tri", "limite", "decalage"},
}
NOMS_V30 = {"chercher", "ajouter_titre", "apercu_tmdb", "voir_titre", "modifier_titre", "supprimer_titre",
            "lister_bibliotheque", "enregistrer_visionnage", "marquer_episodes", "decouvrir", "suggestions",
            "sorties_a_venir", "statistiques", "creer_alerte", "creer_liste", "lister_listes", "voir_liste",
            "ajouter_a_liste", "retirer_de_liste", "reparer_donnees", "appel_api"}


def _titre(db, compte_id, titre="Essai", type_="serie", tmdb_id=None):
    t = int(time.time())
    return db.run("""INSERT INTO titres (tmdb_id, type, titre, statut, compte_id, date_ajout, maj)
                      VALUES (?, ?, ?, 'en_cours', ?, ?, ?)""",
                  (tmdb_id, type_, titre, compte_id, t, t))


def test_outils_claude_memes_noms(app):
    import passerelle
    outils = passerelle.kit.outils
    assert NOMS_V30 <= set(outils), NOMS_V30 - set(outils)
    for nom, params in OUTILS_V30.items():
        assert set(outils[nom]["schema"]["inputSchema"]["properties"]) == params
    assert outils["appel_api"]["genre"] == "supprimer"
    assert outils["chercher"]["genre"] == "lire"
    assert outils["ajouter_titre"]["genre"] == "modifier"
    for ancien in ("etat_du_site", "verifier_site", "mettre_a_jour_site", "journal"):
        assert ancien not in outils


def test_appel_api_refuse_delete_sans_oui(app, client):
    from services import mcp_tools
    chemin = next(str(r.rule).replace("<int:lid>", "1").replace("<int:tid>", "1")
                  for r in app.url_map.iter_rules() if "DELETE" in r.methods and str(r.rule).startswith("/api/library"))
    chemin = __import__("re").sub(r"<[^>]+>", "1", chemin)
    with app.test_request_context("/api/mcp"):
        r = mcp_tools.TOOLS["appel_api"][2]({"methode": "DELETE", "chemin": chemin})
    assert "OUI" in r["apercu"]


def test_export_import_et_ancien_fichier(app, client):
    import auth
    import db
    with app.app_context():
        client.get("/api/moi")
        cid = auth.compte_par_email("moi@exemple.fr")["id"]
        _titre(db, cid, "Export A", "film")
    r = client.get("/api/commun/donnees/export")
    assert r.status_code == 200
    export = r.get_json()
    assert export["format"] == "cine-export/1"
    titres = export["donnees"]["titres"]
    assert any(t["titre"] == "Export A" for t in titres)
    # Aperçu puis import du même fichier : la bibliothèque est identique.
    r = client.post("/api/commun/donnees/import", json={"donnees": export}, headers={"X-Site": "1"})
    assert r.status_code == 200 and "apercu" in r.get_json()
    r = client.post("/api/commun/donnees/import", json={"donnees": export, "confirmer": True}, headers={"X-Site": "1"})
    assert r.status_code == 200, r.get_json()
    apres = client.get("/api/commun/donnees/export").get_json()["donnees"]["titres"]
    assert sorted(t["titre"] for t in apres) == sorted(t["titre"] for t in titres)
    # Un ancien fichier (bouton « Télécharger » d'avant le kit) se lit encore.
    ancien = dict(export["donnees"])
    r = client.post("/api/commun/donnees/import", json={"donnees": ancien, "confirmer": True}, headers={"X-Site": "1"})
    assert r.status_code == 200, r.get_json()


def test_bouton_marquer_vu(app, client):
    import auth
    import db
    import passerelle
    with app.app_context():
        client.get("/api/moi")
        cid = auth.compte_par_email("moi@exemple.fr")["id"]
        tid = _titre(db, cid, "Série bouton")
        eid = db.run("""INSERT INTO episodes (titre_id, saison, numero, nom, date_diff, vu)
                        VALUES (?, 1, 3, 'Trois', '2020-01-01', 0)""", (tid,))
    with app.test_request_context("/api/commun/botpanel/action/episode_vu", method="POST"):
        code, d = passerelle.kit._lancer_action("episode_vu", {"id": str(eid)}, "BotPanel")
    assert code == 200, d
    with app.app_context():
        assert db.q1("SELECT vu FROM episodes WHERE id = ?", (eid,))["vu"] >= 1
    # Deuxième appui : rien ne change, message clair.
    with app.test_request_context("/api/commun/botpanel/action/episode_vu", method="POST"):
        code, d = passerelle.kit._lancer_action("episode_vu", {"id": str(eid)}, "BotPanel")
    assert code == 200 and "déjà" in json.dumps(d, ensure_ascii=False)


def test_trois_notifications_et_action(client):
    d = client.get("/api/commun/botpanel").get_json()
    noms = {n["court"] for n in d["notifications"]}
    assert {"episode", "cine", "streaming"} <= noms
    variables = {n["court"]: {v["nom"] for v in n["variables"]} for n in d["notifications"]}
    # Les variables d'avant gardent leur nom (on peut en ajouter, jamais en retirer).
    assert {"serie", "code", "titre", "saison", "episode", "affiche", "image", "logo"} <= variables["episode"]
    assert {"titre", "canal", "affiche", "image"} <= variables["cine"]
    assert {"titre", "plateformes", "affiche", "image"} <= variables["streaming"]
    assert any(a["nom"] == "episode_vu" for a in d["actions"])


def test_deux_personnes_cloisonnees(app, client, en_tant_que):
    import auth
    import db
    en_tant_que("lea@exemple.fr", admin=False)
    client.get("/api/moi")
    with app.app_context():
        lea = auth.compte_par_email("lea@exemple.fr")["id"]
        _titre(db, lea, "Seulement Léa", "film")
    noms = [t["titre"] for t in client.get("/api/library").get_json()["titres"]]
    assert "Seulement Léa" in noms
    en_tant_que("moi@exemple.fr")
    noms = [t["titre"] for t in client.get("/api/library").get_json()["titres"]]
    assert "Seulement Léa" not in noms


def test_entete_authentik_sans_cle_refuse(client, monkeypatch):
    """Un faux X-Authentik-Email sans la clé de la passerelle n'ouvre rien."""
    monkeypatch.setenv("PASSERELLE_DEV_EMAIL", "")
    monkeypatch.setenv("PASSERELLE_CLE", "une-cle-de-passerelle-assez-longue-pour-essai")
    r = client.get("/api/library", headers={"X-Authentik-Email": "pirate@exemple.fr"})
    assert r.status_code == 401
    r = client.get("/", headers={"X-Authentik-Email": "pirate@exemple.fr", "X-Passerelle-Cle": "fausse"})
    assert r.status_code == 401
    assert client.get("/sante").status_code == 200


def test_ecriture_sans_entete_refusee(client):
    r = client.post("/api/settings", json={"mes_plateformes": []})
    assert r.status_code == 403
    r = client.post("/api/settings", json={"mes_plateformes": []}, headers=ECRIRE)
    assert r.status_code == 200


def test_barre_commune_menus_et_page_sans_barre(app, client):
    """La barre vient du hub : Ciné déclare 7 pages (ancres) et ne dessine plus la sienne."""
    menus = client.get("/api/commun/contrat").get_json()["menus"]
    assert [m["adresse"] for m in menus] == ["/#accueil", "/#bibliotheque", "/#decouvrir", "/#futur",
                                             "/#listes", "/#profil", "/#aide"]
    assert [m["nom"] for m in menus if m.get("onglet")] == ["Accueil", "Bibliothèque", "Découvrir", "Futur"]
    page = client.get("/").get_data(as_text=True)
    for ancien in ('class="side"', 'class="top"', 'class="tabbar"', "side-n-biblio", "side-listes", "data-plus "):
        assert ancien not in page, ancien
    assert '<div class="app">' in page and '<div class="main">' in page
    assert 'data-page="' not in page.split("<body", 1)[1].split(">", 1)[0]
    assert page.count("data-palette") == 2
