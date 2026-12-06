# Connexion par la passerelle Authentik (v30)

Depuis la v30, cinéthèque n'a **plus de connexion à lui** : pas de page de
connexion, pas de mot de passe. Le site est publié derrière la passerelle de
super-nono.cc (Authentik) à l'adresse **https://cine.super-nono.cc**.
Authentik connecte la personne, puis la passerelle transmet la demande au site
avec son identité.

## Qui est connecté ?

- L'identité se lit **uniquement** avec `panel/passerelle_auth.py` (kit de la
  passerelle, copié tel quel, à ne pas réécrire) : `utilisateur()`.
- Les en-têtes `X-Authentik-*` ne valent **que** si `X-Passerelle-Cle` est égal
  à `PASSERELLE_CLE` (fichier `/etc/cinetheque/.env`). Sinon la personne est
  inconnue : `401 Connexion requise`. Ce contrôle ne doit jamais être affaibli.
- Une personne = son **e-mail** (`X-Authentik-Email`), en minuscules.

## Les comptes

- Le site garde **sa** table `comptes` (rôles, état, bibliothèque cloisonnée par
  `compte_id`). À chaque visite, le compte est retrouvé par e-mail
  (`auth.compte_par_email`) ; s'il n'existe pas, il est créé.
- Site « perso » (`cap_account_management=off`, par défaut) : le nouveau compte
  est créé **actif**, en `membre`, avec une bibliothèque vide. Sinon il passe
  par l'écran « Demander l'accès » et attend la validation d'un super-admin.
- **Rôles** : ceux du site, `super_admin` et `membre` (pas tirés des groupes
  Authentik). Le dernier super-admin reste indestructible. Seule exception : si
  aucun super-admin n'existe, le premier admin de la passerelle (groupe
  « authentik Admins ») ou l'e-mail `superadmin_email` du `config.json` le devient.
- **Qui peut entrer** se règle dans le hub (« Réservé à certains groupes »),
  pas dans le site.
- « Voir en tant que » (impersonation) est gardé : il n'est suivi que si la
  personne réellement connectée par la passerelle est le super-admin qui l'a lancé.
- Aucun compte ni aucune donnée n'est supprimé par la migration. La colonne
  `mdp_hash` n'est plus lue mais reste telle quelle.

## Sauvegarde automatique

À chaque changement de version, avant toute migration, le site copie la base
dans `data/sauvegardes/library-AAAAMMJJ-HHMMSS-avant-v<version>.db`
(en production : `/opt/cinetheque/data/sauvegardes/`). Les 10 dernières sont
gardées.

## Chemins sans connexion

Ces chemins arrivent sans Authentik. Chacun est protégé autrement ou ne montre
rien de privé :

| Chemin | Protection |
|---|---|
| `/sante` | rien (répond « ok », aucune donnée) |
| `/manifest.webmanifest`, `/icones/*.png`, `/apple-touch-icon*.png`, `/favicon*` | rien (icônes de l'appli, ouvertes par le hub d'office) |
| `/api/mcp` | jeton OAuth du kit, ou jeton de machine `SERVICE_JETONS` |
| `/api/mcp/oauth/inscription`, `/api/mcp/oauth/jeton`, `/.well-known/oauth-*` | guichet OAuth du kit (PKCE, codes à usage unique) |
| `/mcp`, `/mcp/<clé>` (ancienne adresse) | clé API dédiée, hachée en base ; à retirer une fois Claude reconnecté |

`/api/mcp/oauth/autoriser` et `/api/mcp/oauth/deconnecter` restent derrière
Authentik.

## Appli de l'écran d'accueil et connexion expirée (v30.1)

Connexion expirée = toute requête reçoit une redirection vers
`auth.super-nono.cc`, puis le retour passe par `/outpost.goauthentik.io/callback`.

- `sw.js` ne répond **jamais** lui-même aux navigations quand le téléphone est
  en ligne : le navigateur suit les redirections de la passerelle sans lui.
  Hors ligne seulement, il sert la dernière page gardée. La page est gardée à
  part (message `garder-page` envoyé par `demarrage.js` une fois la connexion
  confirmée par `/api/moi`), jamais une redirection, une réponse opaque, la
  page de connexion ou une réponse vide.
- `api()` (`js/commun.js`) appelle avec `redirect: "manual"` : réponse
  redirigée ou opaque, 401, 403 en HTML ou HTML au lieu de JSON = connexion
  expirée → rechargement de la page (une fois par minute au plus, garde-fou
  `ct-reload` dans `sessionStorage`), sinon bandeau « Connexion à rafraîchir ».
- Retour dans l'appli (`pageshow` reprise en mémoire, `visibilitychange`) :
  page vide ou `/api/moi` refusé → rechargement.

## Fichier `.env`

Voir `.env.example`. Seuls `PASSERELLE_CLE`, `PASSERELLE_URL_SITE`,
`SERVICE_JETONS` et `PASSERELLE_MCP_*` y vivent. Le reste se règle dans
**Paramètres** : un réglage enregistré là passe avant le `.env`.

## Développement local

Sans passerelle : laisse `PASSERELLE_CLE` vide et mets
`PASSERELLE_DEV_EMAIL=toi@exemple.fr` (et `PASSERELLE_DEV_ADMIN=1`) dans un
`.env` à la racine du dépôt.

## Vérifier le branchement

Depuis le LXC de la passerelle :

```bash
./verifier-site.sh cine <ip-du-site>:8080 --page-privee /api/moi
```
