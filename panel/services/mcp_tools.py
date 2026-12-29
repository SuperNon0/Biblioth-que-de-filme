"""Outils Claude (MCP) propres à Ciné, déclarés au kit (``@kit.outil``).

Le kit sert ``/api/mcp`` et son guichet OAuth, et ajoute l'outil commun
``site`` (etat, journal, verifier, comptes, mettre_a_jour, revenir), qui
remplace les anciens ``etat_du_site``, ``verifier_site``, ``mettre_a_jour_site``
et ``journal``. Les autres outils gardent **les mêmes noms et les mêmes
paramètres** qu'avant : Claude ne voit aucune différence.

Principe : chaque outil est une **fine surcouche des routes /api/* du site**.
L'appel est rejoué *dans le processus* (client de test Flask, aucun aller-retour
réseau, donc sans repasser par la passerelle) au nom du compte que Claude
représente : celui qui a cliqué « Autoriser » (OAuth), ou le super-admin de
base pour une machine ou l'ancienne clé. L'appel interne porte le jeton
``auth.INTERNE``, tiré au hasard au démarrage, qui ne quitte jamais le
processus. Conséquences :

- Claude voit et fait exactement ce que fait l'interface (mêmes règles, même
  cloisonnement par compte, mêmes erreurs) → idéal pour tester le vrai site ;
- aucune logique métier dupliquée ici : une correction dans une route profite
  aussitôt au MCP.

Pour ajouter un outil : écrire une fonction ``handler(args) -> dict`` puis
l'inscrire dans ``TOOLS`` avec sa description et son schéma JSON.
"""
import json
import posixpath
import re
from urllib.parse import unquote

from flask import current_app, g, has_app_context, has_request_context
from passerelle_kit import ErreurOutil

import auth
import db


# Taille des réponses : on allège ce qui part vers Claude (moins de jetons,
# réponses plus rapides). Les détails restent accessibles via les paramètres.
LIMITE_DEFAUT = 50
CASTING_MAX = 8
CHAMPS_TITRE = ("id", "tmdb_id", "type", "titre", "annee", "statut", "favori",
                "genres", "nb_saisons", "nb_vues", "date_ajout", "rangement")

# Outil générique appel_api : la garde porte sur la route RÉELLEMENT visée
# (endpoint Flask, après décodage du chemin) et non sur le texte du chemin —
# « /api/%72eset » atteignait /api/reset sans confirmation.
# Écritures qui exigent confirm="OUI" (en plus de tout DELETE) :
_ENDPOINTS_SENSIBLES = {
    "settings.reset_data", "settings.set_settings", "settings.repair_data",
}
# comptes, « voir en tant que » ; « passerelle » : toute écriture sur une adresse
# commune du kit (import de Mes données, mise à jour, réglages, essais BotPanel).
_BLUEPRINTS_SENSIBLES = {"accounts", "passerelle"}
# Jamais depuis Claude : « Déconnecter Claude », le guichet OAuth ou /api/mcp
# lui-même couperaient ou boucleraient le connecteur.
_ENDPOINTS_INTERDITS = {"passerelle_mcp", "passerelle_mcp_deconnecter", "passerelle_mcp_autoriser",
                        "passerelle_mcp_inscription", "passerelle_mcp_jeton"}
_METHODES = ("GET", "POST", "PATCH", "DELETE")
# Réponse brute d'appel_api plafonnée (GET /api/library brut : ~1 Mo).
REPONSE_MAX = 50_000
# Chemin accepté APRÈS décodage : pas de %, ?, #, espace… (paramètres d'URL
# uniquement via « requete ») — sinon le client de test redécoupe le chemin.
_CHEMIN_OK = re.compile(r"/api/[A-Za-z0-9_\-./]*")


class OutilErreur(ErreurOutil):
    """Erreur renvoyée proprement à Claude (isError=true), sans trace Python."""


# ── Appel interne d'une route du site ────────────────────────────────────────
def _compte_mcp():
    """Compte au nom duquel agit le MCP : celui de la requête /api/mcp
    (posé par _emballer, au nom de la personne connectée à Claude), sinon le super-admin de base (Noë)."""
    cid = g.get("mcp_compte_id") if has_app_context() else None
    row = auth.get_compte(cid) if cid else None
    row = row or auth.base_admin_row()
    if not row:
        raise OutilErreur("Aucun compte super-admin : le site n'est pas initialisé.")
    return row


