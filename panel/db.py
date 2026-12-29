"""Base de données SQLite de cinéthèque.

Une seule base de fichier (``library.db``) contient toute la bibliothèque :
titres (films/séries), visionnages, saisons/épisodes, listes et alertes.
Le schéma est créé/complété au démarrage (idempotent) et versionné via
``PRAGMA user_version`` pour de futures migrations douces.

Aucune dépendance externe : le module ``sqlite3`` est fourni avec Python.
"""
import json
import logging
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1

# --- schéma ---------------------------------------------------------------
SCHEMA = """
-- Fondation multi-comptes (socle « site-base », auth v2 §7) ------------------
CREATE TABLE IF NOT EXISTS comptes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT UNIQUE,                   -- e-mail (X-Authentik-Email), en minuscules
    role          TEXT NOT NULL DEFAULT 'membre',-- super_admin | membre
    etat          TEXT NOT NULL DEFAULT 'pending',-- pending | actif | refused | bloque
    mdp_hash      TEXT,                          -- ancien mot de passe (v≤29), plus utilisé
    cree          INTEGER,
    valide        INTEGER,
    bloque        INTEGER,
    derniere_cnx  INTEGER
);

CREATE TABLE IF NOT EXISTS audit (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      INTEGER NOT NULL,
    acteur  TEXT,                                -- e-mail / id de celui qui agit
    action  TEXT NOT NULL,
    cible   TEXT,                                -- e-mail / id concerné
    detail  TEXT
);

CREATE TABLE IF NOT EXISTS app_settings (
    cle     TEXT PRIMARY KEY,
    valeur  TEXT
);

CREATE TABLE IF NOT EXISTS titres (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    compte_id     INTEGER REFERENCES comptes(id) ON DELETE CASCADE,  -- propriétaire (cloisonnement)
    tmdb_id       INTEGER,                       -- NULL si ajout manuel
    type          TEXT NOT NULL,                 -- 'film' | 'serie'
    titre         TEXT NOT NULL,
    titre_vo      TEXT,
    annee         INTEGER,
    date_sortie   TEXT,
    resume        TEXT,
    genres        TEXT,                          -- JSON: ["Action", ...]
    duree         INTEGER,                       -- minutes (films)
    affiche       TEXT,                          -- chemin local (cache) ou URL
    affiche_url   TEXT,                          -- URL TMDB publique (notifs Discord)
    fond          TEXT,
    bande_annonce TEXT,                          -- clé/URL YouTube
    note_tmdb     REAL,
    pays          TEXT,
    plateformes   TEXT,                          -- JSON: [{"nom","logo"}]
    casting       TEXT,                          -- JSON: [{"id","nom","personnage","photo"}]
    equipe        TEXT,                          -- JSON: [{"id","nom","poste","photo"}]
    nb_saisons    INTEGER,                       -- séries : nombre de saisons TMDB
    generique     TEXT,                          -- films, scène cachée : pendant|apres|deux, '' = rien de connu, NULL = pas encore demandé
    statut        TEXT DEFAULT 'a_voir',         -- vu|a_voir|en_cours
    favori        INTEGER DEFAULT 0,
    ajout_manuel  INTEGER DEFAULT 0,
    rangement     TEXT,                          -- séries en cours : cote|abandon|actif (choix fait à la main)
    rangement_le  INTEGER,                       -- quand ce choix a été fait
    date_ajout    INTEGER,
    maj           INTEGER,
    fiche_maj     INTEGER,                       -- dernière relecture de la fiche chez TMDB
    UNIQUE(compte_id, tmdb_id, type)
);

CREATE TABLE IF NOT EXISTS visionnages (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    titre_id INTEGER NOT NULL REFERENCES titres(id) ON DELETE CASCADE,
    date     TEXT,                               -- 'YYYY-MM-DD' (plusieurs par jour possibles)
    cree     INTEGER
);

CREATE TABLE IF NOT EXISTS episodes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    titre_id     INTEGER NOT NULL REFERENCES titres(id) ON DELETE CASCADE,
    saison       INTEGER NOT NULL,
    numero       INTEGER NOT NULL,
    nom          TEXT,
    resume       TEXT,
    image        TEXT,
    duree        INTEGER,                        -- minutes
    date_diff    TEXT,                           -- date de diffusion
    vu           INTEGER DEFAULT 0,
    nb_vues      INTEGER DEFAULT 0,              -- revisionnages
    derniere_vue TEXT,
    notifie      INTEGER DEFAULT 0,             -- notification « nouvel épisode » envoyée
    UNIQUE(titre_id, saison, numero)
);

CREATE TABLE IF NOT EXISTS listes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    compte_id INTEGER REFERENCES comptes(id) ON DELETE CASCADE,  -- propriétaire (cloisonnement)
    nom       TEXT NOT NULL,
    systeme   TEXT,                              -- 'a_voir'|'favoris' si liste système
    cree      INTEGER,
    ordonnee  INTEGER DEFAULT 0,                 -- 1 = « dans l'ordre » (titres numérotés)
    UNIQUE(compte_id, systeme)
);

CREATE TABLE IF NOT EXISTS liste_items (
    liste_id INTEGER NOT NULL REFERENCES listes(id) ON DELETE CASCADE,
    titre_id INTEGER NOT NULL REFERENCES titres(id) ON DELETE CASCADE,
    rang     INTEGER DEFAULT 0,
    ajoute   INTEGER,
    PRIMARY KEY (liste_id, titre_id)
);

CREATE TABLE IF NOT EXISTS alertes (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    titre_id INTEGER NOT NULL REFERENCES titres(id) ON DELETE CASCADE,
    canal    TEXT DEFAULT 'cine',                -- 'cine' | 'streaming'
    vue      INTEGER DEFAULT 0,
    cree     INTEGER,
    UNIQUE(titre_id, canal)
);

-- Titres à ne plus proposer : « pas intéressé » (non), ou passé dans Swipe (passe).
CREATE TABLE IF NOT EXISTS ecartes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    compte_id INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    tmdb_id   INTEGER NOT NULL,
    type      TEXT NOT NULL,                     -- 'film' | 'serie'
    titre     TEXT,
    affiche   TEXT,
    raison    TEXT DEFAULT 'non',                -- 'non' | 'passe'
    cree      INTEGER,
    UNIQUE(compte_id, tmdb_id, type)
);

-- Acteurs et réalisateurs suivis : leurs prochains films arrivent dans Futur.
CREATE TABLE IF NOT EXISTS personnes_suivies (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    compte_id INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL,                  -- identifiant TMDB
    nom       TEXT,
    photo     TEXT,
    metier    TEXT,
    notifier  INTEGER DEFAULT 0,                 -- 1 = prévenir à la sortie de ses films
    cree      INTEGER,
    UNIQUE(compte_id, person_id)
);

-- Sorties déjà annoncées grâce à une personne suivie (une seule fois par film).
CREATE TABLE IF NOT EXISTS sorties_envoyees (
    compte_id INTEGER NOT NULL REFERENCES comptes(id) ON DELETE CASCADE,
    tmdb_id   INTEGER NOT NULL,
    cree      INTEGER,
    PRIMARY KEY (compte_id, tmdb_id)
);

CREATE TABLE IF NOT EXISTS journal (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    titre_id INTEGER NOT NULL REFERENCES titres(id) ON DELETE CASCADE,
    type     TEXT,                               -- 'film'|'serie'|'saison'|'episode'
    label    TEXT,                               -- nom d'épisode / « Saison 2 » / …
    cree     INTEGER                             -- horodatage (date + heure)
);

CREATE INDEX IF NOT EXISTS idx_titres_statut  ON titres(statut);
CREATE INDEX IF NOT EXISTS idx_titres_type    ON titres(type);
CREATE INDEX IF NOT EXISTS idx_episodes_titre ON episodes(titre_id);
CREATE INDEX IF NOT EXISTS idx_vision_titre   ON visionnages(titre_id);
CREATE INDEX IF NOT EXISTS idx_journal_cree   ON journal(cree);
CREATE INDEX IF NOT EXISTS idx_journal_titre  ON journal(titre_id);
CREATE INDEX IF NOT EXISTS idx_items_titre    ON liste_items(titre_id);
"""

