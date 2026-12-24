"""Mes données (module commun du kit) : export et import de la bibliothèque.

Le kit sert ``/api/commun/donnees/export`` et ``/import`` au format commun
``cine-export/1`` : ``{"format", "site", "version", "date", "donnees": …}``.
``donnees`` contient ce que donnait l'ancien ``/api/export``, et plus
(``{"version": 2, "titres", "listes", "visionnages", "episodes", "alertes",
"journal", "liste_items", "ecartes", "personnes_suivies"}``), pour **la personne
connectée** (son compte, ou
celui qu'un admin regarde avec « voir en tant que »). Appelé par le hub (sans
personne), c'est le compte de base (Noë).

L'import remplace la bibliothèque de ce compte seulement ; les autres comptes
ne sont pas touchés. Il lit aussi les anciens fichiers d'export (rangés au
format commun par ``passerelle._brancher_ancien_import``). Une copie de toute la
base est faite d'abord (``data/sauvegardes/``).
"""
import re
import time

from flask import current_app

import auth
import db

# Tables enfants rattachées à un titre (cloisonnement hérité via `titre_id`).
TABLES_TITRE = ["visionnages", "episodes", "alertes", "journal"]
# Tables rattachées directement au compte (v31.3) : titres écartés, personnes suivies.
TABLES_COMPTE = ["ecartes", "personnes_suivies"]

# Champs d'un export réinsérés tels quels dans des attributs HTML (src, href,
# style) : un fichier piégé ne doit pas pouvoir y glisser du code.
_IMAGE_OK = re.compile(r"(/media/[\w.-]+|https://image\.tmdb\.org/[\w./-]+)")
_CHAMPS_SURS = {"affiche": _IMAGE_OK, "fond": _IMAGE_OK, "affiche_url": _IMAGE_OK, "photo": _IMAGE_OK,
                "bande_annonce": re.compile(r"[\w-]{1,32}")}  # clé de vidéo YouTube


def image_sure(adresse):
    """L'adresse d'une image si elle est de confiance (cache local ou TMDB), sinon None."""
    return adresse if adresse and _IMAGE_OK.fullmatch(str(adresse)) else None


def _compte_id():
    cid = auth.compte_courant_id()
    if cid is None:                      # le hub, sans personne : le compte de base
        base = auth.base_admin_row()
        cid = base["id"] if base else None
    if cid is None:
        raise ValueError("Aucun compte : ouvre Ciné une fois avant d'exporter.")
    return cid


def _assainir(row):
    for champ, motif in _CHAMPS_SURS.items():
        if row.get(champ) is not None and not motif.fullmatch(str(row[champ])):
            row[champ] = None
    return row


def _colonnes(conn, table):
    """Colonnes réelles d'une table (liste blanche pour l'import)."""
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def exporter():
    """La bibliothèque du compte courant (même contenu que l'ancien /api/export)."""
    cid = _compte_id()
    dump = {"version": 2, "exporte_le": int(time.time())}
    dump["titres"] = db.q("SELECT * FROM titres WHERE compte_id = ?", (cid,))
    dump["listes"] = db.q("SELECT * FROM listes WHERE compte_id = ?", (cid,))
    for table in TABLES_TITRE:
        dump[table] = db.q(
            f"SELECT x.* FROM {table} x JOIN titres t ON t.id = x.titre_id "
            "WHERE t.compte_id = ?", (cid,))
    dump["liste_items"] = db.q(
        "SELECT li.* FROM liste_items li JOIN listes l ON l.id = li.liste_id "
        "WHERE l.compte_id = ?", (cid,))
    for table in TABLES_COMPTE:
        dump[table] = db.q(f"SELECT * FROM {table} WHERE compte_id = ?", (cid,))
    return dump


def importer(dump, confirmer):
    """Aperçu (confirmer=False), puis remplace la bibliothèque du compte courant."""
    if not isinstance(dump, dict) or not isinstance(dump.get("titres"), list):
        raise ValueError("Ce fichier ne contient pas de bibliothèque Ciné lisible.")
    cid = _compte_id()
    actuels = db.q1("SELECT COUNT(*) AS n FROM titres WHERE compte_id = ?", (cid,))["n"]
    nouveaux = sum(1 for r in dump["titres"] if isinstance(r, dict))
    if not confirmer:
        return (f"Remplacer ta bibliothèque ({actuels} titres) par celle du fichier "
                f"({nouveaux} titres) ? Les autres personnes ne sont pas touchées.")

    from routes.settings import numero_version
    db.sauvegarde_datee(current_app.config["APP_CONFIG"]["db_file"], numero_version(),
                        motif=f"avant-import-{cid}")
    conn = db.connect()

    def _insert(table, row, cols_ok, **force):
        data = {k: v for k, v in row.items() if k in cols_ok and k != "id"}
        data.update(force)
        cols = ", ".join(data)
        marks = ", ".join("?" for _ in data)
        cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(data.values()))
        return cur.lastrowid

    try:
        # Les enfants partent en CASCADE avec les titres/listes du compte.
        conn.execute("DELETE FROM titres WHERE compte_id = ?", (cid,))
        conn.execute("DELETE FROM listes WHERE compte_id = ?", (cid,))
        map_titres, map_listes = {}, {}
        cols = _colonnes(conn, "titres")
        for row in dump["titres"]:
            if isinstance(row, dict):
                map_titres[row.get("id")] = _insert("titres", _assainir(row), cols, compte_id=cid)
        cols = _colonnes(conn, "listes")
        for row in dump.get("listes") or []:
            if isinstance(row, dict):
                map_listes[row.get("id")] = _insert("listes", row, cols, compte_id=cid)
        for table in TABLES_TITRE:
            cols = _colonnes(conn, table)
            for row in dump.get(table) or []:
                if isinstance(row, dict) and row.get("titre_id") in map_titres:
                    _insert(table, row, cols, titre_id=map_titres[row["titre_id"]])
        cols = _colonnes(conn, "liste_items")
        for row in dump.get("liste_items") or []:
            if isinstance(row, dict) and row.get("titre_id") in map_titres \
                    and row.get("liste_id") in map_listes:
                _insert("liste_items", row, cols, titre_id=map_titres[row["titre_id"]],
                        liste_id=map_listes[row["liste_id"]])
        for table in TABLES_COMPTE:
            if not isinstance(dump.get(table), list):
                continue                 # fichier d'avant la v31.3 : on garde ce qui est là
            conn.execute(f"DELETE FROM {table} WHERE compte_id = ?", (cid,))
            cols = _colonnes(conn, table)
            for row in dump[table]:
                if isinstance(row, dict):
                    _insert(table, _assainir(row), cols, compte_id=cid)
        conn.commit()
    except Exception as exc:  # noqa: BLE001 - message lisible, rien n'est gardé
        conn.rollback()
        raise ValueError(f"Import échoué, rien n'a changé : {exc}") from None
    db.ensure_system_lists(cid)
    db.audit("import", acteur=auth.acteur(), cible=str(cid), detail=f"{len(map_titres)} titres")
    return f"{len(map_titres)} titres importés."