def api(method, path, query=None, body=None, app=None, compte_id=None):
    """Rejoue ``METHOD path`` sur l'app, au nom du compte MCP. → (statut, json).

    Un contexte d'application neuf isole ``g`` (cache du compte courant) de la
    requête /api/mcp englobante. ``app`` et ``compte_id`` : à passer depuis un
    autre thread (pas de contexte Flask).
    """
    if compte_id is None:
        compte_id = _compte_mcp()["id"]
    app = app or current_app._get_current_object()
    with app.app_context():
        client = app.test_client()
        # X-Cinetheque : l'appel vient du site lui-même (garde anti-CSRF).
        # X-Cinetheque-Interne : jeton du processus → identité du compte MCP ;
        # clé et e-mail : la garde du kit voit la même personne ; Mcp : auteur
        # « mcp » au journal.
        # Groupes de la personne de Claude (admin ou non) quand on est dans /api/mcp.
        groupes = None
        if has_request_context() and g.get("_pk_via") == "claude" and g.get("_pk_u") is not None:
            groupes = list(g._pk_u.groupes)
        entetes = auth.entetes_internes(auth.get_compte(compte_id), groupes)
        entetes[auth.ENTETE_MCP] = "1"
        resp = client.open(path, method=method, query_string=query or None, json=body,
                           headers=entetes)
        with resp:  # referme aussi les fichiers servis (app.js, style.css…)
            if 300 <= resp.status_code < 400:
                return resp.status_code, {"redirection": resp.headers.get("Location")}
            data = resp.get_json(silent=True)
            if data is None:
                brut = resp.get_data()
                try:
                    data = {"contenu": brut.decode("utf-8")[:500]}
                except UnicodeDecodeError:  # image, icône… : juste le type et la taille
                    data = {"contenu": f"{resp.mimetype or 'binaire'}, {len(brut)} octets"}
            return resp.status_code, data


def _ok(method, path, query=None, body=None):
    """Comme ``api`` mais lève OutilErreur si la route répond une erreur."""
    status, data = api(method, path, query, body)
    if status >= 400:
        msg = data.get("error") if isinstance(data, dict) else None
        raise OutilErreur(f"{method} {path} → {status} : {msg or data}")
    return data


def _confirme(args):
    return str(args.get("confirm", "")).strip().upper() == "OUI"


def _alleger(titre):
    """Fiche courte d'un titre pour Claude (note, progression, épisode suivant)."""
    out = {k: titre[k] for k in CHAMPS_TITRE if k in titre}
    if titre.get("note_tmdb") is not None:
        out["note"] = titre["note_tmdb"]
    if titre.get("total_ep"):
        out["progression"] = f"{titre.get('vus_ep') or 0}/{titre['total_ep']}"
    if titre.get("next_saison"):
        out["prochain_episode"] = f"S{titre['next_saison']:02d}E{titre['next_numero']:02d}"
    return out


def _sans_vide(d):
    """Retire les paramètres absents (None / "") avant de les passer à l'API."""
    return {k: v for k, v in d.items() if v not in (None, "")}


# ── Outils : bibliothèque ────────────────────────────────────────────────────
def _limite(args, defaut):
    return max(1, int(args.get("limite") or defaut))


def chercher(args):
    data = _ok("GET", "/api/search", {"q": args.get("q", "")})
    return {"resultats": data.get("results", [])[:_limite(args, 10)]}


def lister_bibliotheque(args):
    query = _sans_vide({"statut": args.get("statut"), "type": args.get("type"),
                        "genre": args.get("genre"), "q": args.get("recherche"),
                        "tri": args.get("tri"),
                        "favori": "1" if args.get("favori") else None})
    titres = _ok("GET", "/api/library", query).get("titres", [])
    limite, decalage = _limite(args, LIMITE_DEFAUT), max(0, int(args.get("decalage") or 0))
    page = titres[decalage:decalage + limite]
    return {"total": len(titres), "decalage": decalage, "affiches": len(page),
            "titres": [_alleger(t) for t in page]}


