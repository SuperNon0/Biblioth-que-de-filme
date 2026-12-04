"""Parcours d'accès : que montrer à une personne connectée par la passerelle.

La connexion elle-même (mot de passe, Google…) est faite par Authentik, avant
le site. Ici, on regarde seulement le compte du site, retrouvé par e-mail :

    identité de la passerelle ?
       ├─ non (accès direct, en-têtes forgés) → connexion.html (401)
       └─ oui :
            compte inexistant (site géré) → demande.html
            etat == pending    → attente.html
            etat == refused    → refus.html
            etat == bloque     → bloque.html
            etat == actif      → application
"""
import time

from flask import Blueprint, redirect, render_template, url_for

import auth
import db

bp = Blueprint("auth", __name__, url_prefix="/acces")


@bp.get("")
def gateway():
    """Point d'entrée du parcours d'accès (renvoie vers l'app si tout va bien)."""
    u = auth.utilisateur()
    if u is None:
        return render_template("connexion.html"), 401
    row = auth.compte_reel()
    if row is None:
        return render_template("demande.html", email=u.email)
    etat = row["etat"]
    if etat == "actif":
        return redirect(url_for("pages.index"))
    if etat == "pending":
        return render_template("attente.html", envoye=row["cree"], email=u.email)
    if etat == "refused":
        return render_template("refus.html", email=u.email)
    if etat == "bloque":
        return render_template("bloque.html", email=u.email), 403
    return render_template("demande.html", email=u.email)


@bp.post("/demande")
def request_access():
    """Crée (ou ré-active) une demande d'accès `pending` pour cet e-mail."""
    u = auth.utilisateur()
    if u is None:
        return render_template("connexion.html"), 401
    email = u.email.lower()
    now = int(time.time())
    row = db.q1("SELECT id, etat FROM comptes WHERE email = ?", (email,))
    if row is None:
        db.run("INSERT INTO comptes (email, role, etat, cree) VALUES (?, 'membre', 'pending', ?)",
               (email, now))
        db.audit("demande_acces", acteur=email, cible=email)
    elif row["etat"] == "refused":
        db.run("UPDATE comptes SET etat = 'pending', cree = ? WHERE id = ?", (now, row["id"]))
        db.audit("redemande_acces", acteur=email, cible=email)
    return redirect(url_for("auth.gateway"))
