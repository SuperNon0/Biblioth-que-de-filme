"""Identité et comptes de cinéthèque, derrière la passerelle Authentik.

Qui est connecté ? **Uniquement** ``passerelle_auth.utilisateur()`` (kit de la
passerelle, copié tel quel) : il ne croit les en-têtes ``X-Authentik-*`` que si
``X-Passerelle-Cle`` vaut ``PASSERELLE_CLE``. Plus de page de connexion, plus
de mot de passe propre au site : Authentik connecte la personne
avant qu'elle n'arrive ici.

Le site garde SA table ``comptes`` (rôles, état, données cloisonnées par
``compte_id``). La personne y est retrouvée **par e-mail, en minuscules**, à
chaque visite ; sur un site « perso » (``cap_account_management=off``), un
e-mail inconnu crée tout seul un compte ``actif`` (modèle exemple_comptes.py).
Les rôles restent ceux du site (``super_admin`` / ``membre``) ; qui peut ENTRER
se règle dans le hub (« Réservé à certains groupes »).

Appels internes : les outils du connecteur Claude (MCP) rejouent les routes
``/api/*`` dans le processus (client de test Flask). Ils se présentent avec un
jeton tiré au hasard au démarrage (``INTERNE``), qui ne quitte jamais le
processus, et l'id du compte au nom duquel ils agissent.

La session Flask ne sert plus qu'au « voir en tant que » (impersonation) : elle
ne suffit jamais à être reconnu, il faut aussi l'identité de la passerelle.
"""
import hmac
import secrets
import time
from functools import wraps

from flask import (current_app, g, jsonify, redirect, render_template, request,
                   session, url_for)

import db
import passerelle_auth as pa

# Jeton des appels internes (outils MCP) : aléatoire, propre à ce processus.
INTERNE = secrets.token_urlsafe(32)
ENTETE_INTERNE = "X-Cinetheque-Interne"
ENTETE_COMPTE = "X-Cinetheque-Compte"
ENTETE_MCP = "X-Cinetheque-Mcp"


def _cfg():
    return current_app.config["APP_CONFIG"]


def access_managed():
    """True = site « géré » (comptes validés) ; False = site « perso » (auto-actif)."""
    import permissions
    return permissions.capability_level("account_management") != "off"


# ── Identité ─────────────────────────────────────────────────────────────────
def appel_interne():
    """Vrai si la requête vient du site lui-même (outil MCP), jamais du réseau."""
    recu = request.headers.get(ENTETE_INTERNE, "")
    return bool(recu) and hmac.compare_digest(recu.encode(), INTERNE.encode())


def utilisateur():
    """La personne vue par la passerelle (nom, e-mail, groupes), ou None."""
    return pa.utilisateur()


def get_compte(compte_id):
    if not compte_id:
        return None
    return db.q1("SELECT * FROM comptes WHERE id = ?", (compte_id,))


def compte_par_email(email, creer=True, admin_passerelle=False):
    """Compte de cet e-mail (minuscules). Créé s'il manque sur un site « perso ».

    Le premier compte d'une installation neuve (aucun super-admin) devient
    super-admin s'il est admin de la passerelle ou s'il porte ``superadmin_email``.
    """
    email = (email or "").strip().lower()
    if not email:
        return None
    c = db.q1("SELECT * FROM comptes WHERE email = ?", (email,))
    if c is not None or not creer or access_managed():
        return c
    now = int(time.time())
    voulu = (_cfg().get("superadmin_email") or "").strip().lower()
    aucun_admin = db.q1("SELECT 1 FROM comptes WHERE role='super_admin'") is None
    role = "super_admin" if aucun_admin and (admin_passerelle or email == voulu) else "membre"
    try:
        cid = db.run("INSERT INTO comptes (email, role, etat, cree, valide) "
                     "VALUES (?, ?, 'actif', ?, ?)", (email, role, now, now))
    except Exception:  # noqa: BLE001 - créé au même instant par une autre requête
        return db.q1("SELECT * FROM comptes WHERE email = ?", (email,))
    db.ensure_system_lists(cid)
    db.audit("compte_auto_cree", acteur=email, cible=email, detail=role)
    return get_compte(cid)


def _noter_visite(c):
    """Dernière visite, écrite au plus une fois toutes les 10 minutes."""
    now = int(time.time())
    if c and now - (c.get("derniere_cnx") or 0) > 600:
        db.run("UPDATE comptes SET derniere_cnx = ? WHERE id = ?", (now, c["id"]))


def compte_reel():
    """Compte de la personne qui fait la requête (sans « voir en tant que »)."""
    if "compte_reel" in g:
        return g.compte_reel
    c = None
    if appel_interne():
        try:
            c = get_compte(int(request.headers.get(ENTETE_COMPTE, "0")))
        except ValueError:
            c = None
    else:
        u = pa.utilisateur()
        if u is not None:
            c = compte_par_email(u.email, admin_passerelle=u.admin)
            _noter_visite(c)
    g.compte_reel = c
    return c


def current_compte():
    """Compte *effectif* (celui consulté pendant un « voir en tant que »)."""
    if "compte" in g:
        return g.compte
    reel = compte_reel()
    c = reel
    imp = session.get("impersonator_id")
    if imp:
        if reel and imp == reel["id"] and reel["role"] == "super_admin" and reel["etat"] == "actif":
            cible = get_compte(session.get("compte_id"))
            if cible and cible["etat"] == "actif" and cible["role"] != "super_admin":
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


def is_super_admin():
    """Rôle réel (celui de l'impersonateur pendant un « voir en tant que »)."""
    c = compte_reel()
    return bool(c and c["role"] == "super_admin" and c["etat"] == "actif")


def base_admin_row():
    """Super-admin « de base » : le plus ancien super-admin actif (Noë)."""
    return db.q1("SELECT * FROM comptes WHERE role='super_admin' AND etat='actif' "
                 "ORDER BY id LIMIT 1")


def is_base_admin():
    c, base = compte_reel(), base_admin_row()
    return bool(c and base and c["id"] == base["id"])


def acteur():
    """Auteur réel d'une action pour le journal d'audit : « mcp » pour le
    connecteur Claude, sinon l'e-mail du compte réel."""
    if appel_interne() and request.headers.get(ENTETE_MCP) == "1":
        return "mcp"
    c = compte_reel()
    return c["email"] if c and c["email"] else "admin"


# ── Refus ────────────────────────────────────────────────────────────────────
def _refus_connexion():
    """Personne sans identité de la passerelle (accès direct, en-têtes forgés…)."""
    if request.path.startswith("/api/"):
        return jsonify(error="Connexion requise."), 401
    return render_template("connexion.html"), 401


# ── Décorateurs ──────────────────────────────────────────────────────────────
def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        c = current_compte()
        if c is None and compte_reel() is None and not appel_interne() \
                and pa.utilisateur() is None:
            return _refus_connexion()
        if c is None or c["etat"] != "actif":
            if request.path.startswith("/api/"):
                return jsonify(error="Compte inactif ou en attente."), 403
            return redirect(url_for("auth.gateway"))
        return view(*args, **kwargs)
    return wrapper


def super_admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if compte_reel() is None:
            if pa.utilisateur() is None and not appel_interne():
                return _refus_connexion()
            if request.path.startswith("/api/"):
                return jsonify(error="Compte inactif ou en attente."), 403
            return redirect(url_for("auth.gateway"))
        if not is_super_admin():
            if request.path.startswith("/api/"):
                return jsonify(error="Réservé au super-admin"), 403
            return redirect(url_for("pages.index"))
        return view(*args, **kwargs)
    return wrapper