def voir_titre(args):
    # Sans le détail des épisodes, leurs résumés ne servent pas ; « frais » : une
    # fiche trop vieille est relue chez TMDB avant la réponse.
    data = _ok("GET", f"/api/title/{int(args['titre_id'])}",
               {"frais": "1", **({} if args.get("episodes") else {"leger": "1"})})
    data.pop("a_relire", None)
    t = data.get("titre", {})
    t["casting"] = (t.get("casting") or [])[:CASTING_MAX]
    t.pop("equipe", None)
    if not args.get("episodes"):
        # Résumé par saison (vus/total) au lieu de la liste complète des épisodes.
        data["saisons"] = [{"numero": s["numero"], "vus": s["vus"], "total": s["total"]}
                           for s in data.get("saisons", [])]
    return data


def apercu_tmdb(args):
    return _ok("GET", "/api/preview", {"tmdb_id": args["tmdb_id"], "type": args["type"]})


def ajouter_titre(args):
    if args.get("tmdb_id"):
        tmdb_id, typ = int(args["tmdb_id"]), args.get("type")
        existant = db.q1("SELECT id, statut FROM titres WHERE compte_id = ? AND tmdb_id = ? "
                         "AND type = ?", (_compte_mcp()["id"], tmdb_id, typ))
        if existant and not args.get("statut"):
            # « Ajoute Inception » alors qu'il est déjà vu : on ne touche à rien
            # (avant, il repassait « à voir »).
            return {"deja_present": True, "id": existant["id"], "statut": existant["statut"]}
        # Sans statut, la route met « à voir » à un titre nouveau seulement.
        return _ok("POST", "/api/library", body=_sans_vide({
            "tmdb_id": tmdb_id, "type": typ, "statut": args.get("statut")}))
    if not args.get("titre"):
        raise OutilErreur("Donne soit tmdb_id (+ type), soit titre pour un ajout manuel.")
    return _ok("POST", "/api/library/manual", body=_sans_vide({
        "titre": args["titre"], "type": args.get("type"), "annee": args.get("annee"),
        "statut": args.get("statut", "a_voir")}))


def modifier_titre(args):
    body = _sans_vide({"statut": args.get("statut")})
    if "favori" in args:
        body["favori"] = bool(args["favori"])
    if args.get("rangement"):
        body["rangement"] = args["rangement"]
    if not body:
        raise OutilErreur("Rien à modifier : précise statut, favori et/ou rangement.")
    return _ok("PATCH", f"/api/library/{int(args['titre_id'])}", body=body)


def supprimer_titre(args):
    titre_id = int(args["titre_id"])
    t = _ok("GET", f"/api/title/{titre_id}").get("titre", {})
    if not _confirme(args):
        return {"apercu": f"Supprimerait « {t.get('titre')} » (#{titre_id}) et tout son "
                          "historique. Relance avec confirm=\"OUI\" après accord de Noë."}
    _ok("DELETE", f"/api/library/{titre_id}")
    return {"ok": True, "supprime": t.get("titre")}


def enregistrer_visionnage(args):
    return _ok("POST", f"/api/title/{int(args['titre_id'])}/watch",
               body=_sans_vide({"date": args.get("date")}))


def marquer_episodes(args):
    titre_id, portee = int(args["titre_id"]), args.get("portee", "episode")
    body = _sans_vide({"action": args.get("action", "seen"), "date": args.get("date")})
    if portee == "suite":
        path, body["nombre"] = f"/api/title/{titre_id}/suite", args.get("nombre") or 1
    elif portee == "serie":
        path = f"/api/title/{titre_id}/mark"
    elif portee == "saison":
        if args.get("saison") is None:
            raise OutilErreur("Précise la saison à marquer.")
        path = f"/api/title/{titre_id}/season/{int(args['saison'])}/mark"
    elif portee == "episode":
        if args.get("saison") is None or args.get("numero") is None:
            raise OutilErreur("Précise la saison et le numéro de l'épisode.")
        path = (f"/api/title/{titre_id}/episode/{int(args['saison'])}/"
                f"{int(args['numero'])}/toggle")
    else:
        raise OutilErreur("portee : episode, suite, saison ou serie.")
    return _ok("POST", path, body=body)


def creer_alerte(args):
    return _ok("POST", "/api/alerts", body=_sans_vide({
        "titre_id": args.get("titre_id"), "tmdb_id": args.get("tmdb_id"),
        "type": args.get("type"), "canal": args.get("canal", "cine")}))


