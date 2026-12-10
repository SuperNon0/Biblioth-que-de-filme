"""Identité et comptes de Ciné, derrière la Passerelle (Authentik).

Qui est connecté ? **Uniquement** le kit (``kit.utilisateur()``, qui s'appuie
sur ``passerelle_auth``) : il ne croit les en-têtes ``X-Authentik-*`` que si
``X-Passerelle-Cle`` est une clé acceptée (celle de ``site.json``, sinon
``PASSERELLE_CLE``). Pas de page de connexion, pas de mot de passe.

Qui peut entrer : Authentik (réglé dans le hub). Admin : le groupe
« authentik Admins » (``kit.est_admin()``). Les anciens rôles de Ciné
(``super_admin`` / ``membre``) et états (``pending``, ``bloque``…) restent dans
la base mais ne décident plus rien.

Ce qui ne change pas : chaque personne a SA bibliothèque. Son compte Ciné est
retrouvé **par e-mail, en minuscules**, et créé à sa première visite. Toutes les
données métier sont cloisonnées par ``compte_courant_id()`` (« voir en tant
que » compris) et les écritures gardées par ``_owns()``.

Appels internes : les outils Claude (MCP) et l'action BotPanel « Marquer vu »
rejouent les routes ``/api/*`` dans le processus (client de test Flask). Ils
portent un jeton tiré au hasard au démarrage (``INTERNE``), qui ne quitte jamais
le processus, et l'id du compte au nom duquel ils agissent ; ils passent la
garde du kit comme la personne concernée (``entetes_internes``).
"""
import hmac
import secrets
import time
from functools import wraps

from flask import g, has_request_context, jsonify, redirect, request, session

import db
import passerelle_auth as pa

# Jeton des appels internes (outils MCP, action BotPanel) : aléatoire, propre à ce processus.
INTERNE = secrets.token_urlsafe(32)
ENTETE_INTERNE = "X-Cinetheque-Interne"
ENTETE_COMPTE = "X-Cinetheque-Compte"
ENTETE_MCP = "X-Cinetheque-Mcp"

_kit = None


def brancher(kit):
    """Appelé par app.py une fois le kit créé."""
    global _kit
    _kit = kit


# ── Identité ─────────────────────────────────────────────────────────────────
def appel_interne():
    """Vrai si la requête vient du site lui-même (outil MCP, action), jamais du réseau."""
    if not has_request_context():
        return False
    recu = request.headers.get(ENTETE_INTERNE, "")
    return bool(recu) and hmac.compare_digest(recu.encode(), INTERNE.encode())


def utilisateur():
    """La personne vue par le kit (nom, e-mail, groupes), ou None."""
    if _kit is None or not has_request_context():
        return None
    return _kit.utilisateur()


def est_admin_kit():
    """La personne de la requête est admin d'Authentik (groupe des admins)."""
    return bool(_kit is not None and has_request_context() and _kit.est_admin())


def entetes_internes(compte, groupes=None):
    """En-têtes d'un appel interne au nom de ``compte`` : le jeton du processus,
    et l'identité que la garde du kit attend (clé acceptée + e-mail)."""
    cles = pa.cles_acceptees()
    email = (compte["email"] or "") if compte else ""
    if groupes is None:
        import passerelle
        groupes = [_kit.groupe_admins()] if (_kit is not None and email.lower() in passerelle.admins()) else []
    return {"X-Cinetheque": "1", ENTETE_INTERNE: INTERNE, ENTETE_COMPTE: str(compte["id"]),
            "X-Passerelle-Cle": cles[0] if cles else "",
            "X-Authentik-Email": email or "interne@cine", "X-Authentik-Username": email or "interne",
            "X-Authentik-Groups": "|".join(groupes)}


def get_compte(compte_id):
    if not compte_id:
        return None
    return db.q1("SELECT * FROM comptes WHERE id = ?", (compte_id,))


def compte_par_email(email, creer=True):
    """Compte de cet e-mail (minuscules), créé à la première visite (état « actif »)."""
    email = (email or "").strip().lower()
    if not email:
        return None
    c = db.q1("SELECT * FROM comptes WHERE email = ?", (email,))
    if c is not None or not creer:
        return c
    now = int(time.time())
    try:
        cid = db.run("INSERT INTO comptes (email, role, etat, cree, valide) "
                     "VALUES (?, 'membre', 'actif', ?, ?)", (email, now, now))
    except Exception:  # noqa: BLE001 - créé au même instant par une autre requête
        return db.q1("SELECT * FROM comptes WHERE email = ?", (email,))
    db.ensure_system_lists(cid)
    db.audit("compte_auto_cree", acteur=email, cible=email)
    return get_compte(cid)