_local = threading.local()
_DB_PATH = None

# Numéro qui change à chaque écriture (et à chaque démarrage) : une réponse déjà
# calculée est encore bonne tant qu'il n'a pas bougé (voir services/memo.py). Le
# site est seul à écrire dans sa base.
_ecritures = [secrets.token_hex(4), 0]


def version():
    return f"{_ecritures[0]}-{_ecritures[1]}"


def change():
    """À appeler après une écriture faite sans passer par ``run`` ni ``ensemble``."""
    _ecritures[1] += 1


def init(db_path):
    """Prépare le chemin de la base et crée le schéma si besoin."""
    global _DB_PATH
    _DB_PATH = Path(db_path)
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    conn.executescript(SCHEMA)
    _migrate(conn)
    # Les listes système (« À voir plus tard »/« Favoris ») sont créées PAR
    # compte (cloisonnement) via ensure_system_lists(), plus de seeding global.
    # Renommage une fois de l'ancien libellé « À voir » → « À voir plus tard ».
    conn.execute("UPDATE listes SET nom='À voir plus tard' "
                 "WHERE systeme='a_voir' AND nom='À voir'")
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


SYSTEM_LISTS = (("a_voir", "À voir plus tard"), ("favoris", "Favoris"))


def ensure_system_lists(compte_id):
    """Crée les listes système (« À voir », « Favoris ») d'un compte si absentes."""
    conn = connect()
    if conn.execute("SELECT COUNT(*) FROM listes WHERE compte_id = ? AND systeme IS NOT NULL",
                    (compte_id,)).fetchone()[0] >= len(SYSTEM_LISTS):
        return   # déjà là : ouvrir une page n'écrit rien dans la base
    now = int(time.time())
    for systeme, nom in SYSTEM_LISTS:
        conn.execute(
            "INSERT OR IGNORE INTO listes (compte_id, nom, systeme, cree) "
            "VALUES (?, ?, ?, ?)", (compte_id, nom, systeme, now))
    conn.commit()
    change()


