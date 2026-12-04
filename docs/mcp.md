# Connecteur Claude (serveur MCP « Cin »)

Le serveur MCP permet à Claude de **tester et piloter cinéthèque en direct** :
vérifier que chaque écran répond, consulter la bibliothèque, ajouter un film,
marquer des épisodes, lancer une mise à jour… Il est intégré au site.

Depuis la v30, la connexion se fait **par OAuth** (guichet du kit de la
passerelle) à l'adresse :

**`https://cine.super-nono.cc/api/mcp`**

---

## Brancher Claude

1. claude.ai → **Paramètres → Connecteurs → Ajouter un connecteur personnalisé**.
2. Nom : `Cin` (ou `cinéthèque`). URL : `https://cine.super-nono.cc/api/mcp`.
   Laisse **Client ID** et **secret** vides.
3. « Se connecter » : Authentik te connecte si besoin, puis cinéthèque demande
   « Autoriser Claude ? » → **Autoriser**.

Qui peut le faire : `PASSERELLE_MCP_POUR` (`admins` par défaut, c'est-à-dire le
groupe « authentik Admins » ; ou `tous`, ou le nom d'un groupe).

Claude agit **avec ton compte** : il voit ta bibliothèque, pas celle des autres
membres. Une machine qui appelle `/api/mcp` avec un jeton `SERVICE_JETONS` agit
au nom du super-admin de base.

**Déconnecter Claude** : Paramètres → Connecteur Claude → « Déconnecter Claude »
(admins). Tous les connecteurs déjà autorisés cessent aussitôt de marcher.

## Retirer l'ancienne adresse `/mcp`

L'ancienne adresse `https://…/mcp` avec sa clé `cine_…` marche encore, pour ne
rien casser pendant la bascule. Une fois Claude reconnecté sur `/api/mcp` :

1. Dans Claude, supprime l'ancien connecteur (celui avec l'en-tête `Authorization`).
2. Paramètres → Connecteur Claude → « Ancienne adresse » → **Révoquer** :
   `/mcp` répond alors 401 à tout le monde.
3. Dans le hub, retire `/mcp` des chemins ouverts sans connexion.
4. (Plus tard, dans le code) supprimer les routes `/mcp` et `/mcp/<cle>` de
   `panel/routes/mcp.py` et l'API `/api/mcp-cle`.

---

## Sécurité

- **Guichet OAuth du kit** (`brancher_mcp` + `@mcp_requis`) : jetons courts
  (1 h) renouvelables, PKCE, codes à usage unique. Rien à créer dans Authentik.
- `/api/mcp/oauth/autoriser` reste derrière la passerelle : seule une personne
  connectée par Authentik peut autoriser Claude.
- **Garde-fous** : suppression d'un titre, mise à jour du site et actions
  sensibles de `appel_api` (reset, import, comptes, tout `DELETE`) ne
  s'appliquent **que** si Claude passe `confirm="OUI"` ; sinon il reçoit un
  simple aperçu. `appel_api` ne peut pas « Déconnecter Claude ».
- Chaque outil qui écrit est inscrit au journal d'audit avec l'auteur « mcp ».
- Ancienne clé `/mcp` : seule son empreinte SHA-256 est en base.

---

## Les outils

| Outil | Rôle |
|---|---|
| `etat_du_site` | Version, dernier changement, heure de démarrage, TMDB configurée, taille de la bibliothèque. |
| `verifier_site` | Test en direct de ~25 écrans/API, en parallèle (statut + temps de réponse, 20 s au plus). Teste TMDB d'abord : s'il est en panne, ses routes sont « non testées ». Lecture seule. |
| `chercher` | Recherche TMDB (donne le `tmdb_id`). |
| `apercu_tmdb` | Fiche TMDB sans ajouter. |
| `lister_bibliotheque` | Bibliothèque filtrée (statut, type, genre, favori, titre, tri), paginée (`limite`, `decalage`). |
| `voir_titre` | Fiche d'un titre (progression par saison ; `episodes=true` pour le détail). |
| `ajouter_titre` | Ajout depuis TMDB, ou manuel. Un titre déjà présent n'est pas modifié (sauf statut donné). |
| `modifier_titre` | Statut et/ou favori. |
| `supprimer_titre` | Suppression (**confirm="OUI"**). |
| `enregistrer_visionnage` | Vu / revu d'un film, à une date. |
| `marquer_episodes` | Un épisode, une saison ou toute la série (saison/série : seuls les épisodes déjà diffusés). |
| `creer_alerte` | Alerte de sortie ciné / streaming. |
| `lister_listes`, `voir_liste`, `creer_liste`, `ajouter_a_liste`, `retirer_de_liste` | Listes. |
| `statistiques`, `journal` | Stats et historique de visionnage. |
| `suggestions`, `decouvrir`, `sorties_a_venir` | Découverte. |
| `reparer_donnees` | Réparation des incohérences (sans rien supprimer). |
| `appel_api` | Accès avancé à n'importe quelle route `/api/*` pour tester une fonction précise (réponse tronquée au-delà de 50 000 caractères). |
| `mettre_a_jour_site` | Mise à jour GitHub + redémarrage (**confirm="OUI"**). |

---

## Fonctionnement (pour développer)

- `panel/routes/mcp.py` — `/api/mcp` (OAuth, `@pa.mcp_requis`) et l'ancienne
  adresse `/mcp` (clé dédiée) : protocole MCP « Streamable HTTP » **sans état**
  (une requête JSON-RPC → une réponse JSON). `/api/mcp-cle` gère l'ancienne clé.
- `panel/services/mcp_tools.py` — catalogue des outils. Chaque outil **rejoue
  une route `/api/*` du site dans le processus** (client de test Flask, aucun
  appel réseau), avec un jeton interne du processus qui désigne le compte de
  Claude. Mêmes règles, même cloisonnement, mêmes erreurs que l'interface.

**Ajouter un outil** : écrire `def mon_outil(args): return _ok("GET", "/api/…")`
dans `mcp_tools.py`, puis l'inscrire dans `TOOLS` avec une description et son
schéma (`_schema({...}, [obligatoires])`).

## Dépannage

| Symptôme | Cause / solution |
|---|---|
| « Se connecter » tourne en rond | `PASSERELLE_URL_SITE` absent ou faux dans `/etc/cinetheque/.env`, ou chemins publics MCP manquants dans le hub. |
| `403` sur « Autoriser » | Tu n'es pas dans le groupe prévu par `PASSERELLE_MCP_POUR`. |
| `401` après « Déconnecter Claude » | Normal : refais « Se connecter » dans Claude. |
| `verifier_site` signale des erreurs TMDB | Clé TMDB absente ou invalide (Paramètres → TMDB, langue et pays). |