# ── Outils : listes ──────────────────────────────────────────────────────────
def lister_listes(_args):
    return _ok("GET", "/api/lists")


def voir_liste(args):
    data = _ok("GET", f"/api/lists/{int(args['liste_id'])}")
    if isinstance(data.get("titres"), list):
        data["titres"] = [_alleger(t) for t in data["titres"]]
    return data


def creer_liste(args):
    return _ok("POST", "/api/lists", body={"nom": args["nom"]})


def ajouter_a_liste(args):
    return _ok("POST", f"/api/lists/{int(args['liste_id'])}/items",
               body={"titre_id": int(args["titre_id"])})


def retirer_de_liste(args):
    return _ok("DELETE", f"/api/lists/{int(args['liste_id'])}/items/{int(args['titre_id'])}")


# ── Outils : découverte & statistiques ───────────────────────────────────────
def statistiques(_args):
    return _ok("GET", "/api/stats")


def suggestions(args):
    return _ok("GET", "/api/suggestions", _sans_vide({"media": args.get("media")}))


def decouvrir(args):
    return _ok("GET", "/api/discover", _sans_vide({
        "type": args.get("type"), "genre": args.get("genre"), "annee": args.get("annee"),
        "pays": args.get("pays"), "plateforme": args.get("plateforme"),
        "note": args.get("note_min"), "tri": args.get("tri"), "page": args.get("page")}))


def sorties_a_venir(args):
    # 20 sorties par page, de la plus proche à la plus lointaine.
    return _ok("GET", "/api/upcoming", {"page": args.get("page") or 1})


# ── Outils : maintenance ─────────────────────────────────────────────────────
def reparer_donnees(args):
    if not _confirme(args):
        data = _ok("POST", "/api/repair", body={"simulation": True})
        return {"apercu": "Rien n'a été modifié. Voici ce qui serait corrigé ; relance "
                          "avec confirm=\"OUI\" après accord de Noë pour appliquer.",
                "a_corriger": data.get("fixes")}
    return _ok("POST", "/api/repair")


def _endpoint(method, path):
    """Endpoint Flask que la requête exécuterait, sinon None (404/405/redirection)."""
    try:
        endpoint, _ = current_app.url_map.bind("localhost").match(path, method=method)
    except Exception:  # noqa: BLE001 - NotFound, MethodNotAllowed, RequestRedirect
        return None
    return endpoint


def appel_api(args):
    """Accès générique à n'importe quelle route /api/* (tests poussés)."""
    method = str(args.get("methode", "GET")).upper()
    if method not in _METHODES:
        raise OutilErreur(f"Méthode non prise en charge : {method}.")
    brut, _, qs = str(args.get("chemin", "")).partition("?")
    # Chemin décodé et normalisé une fois pour toutes : c'est CE chemin qui est
    # contrôlé puis exécuté (plus d'écart possible entre les deux).
    path = posixpath.normpath("/" + unquote(brut).lstrip("/"))
    if not _CHEMIN_OK.fullmatch(path):
        raise OutilErreur("Chemin invalide : seules les routes /api/... sont accessibles "
                          "(paramètres d'URL dans « requete »).")
    endpoint = _endpoint(method, path)
    if endpoint is None:  # route inconnue : on n'exécute rien (aucune garde fiable)
        raise OutilErreur(f"Route inconnue : {method} {path}.")
    if endpoint in _ENDPOINTS_INTERDITS:
        raise OutilErreur("Le connecteur Claude se gère dans Paramètres → Claude (MCP), pas depuis Claude.")
    sensible = method == "DELETE" or (method != "GET" and (
        endpoint in _ENDPOINTS_SENSIBLES or re.split(r"[._]", endpoint)[0] in _BLUEPRINTS_SENSIBLES))
    if sensible and not _confirme(args):
        return {"apercu": f"{method} {path} est une action sensible. Relance avec "
                          "confirm=\"OUI\" après accord de Noë."}
    status, data = api(method, path, args.get("requete") or qs or None, args.get("corps"))
    texte = json.dumps(data, ensure_ascii=False, default=str)
    if len(texte) > REPONSE_MAX:
        return {"statut": status, "tronque": True, "taille": len(texte),
                "reponse_debut": texte[:REPONSE_MAX],
                "conseil": "Réponse trop longue : filtre avec « requete » ou utilise "
                           "un outil dédié (lister_bibliotheque…)."}
    return {"statut": status, "reponse": data}


