"""Ce que Ciné déclare au kit de la Passerelle (``passerelle_kit/``, copié tel quel).

Le kit apporte les adresses et les écrans communs à tous les sites de Noë
(Paramètres, Apparence, Mon compte, Mes données, Mise à jour, Journal, Version,
Claude (MCP), BotPanel…). Ciné y ajoute ici :

- ses sections de Paramètres : TMDB (réglages du kit), Mes plateformes, Page
  d'accueil, Affichage, Entretien et Personnes (dessinées par ``js/parametres.js``) ;
- Mes données (format commun ``cine-export/1``, voir ``services/donnees.py``) ;
- ses trois notifications BotPanel et l'action « Marquer vu »
  (``services/notifications.py``) ;
- ses outils Claude, mêmes noms et mêmes paramètres qu'avant
  (``services/mcp_tools.py``) ;
- les pages que l'outil commun ``site`` ouvre pour « verifier ».
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import passerelle_auth as pa
from passerelle_kit import Kit, Reglage

RACINE = Path(__file__).resolve().parent.parent      # le dépôt (= /opt/cinetheque en production)
kit: Kit | None = None

# Réglages secrets : ils entrent, mais ne ressortent jamais (écran, hub, Claude).
SECRETS = ("tmdb_api_key",)
MASQUE = "•••••••• (enregistrée)"


class KitCine(Kit):
    """Le kit, sans les clés dans ce qu'il renvoie : ``/api/commun/reglages`` et
    ``/api/commun/contrat`` donnaient la clé TMDB en clair au navigateur et à Claude,
    alors que l'écran dit qu'elle n'est plus affichée."""

    def valeurs(self, admin: bool = True) -> dict:
        return {cle: (MASQUE if v else "") if cle in SECRETS else v
                for cle, v in super().valeurs(admin=admin).items()}

    def enregistrer(self, changes: dict) -> dict:
        """Le masque renvoyé tel quel garde la clé d'avant ; un bout de masque est refusé."""
        propres = {c: v for c, v in changes.items() if not (c in SECRETS and v == MASQUE)}
        for cle in SECRETS:
            if "•" in str(propres.get(cle) or ""):
                raise ValueError("Colle la clé entière, sans les points.")
        return super().enregistrer(propres) if propres else {}

# Textes d'aide des réglages TMDB (repris des bulles « ? » d'avant).
AIDE_CLE = ("Gratuite sur themoviedb.org (Paramètres → API, clé « API Key (v3 auth) ») : elle remplit "
            "les fiches, la recherche et les suggestions. Visible des admins seulement.")
AIDE_LANGUE = ("La langue des résumés, titres et fiches venus de TMDB, écrite comme fr-FR (français) "
               "ou en-US (anglais).")
AIDE_PAYS = ("Le code du pays en 2 lettres (FR, BE, CA…) : les plateformes de streaming et les dates de "
             "sortie suivent ce pays.")
AIDE_FUSEAU = ("Sert à savoir quel jour on est : un épisode est « diffusé » et une alerte part à minuit "
               "dans ce fuseau (ex. Europe/Paris).")

REGLAGES_TMDB = ("tmdb_api_key", "tmdb_language", "tmdb_region", "timezone")


def version_fichier() -> str | None:
    """Version du site (première entrée de nouveautes.json, sinon fichier VERSION), sans contexte Flask."""
    try:
        liste = json.loads((RACINE / "nouveautes.json").read_text(encoding="utf-8"))
        if isinstance(liste, list) and liste and liste[0].get("version"):
            return str(liste[0]["version"])
    except (OSError, ValueError, AttributeError):
        pass
    try:
        return (RACINE / "VERSION").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def creer(app, cfg) -> Kit:
    """Crée le kit sur l'appli, puis déclare tout ce qui est propre à Ciné."""
    global kit
    # Claude doit rester connecté : le guichet OAuth signait ses jetons avec
    # PASSERELLE_CLE (PASSERELLE_MCP_SECRET vide). Sans cette ligne, le kit tirerait
    # une clé neuve et les jetons de Claude ne vaudraient plus rien (comme BotPanel).
    if not os.environ.get("PASSERELLE_MCP_SECRET", "").strip() and len(pa._cle_passerelle()) >= 32:
        os.environ["PASSERELLE_MCP_SECRET"] = pa._cle_passerelle()
    # Même compteur « Déconnecter Claude » qu'avant (réglé dans config.py, dossier de données).
    os.environ.setdefault("PASSERELLE_MCP_FICHIER", str(Path(cfg["data_dir"]) / "mcp-oauth.json"))

    kit = KitCine(app, id="cine", nom="Ciné", donnees=Path(cfg["data_dir"]) / "kit", identite="plusieurs",
                  nouveautes="../nouveautes.json", icones="static/icones")

    _menus(kit)
    _sections(kit)

    from services import donnees, mcp_tools, notifications
    kit.donnees(donnees.exporter, donnees.importer)
    notifications.declarer(kit)
    mcp_tools.declarer(kit)

    # Pages ouvertes par l'outil Claude « site » (action verifier), en plus de celles du kit.
    kit.parcours += ["/api/version", "/api/settings", "/api/prefs", "/api/library", "/api/library/genres",
                     "/api/lists", "/api/lists/presets", "/api/stats", "/api/journal", "/api/roulette",
                     "/api/moi", "/api/comptes", "/api/ecartes", "/api/people/suivies", "/api/commun/botpanel", "/static/style.css",
                     "/static/js/commun.js", "/static/js/fiche.js"]

    _brancher_ancien_import(app)
    return kit


