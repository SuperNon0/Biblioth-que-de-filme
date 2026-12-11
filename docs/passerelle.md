# Ciné dans la Passerelle (v31)

Ciné est publié derrière la passerelle de super-nono.cc (Authentik) à
l'adresse **https://cine.super-nono.cc**, et fait partie du **panel** de la
Passerelle depuis la v31 : il utilise le **kit** (`panel/passerelle_kit/`,
copié tel quel, à ne pas modifier) et l'**interface commune** (Paramètres
communs, charte Encre) servie par le hub.

## Qui est connecté ?

- Pas de page de connexion, pas de mot de passe : c'est Authentik.
- L'identité se lit **uniquement** par le kit (`passerelle_auth`). Un en-tête
  `X-Authentik-*` n'est cru que si `X-Passerelle-Cle` est une clé acceptée :
  celle de `site.json` (donnée par l'agent de la Passerelle), sinon
  `PASSERELLE_CLE` du `.env`. Sinon : `401`. Ce contrôle ne doit jamais être
  affaibli.
- Une personne = son **e-mail**, en minuscules.

## Les comptes

- `Kit(..., identite="plusieurs")` : chaque personne qui entre a **sa**
  bibliothèque. Le compte du site est retrouvé par e-mail
  (`auth.compte_par_email`) et créé à la première visite.
- Rôles du site gardés (`super_admin`, `membre`) ; le dernier super-admin reste
  indestructible. **Qui peut entrer** se règle dans le hub.
- La section **Personnes** des Paramètres (super-admins) liste les comptes et
  garde « Voir en tant que ».
- Aucune donnée n'est supprimée : les colonnes et tables qui ne servent plus
  (`mdp_hash`, anciennes clés MCP…) restent là.

## Ce que fait le kit (et que Ciné ne fait plus)

| Avant (v30) | Depuis la v31 |
|---|---|
| Bouton « Mettre à jour le site », scripts `update-panel.sh`, `restart-check.sh` | Mise à jour par l'agent de la Passerelle (`passerelle.json`) |
| Sauvegarde / restauration dans Paramètres | Sauvegarde du panel (`passerelle.json` → `sauvegarde`), export / import communs |
| Comptes et accès (`cap_*`) | Hub (qui entre) + section Personnes |
| Apparence (accent, thème, icône) | Paramètres communs → Apparence |
| Service worker, manifeste, icônes | Kit (`/sw.js`, `/manifest.webmanifest`, `/icone-*.png`) |
| Notifications envoyées à BotPanel | `kit.notifier` → hub → BotPanel (voir `notifications.md`) |
| MCP `/mcp` à clé + `/api/mcp` | `/api/mcp` du kit, OAuth seulement (voir `mcp.md`) |

Les sections propres à Ciné dans les Paramètres : **TMDB**, **Plateformes**,
**Page d'accueil**, **Affichage**, **Entretien**, **Personnes** (déclarées dans
`panel/passerelle.py`, dessinées par `static/js/parametres.js`).

## Sauvegarde automatique

À chaque changement de version, avant toute migration, Ciné copie la base dans
`data/sauvegardes/library-AAAAMMJJ-HHMMSS-avant-v<version>.db` (10 gardées).

## Chemins sans connexion

Le kit les déclare au hub ; chacun est protégé autrement ou ne montre rien de
privé : `/sante`, `/statut`, `/manifest.webmanifest`, `/sw.js`, `/commun/*`,
`/icone-*.png`, `/apple-touch-icon.png`, et les chemins MCP (`/api/mcp`,
`/api/mcp/oauth/inscription`, `/api/mcp/oauth/jeton`,
`/.well-known/oauth-*`). `/api/mcp/oauth/autoriser` reste derrière Authentik.

## Installation et passage au panel

- Nouvelle installation : `install.sh` (ou `proxmox/cinetheque-lxc.sh`) clone
  le dépôt dans `/opt/cinetheque`, qui tourne directement depuis son dépôt
  (code au compte `cinetheque`, plus de sudoers).
- Installation v30 existante : `scripts/passer-au-panel.sh` (une fois, en
  root). Il garde `data/` et `/etc/cinetheque/.env` tels quels, et remet
  l'ancienne version tout seul si quelque chose rate.

## Fichier `.env`

Voir `.env.example` : `PASSERELLE_CLE`, `PASSERELLE_URL_SITE`,
`PASSERELLE_MCP_*`, éventuellement `PASSERELLE_HUB_URL`. Le reste se règle dans
les Paramètres. Le jour où `PASSERELLE_CLE` quitte le `.env` (clé donnée par
`site.json`), recopier sa valeur dans `PASSERELLE_MCP_SECRET`, sinon les
connexions de Claude sont à refaire.

## Développement local

Laisse `PASSERELLE_CLE` vide et mets `PASSERELLE_DEV_EMAIL=toi@exemple.fr`
(et `PASSERELLE_DEV_ADMIN=1`) dans un `.env` à la racine du dépôt. Sans hub,
l'interface commune (`/commun/v1/…`) répond 503 : il faut l'agent, ou une copie
locale dans le dossier de l'agent.

## Vérifier le branchement

Depuis le LXC de la passerelle :

```bash
./verifier-site.sh cine <ip-du-site>:8080 --page-privee /api/moi
```