def audit(action, acteur=None, cible=None, detail=None):
    """Journalise une action sensible (validation, blocage, impersonation…)."""
    run("INSERT INTO audit (ts, acteur, action, cible, detail) VALUES (?,?,?,?,?)",
        (int(time.time()), acteur, action, cible, detail))


def _backup_once(suffix="avant-comptes"):
    """Copie la base une seule fois avant la migration cloisonnement (sécurité)."""
    if _DB_PATH is None:
        return
    bak = _DB_PATH.with_name(_DB_PATH.name + f".bak-{suffix}")
    if _DB_PATH.exists() and not bak.exists():
        import shutil
        shutil.copy2(_DB_PATH, bak)


def sauvegarde_datee(db_file, version=None, motif=None, garder=10):
    """Copie datée de la base, faite AVANT toute migration au démarrage.

    Une copie par version du site (``data/sauvegardes/library-AAAAMMJJ-HHMMSS-
    avant-v<version>.db``), par l'API de sauvegarde de SQLite (cohérente même
    base ouverte). Les ``garder`` plus récentes sont conservées. Renvoie le
    chemin de la copie, ou None si rien n'a été fait (base absente, déjà faite).
    """
    src = Path(db_file)
    if not src.exists() or src.stat().st_size == 0:
        return None
    dossier = src.parent / "sauvegardes"
    repere = dossier / ".derniere-version"
    version = version or "inconnue"
    try:
        if motif is None and repere.read_text(encoding="utf-8").strip() == version:
            return None
    except OSError:
        pass
    dossier.mkdir(parents=True, exist_ok=True)
    dest = dossier / f"{src.stem}-{time.strftime('%Y%m%d-%H%M%S')}-{motif or 'avant-v' + version}.db"
    source = sqlite3.connect(src, timeout=30)
    cible = sqlite3.connect(dest)
    try:
        source.backup(cible)
    finally:
        cible.close()
        source.close()
    if motif is None:
        repere.write_text(version, encoding="utf-8")
    anciennes = sorted(dossier.glob(f"{src.stem}-*.db"))
    for vieille in anciennes[:-garder]:
        vieille.unlink(missing_ok=True)
    return str(dest)


