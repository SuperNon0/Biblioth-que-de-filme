"""Acteurs et réalisateurs suivis : leurs prochains films, et l'annonce du jour J.

La fiche TMDB d'une personne donne toute sa filmographie : ses films à venir en
sont tirés, sans rien garder en base (le client TMDB mémorise la fiche quelques
heures). La base ne retient que qui l'on suit, et les sorties déjà annoncées.
"""
import time
from datetime import date, timedelta

import db
from tmdb import TMDBError


def suivies(compte_id):
    """Les personnes suivies, par ordre alphabétique."""
    rows = db.q("SELECT person_id AS id, nom, photo, metier, notifier, cree FROM personnes_suivies "
                "WHERE compte_id = ? ORDER BY nom COLLATE NOCASE", (compte_id,))
    for r in rows:
        r["notifier"] = bool(r["notifier"])
    return rows


def suivre(compte_id, personne, notifier):
    """Suit une personne (ou change son réglage de notification)."""
    db.run("""INSERT INTO personnes_suivies (compte_id, person_id, nom, photo, metier, notifier, cree)
              VALUES (?,?,?,?,?,?,?)
              ON CONFLICT(compte_id, person_id) DO UPDATE SET nom = excluded.nom,
                photo = excluded.photo, metier = excluded.metier, notifier = excluded.notifier""",
           (compte_id, personne["id"], personne["nom"], personne.get("photo"), personne.get("metier"),
            1 if notifier else 0, int(time.time())))


def ne_plus_suivre(compte_id, person_id):
    return db.run_n("DELETE FROM personnes_suivies WHERE compte_id = ? AND person_id = ?",
                    (compte_id, person_id))


def films_a_venir(compte_id, tmdb, pool):
    """Films à venir des personnes suivies, une fois chacun, avec ``avec`` : les
    noms des personnes suivies qui y participent."""
    taches = [(p, pool.submit(tmdb.person, p["id"])) for p in suivies(compte_id)]
    films = {}
    for p, tache in taches:
        try:
            fiche = tache.result()
        except TMDBError:
            continue            # une fiche en échec n'empêche pas les autres
        for f in fiche["a_venir"]:
            film = films.setdefault(f["tmdb_id"], {k: v for k, v in f.items() if k != "personnage"})
            film.setdefault("avec", []).append(p["nom"])
    return list(films.values())


def sorties_du_jour(compte_id, tmdb, depuis_jours=7):
    """Films des personnes suivies « à annoncer » sortis ces derniers jours (date
    française quand TMDB la connaît), pas encore annoncés et sans alerte posée à
    la main (celle-ci s'en charge)."""
    aujourd_hui = date.today()
    out, vus = [], set()
    connus = {r["tmdb_id"] for r in db.q(
        "SELECT tmdb_id FROM sorties_envoyees WHERE compte_id = ? UNION "
        "SELECT t.tmdb_id FROM alertes a JOIN titres t ON t.id = a.titre_id "
        "WHERE t.compte_id = ? AND t.type = 'film' AND a.canal = 'cine'", (compte_id, compte_id))}
    for p in suivies(compte_id):
        if not p["notifier"]:
            continue
        suivi_le = date.fromtimestamp(p["cree"] or 0)
        fiche = tmdb.person(p["id"])
        # La date de la filmographie est souvent celle des États-Unis : la date
        # française est demandée pour les films récents ou tout proches.
        bientot = (aujourd_hui + timedelta(days=15)).isoformat()
        for f in fiche["recents"] + [x for x in fiche["a_venir"] if x["date_sortie"] <= bientot]:
            if f["tmdb_id"] in connus or f["tmdb_id"] in vus:
                continue
            vus.add(f["tmdb_id"])
            jour = date.fromisoformat(tmdb.sortie_salles(f["tmdb_id"]) or f["date_sortie"])
            if jour >= suivi_le and 0 <= (aujourd_hui - jour).days <= depuis_jours:
                out.append(dict(f, personne=p["nom"]))
    return out


def noter_envoyee(compte_id, tmdb_id):
    db.run("INSERT OR IGNORE INTO sorties_envoyees (compte_id, tmdb_id, cree) VALUES (?,?,?)",
           (compte_id, tmdb_id, int(time.time())))