def _noter_visite(c):
    """Dernière visite, écrite au plus une fois toutes les 10 minutes."""
    now = int(time.time())
    if c and now - (c.get("derniere_cnx") or 0) > 600:
        db.run("UPDATE comptes SET derniere_cnx = ? WHERE id = ?", (now, c["id"]))


def compte_reel():
    """Compte de la personne qui fait la requête (sans « voir en tant que »)."""
    if not has_request_context():
        return None
    if "compte_reel" in g:
        return g.compte_reel
    c = None
    if appel_interne():
        try:
            c = get_compte(int(request.headers.get(ENTETE_COMPTE, "0")))
        except ValueError:
            c = None
    else:
        u = utilisateur()
        if u is not None:
            c = compte_par_email(u.email)
            _noter_visite(c)
    g.compte_reel = c
    return c


def is_super_admin():
    """La personne réellement connectée est admin (groupe Authentik des admins)."""
    return bool(compte_reel() is not None and est_admin_kit())


def _cible_permise(cible):
    """« Voir en tant que » : jamais soi-même, jamais un autre admin."""
    import passerelle
    reel = compte_reel()
    return bool(cible and reel and cible["id"] != reel["id"]
                and (cible["email"] or "").lower() not in passerelle.admins())


def current_compte():
    """Compte *effectif* (celui consulté pendant un « voir en tant que »)."""
    if "compte" in g:
        return g.compte
    reel = compte_reel()
    c = reel
    imp = session.get("impersonator_id") if has_request_context() and not appel_interne() else None
    if imp:
        if reel and imp == reel["id"] and is_super_admin():
            cible = get_compte(session.get("compte_id"))
            if _cible_permise(cible):
                c = cible
            else:
                session.pop("impersonator_id", None)
        else:  # session d'une autre personne (ou obsolète) : ignorée
            session.pop("impersonator_id", None)
            session.pop("compte_id", None)
    g.compte = c
    return c


def compte_courant_id():
    """Id du compte effectif — clé de cloisonnement des données métier."""
    c = current_compte()
    return c["id"] if c else None


def impersonation_active():
    reel, c = compte_reel(), current_compte()
    return bool(reel and c and reel["id"] != c["id"])


def base_admin_row():
    """Compte de base (Noë) : le plus ancien compte d'un admin d'Authentik connu,
    sinon le plus ancien ancien super-admin."""
    import passerelle
    emails = passerelle.admins()
    if emails:
        marques = ",".join("?" for _ in emails)
        row = db.q1(f"SELECT * FROM comptes WHERE lower(email) IN ({marques}) ORDER BY id LIMIT 1",
                    tuple(emails))
        if row:
            return row
    return db.q1("SELECT * FROM comptes WHERE role='super_admin' ORDER BY id LIMIT 1") \
        or db.q1("SELECT * FROM comptes ORDER BY id LIMIT 1")


def acteur():
    """Auteur réel d'une action pour le journal d'audit : « mcp » pour Claude,
    sinon l'e-mail du compte réel."""
    if appel_interne() and request.headers.get(ENTETE_MCP) == "1":
        return "mcp"
    c = compte_reel()
    return c["email"] if c and c["email"] else "admin"


# ── Refus ────────────────────────────────────────────────────────────────────
def _refus(code, texte):
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error=texte, erreur=texte), code
    if code == 401:
        return _kit._page("Connexion requise", texte, 401)
    return redirect("/")


# ── Décorateurs ──────────────────────────────────────────────────────────────
def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_compte() is None:
            return _refus(401, "Passe par la Passerelle pour ouvrir ce site.")
        return view(*args, **kwargs)
    return wrapper


def super_admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if compte_reel() is None:
            return _refus(401, "Passe par la Passerelle pour ouvrir ce site.")
        if not is_super_admin():
            return _refus(403, "Réservé aux administrateurs.")
        return view(*args, **kwargs)
    return wrapper


admin_required = super_admin_required