# ── Catalogue (nom → description, schéma, fonction) ──────────────────────────
def _schema(props=None, required=()):
    return {"type": "object", "properties": props or {}, "required": list(required)}


_INT = {"type": "integer"}
_LIMITE = {"type": "integer", "minimum": 1}
_STATUT = {"type": "string", "enum": ["a_voir", "en_cours", "vu"],
           "description": "a_voir = à voir, en_cours, vu."}
_TYPE = {"type": "string", "enum": ["film", "serie"]}
_CONFIRM = {"type": "string", "description": "Mettre \"OUI\" pour appliquer. "
            "Sinon, simple aperçu. Toujours demander l'accord de Noë avant."}

TOOLS = {
    "chercher": (
        "Recherche un film ou une série sur TMDB (indique s'il est déjà dans la "
        "bibliothèque). Donne le tmdb_id nécessaire pour ajouter_titre.",
        _schema({"q": {"type": "string"}, "limite": _LIMITE}, ["q"]), chercher),
    "lister_bibliotheque": (
        "Liste la bibliothèque avec filtres. Renvoie l'id local de chaque titre "
        "(titre_id), utilisé par les autres outils. Page suivante : decalage.",
        _schema({"statut": _STATUT, "type": _TYPE, "genre": {"type": "string"},
                 "favori": {"type": "boolean"}, "recherche": {"type": "string",
                 "description": "Filtre sur le titre."},
                 "tri": {"type": "string", "enum": ["ajout", "titre", "annee", "note"]},
                 "limite": {**_LIMITE, "description": f"Défaut {LIMITE_DEFAUT}."},
                 "decalage": {"type": "integer", "minimum": 0,
                              "description": "Titres à sauter (pagination)."}}),
        lister_bibliotheque),
    "voir_titre": (
        "Fiche complète d'un titre de la bibliothèque : infos, visionnages, "
        "progression par saison, prochain épisode, alerte.",
        _schema({"titre_id": _INT, "episodes": {"type": "boolean",
                 "description": "true = liste détaillée de chaque épisode."}},
                ["titre_id"]), voir_titre),
    "apercu_tmdb": (
        "Fiche TMDB d'un titre SANS l'ajouter (résumé, plateformes, casting).",
        _schema({"tmdb_id": _INT, "type": _TYPE}, ["tmdb_id", "type"]), apercu_tmdb),
    "ajouter_titre": (
        "Ajoute un titre à la bibliothèque : depuis TMDB (tmdb_id + type) ou "
        "manuellement (titre + type [+ annee]) s'il est absent de TMDB. Un titre "
        "déjà présent n'est pas modifié, sauf si un statut est donné.",
        _schema({"tmdb_id": _INT, "type": _TYPE, "statut": _STATUT,
                 "titre": {"type": "string"}, "annee": _INT}, ["type"]), ajouter_titre),
    "modifier_titre": (
        "Change le statut (à voir / en cours / vu), le favori et/ou le rangement d'un titre.",
        _schema({"titre_id": _INT, "statut": _STATUT, "favori": {"type": "boolean"},
                 "rangement": {"type": "string", "enum": ["cote", "abandon", "actif"],
                               "description": "Série en cours : cote = à reprendre un jour, abandon = "
                                              "abandonnée, actif = de retour dans « Reprendre »."}},
                ["titre_id"]), modifier_titre),
    "supprimer_titre": (
        "Supprime un titre et son historique. SÉCURITÉ : n'agit QUE si confirm "
        "vaut \"OUI\" ; sinon aperçu.",
        _schema({"titre_id": _INT, "confirm": _CONFIRM}, ["titre_id"]), supprimer_titre),
    "enregistrer_visionnage": (
        "Enregistre un visionnage d'un film (vu / revu), à la date du jour par défaut.",
        _schema({"titre_id": _INT, "date": {"type": "string",
                 "description": "AAAA-MM-JJ (optionnel)."}}, ["titre_id"]),
        enregistrer_visionnage),
    "marquer_episodes": (
        "Marque des épisodes d'une série : un épisode (saison + numero), les "
        "prochains (suite + nombre, « j'en ai vu 5 hier soir »), une saison "
        "entière, ou la série entière.",
        _schema({"titre_id": _INT,
                 "portee": {"type": "string", "enum": ["episode", "suite", "saison", "serie"]},
                 "nombre": {"type": "integer", "minimum": 1,
                            "description": "Avec portee = suite : combien d'épisodes."},
                 "date": {"type": "string", "description": "Quand ils ont été vus, AAAA-MM-JJ "
                                                           "(aujourd'hui par défaut)."},
                 "saison": _INT, "numero": _INT,
                 "action": {"type": "string", "enum": ["seen", "revu", "remove", "unmark"],
                            "description": "seen = vu (×1), revu = +1 visionnage, "
                                           "remove = −1, unmark = tout décocher. "
                                           "Saison/série : seuls les épisodes déjà "
                                           "diffusés sont cochés."}},
                ["titre_id", "portee"]), marquer_episodes),
    "creer_alerte": (
        "Crée une alerte de sortie (ciné ou streaming) pour un titre "
        "(titre_id local, ou tmdb_id + type s'il n'est pas encore ajouté).",
        _schema({"titre_id": _INT, "tmdb_id": _INT, "type": _TYPE,
                 "canal": {"type": "string", "enum": ["cine", "streaming"]}}),
        creer_alerte),
    "lister_listes": ("Liste les listes (système et perso) avec leur nombre de titres.",
                      _schema(), lister_listes),
    "voir_liste": ("Contenu d'une liste.", _schema({"liste_id": _INT}, ["liste_id"]),
                   voir_liste),
    "creer_liste": ("Crée une liste perso.", _schema({"nom": {"type": "string"}}, ["nom"]),
                    creer_liste),
    "ajouter_a_liste": ("Ajoute un titre de la bibliothèque à une liste.",
                        _schema({"liste_id": _INT, "titre_id": _INT},
                                ["liste_id", "titre_id"]), ajouter_a_liste),
    "retirer_de_liste": ("Retire un titre d'une liste (le titre reste en bibliothèque).",
                         _schema({"liste_id": _INT, "titre_id": _INT},
                                 ["liste_id", "titre_id"]), retirer_de_liste),
    "statistiques": ("Statistiques de visionnage (temps, genres, compteurs…).",
                     _schema(), statistiques),
    "suggestions": ("Suggestions personnalisées à partir des goûts de la bibliothèque.",
                    _schema({"media": {"type": "string", "enum": ["all", "movie", "tv"]}}),
                    suggestions),
    "decouvrir": (
        "Explore TMDB avec filtres (genre id, année, pays, plateforme id, note min).",
        _schema({"type": _TYPE, "genre": {"type": "string"}, "annee": _INT,
                 "pays": {"type": "string"}, "plateforme": {"type": "string"},
                 "note_min": {"type": "number"}, "page": _INT,
                 "tri": {"type": "string", "enum": ["populaire", "note", "recent"]}}),
        decouvrir),
    "sorties_a_venir": ("Prochaines sorties de films au cinéma, de la plus proche à la "
                        "plus lointaine (20 par page).", _schema({"page": _INT}),
                        sorties_a_venir),
    "reparer_donnees": (
        "Vérifie les incohérences de la base (films « vu » sans visionnage, "
        "compteurs d'épisodes). Sans confirm : simple rapport, rien n'est modifié. "
        "Avec confirm=\"OUI\" : corrige, sans rien supprimer.",
        _schema({"confirm": _CONFIRM}), reparer_donnees),
    "appel_api": (
        "Accès avancé à n'importe quelle route /api/* du site, pour tester une "
        "fonction précise. DELETE et écritures sensibles (reset, import, mise à "
        "jour, réglages, réparation, comptes) exigent "
        "confirm=\"OUI\". Réponse tronquée au-delà de 50 000 caractères.",
        _schema({"methode": {"type": "string",
                             "enum": ["GET", "POST", "PATCH", "DELETE"]},
                 "chemin": {"type": "string", "description": "Ex. /api/library"},
                 "requete": {"type": "object", "description": "Paramètres d'URL."},
                 "corps": {"type": "object", "description": "Corps JSON."},
                 "confirm": _CONFIRM}, ["chemin"]), appel_api),
}