def bootstrap_accounts(superadmin_email="", superadmin_hash=None):
    """Amorce le super-admin et cloisonne le contenu existant (idempotent).

    - installation neuve (aucun super-admin) : crée le super-admin de base avec
      ``superadmin_email`` (il sera reconnu par la passerelle grâce à cet e-mail) ;
    - ajoute ``compte_id`` sur ``titres``/``listes`` si absent ;
    - remplace l'ancienne unicité globale par une unicité PAR compte ;
    - rattache TOUT le contenu orphelin (compte_id NULL) au super-admin de base.
    Aucune donnée n'est supprimée. Une sauvegarde ``.bak-avant-comptes`` est
    posée avant la première migration.
    """
    conn = connect()
    email = (superadmin_email or "").strip().lower() or None

    # Super-admin de base : s'il n'existe aucun super-admin, on l'amorce —
    # mais uniquement si on a de quoi le connecter (mot de passe et/ou e-mail).
    row = conn.execute(
        "SELECT id, email FROM comptes WHERE role='super_admin' ORDER BY id LIMIT 1"
    ).fetchone()
    if row is None:
        if not superadmin_hash and not email:
            return  # rien pour se connecter : on n'amorce pas de super-admin fantôme
        now = int(time.time())
        cur = conn.execute(
            "INSERT INTO comptes (email, role, etat, mdp_hash, cree, valide) "
            "VALUES (?, 'super_admin', 'actif', ?, ?, ?)",
            (email, superadmin_hash, now, now))
        conn.commit()
        base_id = cur.lastrowid
    else:
        base_id = row["id"]

    _cloisonner_existant(conn, base_id)
    # Recrée les éventuels index perdus lors d'une reconstruction de table.
    conn.executescript(SCHEMA)
    conn.commit()
    ensure_system_lists(base_id)


def _cloisonner_existant(conn, base_id):
    """Ajoute compte_id (si absent) et rattache le contenu orphelin au base_id."""
    tcols = {r[1] for r in conn.execute("PRAGMA table_info(titres)")}
    lcols = {r[1] for r in conn.execute("PRAGMA table_info(listes)")}
    if "compte_id" in tcols and "compte_id" in lcols:
        # Colonnes déjà là : il reste juste à rattacher d'éventuels orphelins.
        conn.execute("UPDATE titres SET compte_id=? WHERE compte_id IS NULL", (base_id,))
        conn.execute("UPDATE listes SET compte_id=? WHERE compte_id IS NULL", (base_id,))
        conn.commit()
        return

    _backup_once()  # sauvegarde de la base avant de toucher au schéma existant
    conn.executescript("PRAGMA foreign_keys=OFF;")
    if "compte_id" not in tcols:
        conn.execute("ALTER TABLE titres ADD COLUMN compte_id INTEGER REFERENCES comptes(id)")
    if "compte_id" not in lcols:
        conn.execute("ALTER TABLE listes ADD COLUMN compte_id INTEGER REFERENCES comptes(id)")
    conn.execute("UPDATE titres SET compte_id=? WHERE compte_id IS NULL", (base_id,))
    conn.execute("UPDATE listes SET compte_id=? WHERE compte_id IS NULL", (base_id,))
    # Remplace l'ancienne unicité globale par une unicité par compte.
    _rebuild_unique(conn, "titres", "UNIQUE(compte_id, tmdb_id, type)")
    _rebuild_unique(conn, "listes", "UNIQUE(compte_id, systeme)")
    conn.executescript("PRAGMA foreign_keys=ON;")
    conn.commit()


def _rebuild_unique(conn, table, new_unique):
    """Recrée `table` en remplaçant sa contrainte UNIQUE, ids et données préservés.

    Ne recrée QUE si l'unicité voulue n'est pas déjà en place (idempotent).
    """
    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not sql or new_unique in (sql[0] or ""):
        return
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    collist = ", ".join(cols)
    # Reconstruit la définition en repartant du CREATE existant (colonnes déjà
    # présentes, y compris compte_id ajouté juste avant), en réécrivant l'UNIQUE.
    body = _replace_unique_clause(sql[0], new_unique)
    tmp = f"{table}__new"
    body = body.replace(f"TABLE IF NOT EXISTS {table}", f"TABLE {tmp}") \
               .replace(f"TABLE {table}", f"TABLE {tmp}", 1)
    conn.executescript(body)
    conn.execute(f"INSERT INTO {tmp} ({collist}) SELECT {collist} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE {tmp} RENAME TO {table}")


