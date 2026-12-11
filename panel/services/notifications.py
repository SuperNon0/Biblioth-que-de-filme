"""Notifications de Ciné : déclarées au kit, envoyées par le hub, puis BotPanel.

Ciné ne parle jamais à BotPanel directement : ``kit.notifier(...)`` envoie au
hub de la Passerelle, qui envoie à BotPanel (module à la carte « BotPanel »,
allumé ou coupé dans le hub). Ciné ne crée jamais une notification dans
BotPanel : c'est Noë qui les crée, d'après Paramètres → BotPanel (« Exemple »).

Les trois notifications existaient déjà dans BotPanel (``cinetheque_episode``,
``cinetheque_cine``, ``cinetheque_streaming``) : elles gardent leurs noms courts
(``episode``, ``cine``, ``streaming`` → ``cine_episode``… dans BotPanel) et
**toutes leurs variables d'avant, avec les mêmes noms** (on peut en ajouter,
jamais en retirer ni en renommer) :

- episode   : serie, code, titre, saison, episode, affiche, image, logo (+ personne, id)
- cine      : titre, canal, affiche, image, logo (+ personne)
- streaming : titre, plateformes, affiche, image, logo (+ personne)

Le bouton « Marquer vu » de la notification d'épisode lance l'action
``episode_vu`` (par le hub, qui vérifie la signature de BotPanel) : l'épisode
est marqué vu sur le compte de son propriétaire, comme le bouton de la fiche.
"""
import logging

from passerelle_kit import ErreurOutil

import db

log = logging.getLogger("cinetheque.notifications")

# Logo du site (PNG public, sur GitHub → joignable par Discord), variable {var:logo}.
LOGO_URL = ("https://raw.githubusercontent.com/SuperNon0/"
            "Biblioth-que-de-filme/main/panel/static/logo.png")

_kit = None


def declarer(kit):
    """Déclare les trois notifications et l'action « Marquer vu » au kit."""
    global _kit
    _kit = kit
    logo = {"logo": "Logo de Ciné (adresse)"}
    kit.notification("episode", "Nouvel épisode",
                     variables={"serie": "Nom de la série", "code": "S01E05", "titre": "Titre de l'épisode",
                                "saison": "Numéro de saison", "episode": "Numéro de l'épisode",
                                "personne": "La personne qui suit la série",
                                "affiche": "Affiche de la série (adresse)", "image": "Image de l'épisode (adresse)",
                                "id": "Numéro de l'épisode dans Ciné", **logo},
                     message="📺 **{var:serie}** : nouvel épisode {var:code}",
                     champs=[("Épisode", "{var:titre}", False), ("Saison", "{var:saison}"),
                             ("Pour", "{var:personne}")],
                     boutons=[("Marquer vu", "episode_vu")])
    kit.notification("cine", "Film au cinéma",
                     variables={"titre": "Titre du film", "canal": "Où il sort (cinéma)",
                                "personne": "La personne qui a posé l'alerte", "affiche": "Affiche (adresse)",
                                "image": "Affiche (adresse, comme affiche)", **logo},
                     message="🎬 **{var:titre}** est sorti, maintenant au {var:canal}",
                     champs=[("Pour", "{var:personne}")])
    kit.notification("streaming", "Film en streaming",
                     variables={"titre": "Titre du film", "plateformes": "Où le voir",
                                "personne": "La personne qui a posé l'alerte", "affiche": "Affiche (adresse)",
                                "image": "Affiche (adresse, comme affiche)", **logo},
                     message="📺 **{var:titre}** est disponible en streaming",
                     champs=[("Où", "{var:plateformes}"), ("Pour", "{var:personne}")])

    @kit.action("episode_vu", "Marquer l'épisode vu", donnees={"id": "Numéro de l'épisode"})
    def episode_vu(d, qui):
        return marquer_episode_vu(d.get("id"), qui)


def actif():
    """Le module BotPanel est allumé pour Ciné (dans le hub)."""
    return bool(_kit is not None and _kit.actif("botpanel"))


def envoyer(slug, **variables):
    """Envoie une notification par le hub. Vrai seulement si l'envoi a marché
    (on ne marque « notifié » qu'à cette condition)."""
    if _kit is None:
        return False
    variables.setdefault("logo", LOGO_URL)
    try:
        ok, message = _kit.notifier(slug, attendre=True, **variables)
    except Exception as exc:  # noqa: BLE001 - une notification ne casse jamais le cycle
        log.warning("Notification %s non envoyée : %s", slug, exc)
        return False
    if not ok:
        log.warning("Notification %s non envoyée : %s", slug, message)
    return ok


def marquer_episode_vu(ident, qui=""):
    """Action du bouton « Marquer vu » : l'épisode, sur le compte de son propriétaire."""
    try:
        ep_id = int(str(ident).strip())
    except (TypeError, ValueError):
        raise ErreurOutil("Numéro d'épisode illisible.") from None
    ep = db.q1("""SELECT e.id, e.saison, e.numero, e.vu, t.titre, t.compte_id
                  FROM episodes e JOIN titres t ON t.id = e.titre_id WHERE e.id = ?""", (ep_id,))
    if not ep:
        raise ErreurOutil("Cet épisode n'est plus dans Ciné.")
    code = f"S{ep['saison']:02d}E{ep['numero']:02d}"
    if ep["vu"]:
        return f"👍 {ep['titre']} {code} était déjà marqué vu."
    import auth
    from services import mcp_tools
    compte = auth.get_compte(ep["compte_id"])
    statut, data = mcp_tools.api("POST", f"/api/episode/{ep_id}/toggle", body={"action": "seen"},
                                 compte_id=compte["id"])
    if statut >= 400:
        raise ErreurOutil((data or {}).get("error") or f"Ciné a répondu {statut}.")
    db.audit("botpanel_episode_vu", acteur=f"botpanel:{qui}"[:80], cible=str(ep_id))
    return f"✅ {ep['titre']} {code} marqué vu."