# Ce que fait chaque outil, pour Paramètres → Claude (MCP) : lire, modifier ou
# supprimer (appel_api peut tout faire : « supprimer », et il refuse un DELETE
# sans confirm="OUI"). Le titre est ce que Noë lit dans cette liste.
GENRES = {
    "chercher": ("lire", "Chercher un film ou une série sur TMDB"),
    "lister_bibliotheque": ("lire", "Lire la bibliothèque"),
    "voir_titre": ("lire", "Voir la fiche d'un titre"),
    "apercu_tmdb": ("lire", "Voir une fiche TMDB sans l'ajouter"),
    "lister_listes": ("lire", "Lire les listes"),
    "voir_liste": ("lire", "Voir le contenu d'une liste"),
    "statistiques": ("lire", "Lire les statistiques"),
    "suggestions": ("lire", "Proposer des suggestions"),
    "decouvrir": ("lire", "Explorer TMDB"),
    "sorties_a_venir": ("lire", "Voir les sorties à venir"),
    "ajouter_titre": ("modifier", "Ajouter un titre"),
    "modifier_titre": ("modifier", "Changer le statut ou le favori d'un titre"),
    "enregistrer_visionnage": ("modifier", "Enregistrer un visionnage"),
    "marquer_episodes": ("modifier", "Marquer des épisodes vus"),
    "creer_alerte": ("modifier", "Créer une alerte de sortie"),
    "creer_liste": ("modifier", "Créer une liste"),
    "ajouter_a_liste": ("modifier", "Ajouter un titre à une liste"),
    "retirer_de_liste": ("modifier", "Retirer un titre d'une liste"),
    "reparer_donnees": ("modifier", "Réparer les données, après ton accord"),
    "supprimer_titre": ("supprimer", "Supprimer un titre, après ton accord"),
    "appel_api": ("supprimer", "Appeler n'importe quelle adresse du site (suppression après ton accord)"),
}
LECTURE_SEULE = {nom for nom, (genre, _t) in GENRES.items() if genre == "lire"}


