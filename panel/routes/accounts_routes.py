"""Personnes et « voir en tant que » (admins seulement).

Qui peut entrer sur Ciné se règle dans Authentik (le hub). Ici :

- ``GET /api/comptes`` : les personnes qui utilisent Ciné, chacune avec SA
  bibliothèque (comptes de Ciné, retrouvés par e-mail), complétées par ce que la
  Passerelle en sait (``kit.comptes()`` : nom, admin, peut encore entrer) ;
- « voir en tant que » : un admin regarde Ciné comme une autre personne le voit.

Aucun compte n'est supprimé ni modifié ici : ce qui ne sert plus reste dans la base.
"""
import time

from flask import Blueprint, jsonify, session

import auth
import db
import passerelle

bp = Blueprint("accounts", __name__)


def _fmt(ts):
    return time.strftime("%d/%m/%Y", time.localtime(ts)) if ts else None


@bp.get("/api/comptes")
@auth.super_admin_required
def api_comptes():
    connus = {c["id"]: c for c in (passerelle.kit.comptes() if passerelle.kit else [])}
    admins = passerelle.admins()
    reel = auth.compte_reel()
    lignes = db.q("SELECT c.*, (SELECT COUNT(*) FROM titres t WHERE t.compte_id = c.id) AS nb_titres "
                  "FROM comptes c ORDER BY c.id")
    out = []
    for r in lignes:
        email = (r["email"] or "").lower()
        p = connus.get(email)
        out.append({"id": r["id"], "email": r["email"], "nom": (p or {}).get("nom") or "",
                    "admin": email in admins, "moi": bool(reel and reel["id"] == r["id"]),
                    "passerelle": p is not None, "titres": r["nb_titres"],
                    "cree": _fmt(r["cree"]), "derniere_visite": _fmt(r["derniere_cnx"])})
    return jsonify(comptes=out, passerelle_connue=bool(connus),
                   en_tant_que=auth.compte_courant_id() if auth.impersonation_active() else None)


# ── « voir en tant que » ─────────────────────────────────────────────────────
@bp.post("/api/comptes/<int:compte_id>/impersonate")
@auth.super_admin_required
def impersonate(compte_id):
    if auth.impersonation_active():
        return jsonify(error="Tu regardes déjà en tant qu'une autre personne."), 400
    cible = auth.get_compte(compte_id)
    if not auth._cible_permise(cible):
        return jsonify(error="Impossible de voir en tant que cette personne."), 400
    session["impersonator_id"] = auth.compte_reel()["id"]
    session["compte_id"] = cible["id"]
    db.audit("impersonate_start", acteur=auth.acteur(), cible=cible["email"])
    return jsonify(ok=True)


@bp.post("/api/impersonate/stop")
def impersonate_stop():
    if not session.get("impersonator_id"):
        return jsonify(error="Aucun « voir en tant que » en cours."), 400
    cible = auth.get_compte(session.get("compte_id"))
    session.pop("impersonator_id", None)
    session.pop("compte_id", None)
    db.audit("impersonate_stop", acteur=auth.acteur(), cible=cible["email"] if cible else None)
    return jsonify(ok=True)
