# Connecteur Claude (MCP) de Ciné

Depuis la v31, le serveur MCP de Ciné est celui du **kit de la Passerelle**
(`panel/passerelle_kit/`). Ciné ne fait que lui déclarer ses outils
(`services/mcp_tools.declarer(kit)`), avec les **mêmes noms, les mêmes
descriptions et les mêmes paramètres** qu'en v30 : les conversations et les
habitudes de Claude restent valables.

## Brancher Claude

Dans Claude → Paramètres → Connecteurs → Ajouter un connecteur personnalisé :

- Adresse : `https://cine.super-nono.cc/api/mcp`
- Client ID et secret : **vides**.

Claude ouvre alors la page d'autorisation (derrière Authentik) : on accepte, et
c'est fini. Rien à créer dans Authentik. Le bouton « Déconnecter Claude » est
dans les Paramètres communs.

Ce qui a changé par rapport à la v30 :

- **OAuth seulement.** L'ancienne adresse `/mcp` à clé API n'existe plus, ni la
  clé dans Paramètres → Connecteur Claude. Les jetons de machine
  (`SERVICE_JETONS`) ne servent plus sur `/api/mcp`.
- Qui peut brancher Claude : `PASSERELLE_MCP_POUR` dans le `.env`
  (`admins` par défaut, `tous` ou un groupe).
- Les outils d'entretien du site (`etat_du_site`, `verifier_site`, `journal`,
  `mettre_a_jour_site`) sont remplacés par l'**outil commun `site`** du kit,
  le même sur tous les sites de la Passerelle.

## Les outils

Chaque outil agit **au nom de la personne connectée à Claude, sur SA
bibliothèque** (compte retrouvé par e-mail). Toute écriture est notée dans le
journal d'audit (acteur « mcp »).

| Outil | Genre | Ce qu'il fait |
|---|---|---|
| `chercher` | lire | Chercher un film ou une série sur TMDB (donne le `tmdb_id`) |
| `lister_bibliotheque` | lire | Lire la bibliothèque (donne le `titre_id` local) |
| `voir_titre` | lire | Voir la fiche d'un titre |
| `apercu_tmdb` | lire | Voir une fiche TMDB sans l'ajouter |
| `lister_listes` | lire | Lire les listes |
| `voir_liste` | lire | Voir le contenu d'une liste |
| `statistiques` | lire | Lire les statistiques |
| `suggestions` | lire | Proposer des suggestions |
| `decouvrir` | lire | Explorer TMDB |
| `sorties_a_venir` | lire | Voir les sorties à venir |
| `ajouter_titre` | modifier | Ajouter un titre |
| `modifier_titre` | modifier | Changer le statut, le favori ou le rangement d'un titre (série de côté, abandonnée) |
| `enregistrer_visionnage` | modifier | Enregistrer un visionnage |
| `marquer_episodes` | modifier | Marquer des épisodes vus : un, les prochains (`suite` + `nombre`), une saison, la série ; `date` facultative |
| `creer_alerte` | modifier | Créer une alerte de sortie |
| `creer_liste` | modifier | Créer une liste |
| `ajouter_a_liste` | modifier | Ajouter un titre à une liste |
| `retirer_de_liste` | modifier | Retirer un titre d'une liste |
| `reparer_donnees` | modifier | Réparer les données, après accord |
| `supprimer_titre` | supprimer | Supprimer un titre, après accord (`confirm="OUI"`) |
| `appel_api` | supprimer | Appeler n'importe quelle adresse `/api/*` du site |
| `site` (commun) | — | `etat`, `journal`, `verifier`, `comptes`, `mettre_a_jour`, `revenir` |

Le genre sert au kit à ranger les outils et à demander l'accord de la personne
dans Claude.

### `appel_api`

Rejoue une route `/api/*` en interne, comme le navigateur. Une écriture
destructrice (`DELETE`, remise à zéro…) sans `confirm="OUI"` ne fait rien et
renvoie un **aperçu** de ce qui serait fait. La réponse est plafonnée à
50 000 caractères. Le journal de Ciné reste lisible par
`appel_api GET /api/journal?limite=…`.

## Où est le code

- `panel/services/mcp_tools.py` : les outils (`TOOLS`), leur genre et leur
  titre (`GENRES`), `declarer(kit)` qui les donne au kit, `api()` qui rejoue
  une route en interne au nom d'un compte.
- `panel/passerelle.py` : création du `Kit` et appel de `declarer`.
- L'OAuth, `/api/mcp` et l'outil `site` sont dans le kit (à ne pas modifier).