def _abrege(nom, args):
    """Arguments d'un outil pour le journal d'audit (jamais un corps d'appel_api :
    il peut contenir un mot de passe ou une clé)."""
    if nom == "appel_api":
        return f"{args.get('methode', 'GET')} {args.get('chemin', '')}"
    return json.dumps({k: v for k, v in args.items() if k != "confirm"},
                      ensure_ascii=False, default=str)[:200]


def _tracer(nom, args, erreur=False):
    """Trace de ce que Claude a fait (réussi ou non), au nom « mcp »."""
    if nom not in LECTURE_SEULE:
        db.rollback_open()
        db.audit("mcp_outil", acteur="mcp", cible=nom,
                 detail=_abrege(nom, args) + (" → erreur" if erreur else ""))


def _emballer(nom, fonction):
    """L'outil tel que le kit l'appelle (f(**arguments)) : au nom de la personne
    connectée à Claude, sur SA bibliothèque, avec le journal d'audit d'avant."""
    def outil(**args):
        u = g.get("_pk_u") if has_request_context() else None
        if u is not None:
            compte = auth.compte_par_email(u.email)
            if compte is None:
                raise OutilErreur("Ce compte n'a pas accès à Ciné.")
            g.mcp_compte_id = compte["id"]
        try:
            resultat = fonction(args)
        except OutilErreur:
            _tracer(nom, args, erreur=True)
            raise
        except (KeyError, ValueError, TypeError) as exc:
            _tracer(nom, args, erreur=True)
            raise OutilErreur(f"Paramètre manquant ou invalide : {exc}") from None
        except Exception:
            db.rollback_open()
            _tracer(nom, args, erreur=True)
            raise
        if not (isinstance(resultat, dict) and "apercu" in resultat):   # un aperçu n'a rien écrit
            _tracer(nom, args)
        return resultat
    outil.__name__ = nom
    return outil


def declarer(kit):
    """Déclare chaque outil au kit, avec le même nom, la même description et les
    mêmes paramètres qu'avant."""
    for nom, (description, schema, fonction) in TOOLS.items():
        genre, titre = GENRES[nom]
        kit.outil(nom, description, schema.get("properties") or {}, schema.get("required") or [],
                  genre=genre, titre=titre)(_emballer(nom, fonction))