def _replace_unique_clause(create_sql, new_unique):
    """Remplace toute clause UNIQUE(...) d'un CREATE TABLE par `new_unique`."""
    import re
    if re.search(r"UNIQUE\s*\([^)]*\)", create_sql or ""):
        return re.sub(r"UNIQUE\s*\([^)]*\)", new_unique, create_sql, count=1)
    # Aucune UNIQUE existante : on l'insère avant la parenthèse finale.
    idx = create_sql.rstrip().rfind(")")
    return create_sql[:idx] + ",\n    " + new_unique + "\n" + create_sql[idx:]


def _migrate(conn):
    """Ajoute les colonnes manquantes sur une base déjà créée (migration douce)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(titres)")}
    if "casting" not in cols:
        conn.execute("ALTER TABLE titres ADD COLUMN casting TEXT")
    if "equipe" not in cols:
        conn.execute("ALTER TABLE titres ADD COLUMN equipe TEXT")
    if "nb_saisons" not in cols:
        conn.execute("ALTER TABLE titres ADD COLUMN nb_saisons INTEGER")
    if "affiche_url" not in cols:
        conn.execute("ALTER TABLE titres ADD COLUMN affiche_url TEXT")
    # Séries mises de côté ou abandonnées (v31.3).
    if "rangement" not in cols:
        conn.execute("ALTER TABLE titres ADD COLUMN rangement TEXT")
        conn.execute("ALTER TABLE titres ADD COLUMN rangement_le INTEGER")
    # Plateformes, note, date de sortie… : relues de temps en temps (v31.5).
    if "fiche_maj" not in cols:
        conn.execute("ALTER TABLE titres ADD COLUMN fiche_maj INTEGER")
    # Scène pendant ou après le générique (v31.6). Vide : la fiche est à relire.
    if "generique" not in cols:
        conn.execute("ALTER TABLE titres ADD COLUMN generique TEXT")
    ep_cols = {r[1] for r in conn.execute("PRAGMA table_info(episodes)")}
    if "notifie" not in ep_cols:
        conn.execute("ALTER TABLE episodes ADD COLUMN notifie INTEGER DEFAULT 0")
    # Listes « dans l'ordre » (sagas) : titres numérotés, prochain à voir en avant.
    li_cols = {r[1] for r in conn.execute("PRAGMA table_info(listes)")}
    if "ordonnee" not in li_cols:
        conn.execute("ALTER TABLE listes ADD COLUMN ordonnee INTEGER DEFAULT 0")
        # Sagas déjà importées (« … ordre de sortie », « Terre du Milieu »…) :
        # elles se regardent dans l'ordre, on les numérote d'office.
        conn.execute("UPDATE listes SET ordonnee = 1 WHERE systeme IS NULL AND "
                     "(nom LIKE '%ordre%' OR nom LIKE 'Terre du Milieu%')")
    # Supprime l'ancienne contrainte UNIQUE(titre_id, date) sur visionnages,
    # pour autoriser plusieurs visionnages le même jour.
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='visionnages'"
    ).fetchone()
    if row and "UNIQUE" in (row[0] or ""):
        conn.executescript("""
            PRAGMA foreign_keys=OFF;
            CREATE TABLE visionnages_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                titre_id INTEGER NOT NULL REFERENCES titres(id) ON DELETE CASCADE,
                date TEXT, cree INTEGER
            );
            INSERT INTO visionnages_new (id, titre_id, date, cree)
                SELECT id, titre_id, date, cree FROM visionnages;
            DROP TABLE visionnages;
            ALTER TABLE visionnages_new RENAME TO visionnages;
            PRAGMA foreign_keys=ON;
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_vision_titre ON visionnages(titre_id)")
    # Amorce le journal des films depuis les visionnages existants (une fois),
    # pour que l'historique ne parte pas vide. Les épisodes/séries se logueront
    # à partir de maintenant (on n'avait pas leur horodatage précis avant).
    if not conn.execute("SELECT 1 FROM journal LIMIT 1").fetchone():
        conn.execute(
            "INSERT INTO journal (titre_id, type, label, cree) "
            "SELECT titre_id, 'film', '', cree FROM visionnages WHERE cree IS NOT NULL")
    conn.commit()