def _menus(k: Kit) -> None:
    """Les pages de Ciné. Le hub dessine toute la barre avec (menu de gauche, onglets, « Plus », bas de
    barre) : Ciné n'en dessine plus (voir passerelle/docs/barre-commune.md du dépôt site). Site à une seule
    page : chaque page est une ancre, le menu s'allume avec elle. Le nombre de titres de la Bibliothèque
    dépend de la personne : il est posé par la page (Commun.pastille dans cartes.js). « Mes listes » :
    Commun.groupe dans navigation.js. Paramètres et Se déconnecter sont en bas de la barre commune ; le
    bouton Aide du bas ouvre la page #aide de Ciné."""
    k.menu("Accueil", "/#accueil", icone="home", onglet=True)
    k.menu("Bibliothèque", "/#bibliotheque", icone="lib", onglet=True)
    k.menu("Découvrir", "/#decouvrir", icone="compass", onglet=True)
    k.menu("Futur", "/#futur", icone="bell", onglet=True)   # 4e onglet, quand le hub en permet 4
    k.menu("Listes", "/#listes", icone="list")
    k.menu("Profil", "/#profil", icone="chart")
    k.menu("Aide", "/#aide", icone="help")


def _sections(k: Kit) -> None:
    k.section("tmdb", "TMDB", icone="key", sous="Clé, langue, pays, fuseau", libre=True,
              intro="TMDB remplit les fiches, la recherche et les suggestions.",
              reglages=[
                  Reglage("tmdb_api_key", "texte", "", "Clé API TMDB", aide=AIDE_CLE),
                  Reglage("tmdb_language", "texte", "fr-FR", "Langue des fiches", aide=AIDE_LANGUE),
                  Reglage("tmdb_region", "texte", "FR", "Pays des sorties et des plateformes", aide=AIDE_PAYS),
                  Reglage("timezone", "texte", "Europe/Paris", "Fuseau horaire", aide=AIDE_FUSEAU),
              ])
    k.section("plateformes", "Mes plateformes", icone="tv", sous="Tes abonnements de streaming", libre=True,
              intro="Les services cochés passent en premier dans « Où regarder », avec la mention « Inclus », "
                    "et servent au filtre « Sur mes plateformes » de Découvrir.")
    k.section("page-accueil", "Page d'accueil", icone="home", sous="Rangées, « Reprendre », ce qui est proposé", libre=True,
              admin=False,
              intro="Les rangées de ton accueil et leur ordre, et ce que Ciné ne doit plus te proposer. "
                    "Propre à ton compte.")
    k.section("affichage", "Affichage", icone="grid", sous="Affiches et bibliothèque", libre=True, admin=False,
              intro="La taille des affiches, leur titre et l'affichage de ta bibliothèque. Propre à ton compte ; "
                    "la couleur et le thème sont dans Apparence, pour tous les sites.")
    k.section("entretien", "Entretien", icone="wrench", sous="Réparer, tout remettre à zéro", libre=True,
              admin=False,
              intro="« Réparer les données » corrige les incohérences de ta bibliothèque sans rien supprimer. "
                    "« Tout remettre à zéro » efface ta bibliothèque, après une sauvegarde de la base.")
    k.section("personnes", "Personnes", icone="users", sous="Qui utilise Ciné, voir en tant que", libre=True,
              intro="Chaque personne qui entre par la Passerelle a sa propre bibliothèque. « Voir en tant que » "
                    "montre Ciné comme cette personne le voit.")


def reprendre_reglages() -> None:
    """Au premier démarrage avec le kit : les valeurs TMDB d'avant (base, settings.json,
    .env, config.json) deviennent des réglages du kit. Rien n'est effacé."""
    import settings_store
    enregistres = kit._reglages_enregistres()
    a_garder = {}
    for cle in REGLAGES_TMDB:
        if cle in enregistres:
            continue
        valeur = settings_store.ancienne_valeur(cle)
        if isinstance(valeur, str) and valeur.strip():
            a_garder[cle] = valeur.strip()
    if a_garder:
        kit.enregistrer(a_garder)


def admins() -> set[str]:
    """E-mails (minuscules) des admins d'Authentik qui peuvent ouvrir Ciné (kit.comptes())."""
    if kit is None:
        return set()
    return {(c.get("email") or c["id"]).lower() for c in kit.comptes() if c.get("admin")} | \
        {c["id"].lower() for c in kit.comptes() if c.get("admin")}


def nom_de(email: str) -> str:
    """Le nom d'une personne (Authentik), sinon son e-mail."""
    c = kit.compte(email) if kit is not None and email else None
    return (c or {}).get("nom") or email or ""


# ----------------------------------------------------------------- anciens exports
def _brancher_ancien_import(app) -> None:
    """« Mes données » sait encore lire un export d'avant le kit.

    Le kit n'accepte que le format commun (``cine-export/1``). Un ancien fichier
    (``{"version": 2, "titres": [...], …}``) est rangé dans ce format, à
    l'identique, juste avant que le kit le lise. Rien d'autre ne change."""
    from flask import request

    @app.before_request
    def _ancien_export():
        if request.path != "/api/commun/donnees/import" or request.method != "POST":
            return None
        corps = request.get_json(silent=True)
        d = corps.get("donnees") if isinstance(corps, dict) else None
        if isinstance(d, dict) and "format" not in d and isinstance(d.get("titres"), list):
            corps = dict(corps, donnees={"format": "cine-export/1", "site": "cine", "donnees": d})
            request._cached_json = (corps, corps)   # lu ensuite par le kit (get_json)
        return None