def connect():
    """Connexion SQLite propre à chaque thread (Flask est multi-thread)."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(_DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        # Avec le journal WAL, NORMAL ne force plus le disque à chaque écriture
        # (0,1 à 0,3 s à chaque fois sur un serveur chargé) : la base reste
        # saine après une coupure de courant, seule la toute dernière seconde
        # d'écritures peut manquer.
        conn.execute("PRAGMA synchronous = NORMAL")
        _local.conn = conn
    return conn


def fermer():
    """Referme la connexion du fil d'exécution (travaux d'arrière-plan qui se
    terminent) : elle ne reste pas ouverte pour rien."""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        _local.conn = None
        conn.close()


def q(sql, params=()):
    """Requête de lecture → liste de dicts."""
    cur = connect().execute(sql, params)
    return [dict(row) for row in cur.fetchall()]


def q1(sql, params=()):
    """Requête de lecture → un dict ou None."""
    cur = connect().execute(sql, params)
    row = cur.fetchone()
    return dict(row) if row else None


def _ecrire(sql, params):
    """Exécute une écriture et la valide. En cas d'erreur, la transaction est
    annulée : sinon la connexion (propre au thread) garde le verrou d'écriture
    et bloque toute la base — des heures pour le thread du planificateur."""
    conn = connect()
    if getattr(_local, "groupe", 0):       # dans « with db.ensemble() » : un seul
        return conn.execute(sql, params)   # enregistrement, à la fin du bloc
    try:
        cur = conn.execute(sql, params)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    change()
    return cur


@contextmanager
def ensemble():
    """Plusieurs écritures enregistrées d'un coup : tout, ou rien si l'une échoue.

    Marquer 30 épisodes faisait 60 enregistrements sur le disque (un par
    ``run``) ; ici, un seul. Les blocs s'imbriquent : c'est le plus extérieur
    qui enregistre. Ne pas y faire d'appel réseau (la base reste verrouillée en
    écriture jusqu'à la fin du bloc)."""
    conn = connect()
    if getattr(_local, "groupe", 0):
        yield
        return
    _local.groupe = 1
    try:
        yield
        conn.commit()
        change()
    except BaseException:
        conn.rollback()
        raise
    finally:
        _local.groupe = 0


def run(sql, params=()):
    """Écriture → identifiant de la ligne insérée (lastrowid)."""
    return _ecrire(sql, params).lastrowid


def run_n(sql, params=()):
    """Écriture → nombre de lignes touchées (0 = rien trouvé, pour un 404)."""
    return _ecrire(sql, params).rowcount


def rollback_open():
    """Annule une transaction restée ouverte sur la connexion du thread (filet
    de sécurité en fin de requête et entre deux cycles du planificateur)."""
    _local.groupe = 0
    conn = getattr(_local, "conn", None)
    if conn is not None and conn.in_transaction:
        conn.rollback()


def log_event(titre_id, type_, label="", cree=None):
    """Ajoute une entrée au journal de visionnage (date + heure = maintenant, ou
    ``cree``) et renvoie son id (pour pouvoir l'annuler)."""
    return run("INSERT INTO journal (titre_id, type, label, cree) VALUES (?,?,?,?)",
               (titre_id, type_, label, cree or int(time.time())))


def get_setting(cle, default=None):
    """Réglage éditable stocké en base (app_settings), sinon `default`."""
    row = q1("SELECT valeur FROM app_settings WHERE cle = ?", (cle,))
    return row["valeur"] if row else default


def set_setting(cle, valeur):
    """Écrit/écrase un réglage en base (app_settings)."""
    run("INSERT INTO app_settings (cle, valeur) VALUES (?, ?) "
        "ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur", (cle, valeur))


def jload(value, default):
    """Décode un champ JSON stocké en texte, avec valeur de repli."""
    if not value:
        return default
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return default
