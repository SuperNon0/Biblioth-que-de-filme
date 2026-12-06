# cinéthèque — mémoire projet

Bibliothèque personnelle de films et séries, auto-hébergée. **v2 : multi-comptes
à données cloisonnées** (chaque compte a SA bibliothèque) derrière la
passerelle Authentik de super-nono.cc (https://cine.super-nono.cc). Flask, thème « encre » (accent au choix, lavande par défaut), déploiement
Proxmox, mise à jour auto-remplaçante.

## Stack

- **Backend** : Python 3 + Flask (installable via `apt`).
- **Base** : SQLite (`panel/db.py`), fichier unique, exportable.
- **Front** : HTML + CSS + JS vanilla (aucun build, aucun framework front).
- **Données** : API TMDB (`panel/tmdb.py`, urllib, sans dépendance).
- **Auth** : passerelle Authentik, kit `panel/passerelle_auth.py` (copié tel
  quel, sans dépendance).

## Style : NE PAS CHANGER

Le style actuel (refonte v29, thème « encre », accents `data-accent`, clair/sombre)
**ne doit pas changer**. Ne pas utiliser le kit « Encre » ni copier
`design-encre/`. Toute nouvelle section réutilise les classes et composants
existants de `style.css`, sans retoucher les feuilles de style existantes.

## Comptes (v30, derrière la passerelle)

- Identité : uniquement `passerelle_auth.utilisateur()` (voir la section
  passerelle en bas) ; le compte du site est retrouvé **par e-mail en
  minuscules** (`auth.compte_par_email`), créé à la première visite. Voir
  `docs/passerelle.md`.
- Rôles du site : `super_admin` et `membre` (pas tirés des groupes). Le
  **dernier super-admin est indestructible**.
- Site **« perso »** (`cap_account_management=off`) : compte inconnu créé **actif**.
- **Cloisonnement** : `titres` et `listes` portent `compte_id` ; tout le reste
  hérite via `titre_id`. Chaque requête métier filtre par `auth.compte_courant_id()`
  (impersonation-aware). Écritures gardées par `_owns()`.
- **Impersonation** (« voir en tant que ») : `cap_profiles=super_admin`, suivie
  seulement si la personne réellement connectée est le super-admin qui l'a lancée.
- Permissions `cap_*` : Paramètres → Accès (base), sinon `config.json`.
- Sauvegarde datée de la base avant chaque migration de version :
  `data/sauvegardes/`. Aucune migration qui supprime ou réécrit des données
  sans l'accord de Noë.

## Architecture (`panel/`)

- `app.py` — création de l'app Flask + enregistrement des blueprints.
- `config.py` — config (`PANEL_CONFIG`, défauts, surcharge env, clés `cap_*`) + lecture du `.env` (`/etc/cinetheque/.env`).
- `settings_store.py` — réglages de Paramètres, en base (`app_settings`, `reglage.<nom>`) : base > ancien settings.json > `.env` > config.json > défaut.
- `passerelle_auth.py` — kit de la passerelle, copié tel quel (ne pas le réécrire).
- `context.py` — accès partagé (config, client TMDB).
- `auth.py` — compte par e-mail de la passerelle, appels internes du MCP
  (jeton du processus), impersonation, `compte_courant_id()`, décorateurs.
- `permissions.py` — capabilities par site (`off`/`membre`/`super_admin`).
- `db.py` — SQLite par thread ; schéma `comptes`/`audit`/`app_settings` +
  `compte_id` ; `bootstrap_accounts()` (amorce super-admin + migration) ; `audit()`.
- `tmdb.py` — client de l'API TMDB.
- `routes/` — `pages`, `auth_routes` (gateway), `accounts_routes` (comptes +
  impersonation), `library`, `titles`, `discover`,
  `lists`, `alerts`, `people`, `stats`, `settings`, `mcp` (serveur MCP sur
  `/api/mcp` par OAuth du kit ; ancienne adresse `/mcp` à clé gardée le temps
  de reconnecter Claude — voir `docs/mcp.md`).
- `services/` — `posters`, `sync` (upsert par compte), `statistics` (par compte),
  `notifications`, `scheduler`, `mcp_tools` (outils MCP = routes /api/*
  rejouées en interne).
- `static/` — `style.css` (jetons `:root`, accents `data-accent`, clair/sombre),
  `js/` (scripts classiques sans compilation, portée globale partagée, chargés
  dans l'ordre : `commun`, `cartes`, `menu`, `navigation`, `fiche`, `accueil`,
  `bibliotheque`, `decouvrir`, `futur`, `listes`, `profil`, `parametres`,
  `aide`, `demarrage` — tout démarrage dans `demarrage.js` ; `comptes.js` pour
  la page Comptes), `fonts.css`, `logo.svg`, `favicon.svg`, `sw.js`.
- `templates/` — `_base.html` (gabarit : préférences posées sur `<html>`),
  `_icons.html` (icônes `#i-…`, `ic()` en JS), `_logo.html`, `index.html`,
  `connexion.html` (401 sans passerelle), `bienvenue.html`, écrans d'auth (`demande`,
  `attente`, `refus`, `bloque`), `comptes.html`.

## Conventions

- Langue : français partout (UI, docs, commits).
- Couleurs uniquement via les variables `:root` de `style.css`.
- Endpoints dynamiques : JSON sous `/api/*`, `Cache-Control: no-store`.
- Écritures `/api/*` : en-tête `X-Cinetheque: 1` exigé quand le navigateur
  n'envoie pas `Sec-Fetch-Site` (anti-CSRF, `app.py`) — passer par `api()`
  dans `js/commun.js`, et le poser dans tout `fetch` écrit à la main.
- Front (refonte v29) : préférences d'affichage par compte (`/api/prefs`) ;
  fiche, feuilles et menus passent par `Couches` (le bouton retour du
  téléphone les referme) ; un titre changé est signalé par l'évènement
  `ct:titre` et redessiné partout par `majCartes()` ; jamais de `confirm()`,
  `alert()` ni `prompt()` : `confirmer()` / `demander()` ; chaque action
  réversible propose « Annuler » (`toast(…, {annuler})`).
- Service worker : le nom du cache suit `VERSION` — l'incrémenter à chaque
  changement de front.
  Il ne répond jamais lui-même aux navigations en ligne (redirections de la
  passerelle) : voir « Appli de l'écran d'accueil » dans `docs/passerelle.md`.
- Épisode « diffusé » : date ≤ aujourd'hui (fuseau `timezone`), ou sans date
  mais suivi d'un épisode diffusé — `sync.flag_diffuses()` / `sync.ep_diffuse_sql()`.
  Les marquages groupés et la progression ne comptent que ceux-là.
- Secrets (`.env`, config.json, settings.json, mcp-oauth.json, base) jamais committés.
- Liens CSS/JS : `asset('…')` dans les gabarits (`?v=<empreinte du contenu>`) ;
  cache long seulement avec la bonne empreinte, sinon `no-cache`.

## Vérifications avant commit

```bash
python3 -m py_compile panel/*.py panel/routes/*.py panel/services/*.py
for f in panel/static/js/*.js panel/static/sw.js; do node --check "$f"; done
bash -n install.sh scripts/*.sh proxmox/*.sh
```

## Déploiement

- `install.sh` idempotent (utilisateur dédié, config, systemd, sudoers).
- `scripts/update-panel.sh` : mise à jour GitHub (auto-remplaçante, détachée),
  refusée si un `.py` ne compile pas ; `scripts/restart-check.sh` redémarre et
  remet la version précédente si le site ne répond plus (`journalctl -t cinetheque-update`).
- Code et scripts appartiennent à root (lecture seule pour le service) ; seul
  `data/` est au compte `cinetheque`. Serveur : waitress si installé
  (`python3-waitress`), sinon serveur Flask.
- `scripts/verifier-site.sh` (kit) : vérifie le branchement depuis le LXC de la passerelle.
- `/sante` répond « ok » sans connexion (utilisé par `restart-check.sh`).
- `proxmox/cinetheque-lxc.sh` : déploiement LXC en une commande.

## Hors périmètre

Animés, notation/avis, notifications e-mail, statistiques par période,
chronologie manuelle (remplacée par les listes). *(Le multi-utilisateurs,
d'abord hors v1, est intégré en v2 — voir « Comptes » ci-dessus.)*

## Connexion : passerelle Authentik (super-nono.cc)

Ce site est publié derrière la passerelle de Noë (Authentik). Règles à respecter :

- **Pas de page de connexion, pas de mot de passe, pas de Cloudflare Access** dans
  l'app. Authentik connecte les personnes avant qu'elles n'arrivent ici.
- L'identité se lit **uniquement** avec `passerelle_auth.py` / `passerelle-auth.ts`
  (copié tel quel dans le projet, ne pas le réécrire) : `utilisateur()` /
  `lireUtilisateur()`. Ne jamais lire `X-Authentik-*` directement : ils ne valent
  que si `X-Passerelle-Cle` correspond à `PASSERELLE_CLE`.
- Une personne est identifiée par son **e-mail** (`X-Authentik-Email`), en minuscules.
  Admin = groupe « authentik Admins » (`u.admin`).
- Pages : `@connexion_requise` ou `@admin_requis`. API appelées aussi par des
  machines : `@personne_ou_machine`. Appels de machines seulement : `@machine_requise`.
- Tout ce qui est appelé par une machine (autre site sur l'IP locale, Home
  Assistant, webhook) arrive **sans** Authentik : vérifier un jeton
  (`SERVICE_JETONS`, `Authorization: Bearer`) ou une signature HMAC
  (`signature_valide`). Jamais de chemin public qui modifie des données sans vérification.
- **MCP (connecteur Claude)** : le site est son propre guichet OAuth (modèle
  RecipeLog), voir `passerelle/docs/mcp-oauth.md`. Rien à créer dans Authentik.
  - Flask : `brancher_mcp(app, nom="…")` puis `@mcp_requis` sur `/api/mcp`.
    TypeScript : `guichetMcp(req, "…")` en tête du routeur, `accesMcp(req)` dans `/api/mcp`.
    Ne pas réécrire l'OAuth, ne pas inventer de clé dans l'URL ni d'en-tête.
  - Serveur MCP sur `/api/mcp` uniquement. Chemins publics dans le hub :
    `/api/mcp$`, `/api/mcp/oauth/inscription`, `/api/mcp/oauth/jeton`,
    `/.well-known/oauth-protected-resource`, `/.well-known/oauth-authorization-server`.
    `/api/mcp/oauth/autoriser` et `/deconnecter` restent derrière Authentik.
  - `.env` : `PASSERELLE_URL_SITE=https://<site>.super-nono.cc`,
    `PASSERELLE_MCP_SECRET` (facultatif : vide = clé tirée de `PASSERELLE_CLE` et de l'adresse du site ; ne le demande pas à Noë), `PASSERELLE_MCP_POUR`
    (`admins` par défaut, `tous` ou un groupe), `PASSERELLE_MCP_FICHIER` (dossier sauvegardé).
  - Bouton « Déconnecter Claude » dans l'admin : `POST /api/mcp/oauth/deconnecter`.
  - Dans Claude : adresse `https://<site>.super-nono.cc/api/mcp`, Client ID et secret vides.
- **Comptes** : un compte local par e-mail, créé à la première visite (modèle :
  `exemple_comptes.py` du kit). Rôles et suspension dans le site ; qui peut
  **entrer** se règle dans le hub (« Réservé à certains groupes »), pas dans l'app.
- **Pages ouvertes à tous** (ex. salon de jeu par QR code, WebSocket) : chemins
  publics déclarés dans le hub, aucune lecture d'identité Authentik dessus,
  actions limitées, jamais d'action d'admin.
- **Appli sur l'écran d'accueil** : `/manifest.webmanifest`, icônes dans `/icones/`,
  `/apple-touch-icon.png` à la racine, entrée « Ajouter à l'écran d'accueil » dans
  Réglages. Le hub laisse toujours passer ces chemins sans connexion (le téléphone
  les lit sans cookie) : ne les déplace pas, sinon le raccourci prend l'icône de la
  page de connexion.
- Lien « Se déconnecter » : `/outpost.goauthentik.io/sign_out`.
  Lien « Mon compte » : `https://auth.super-nono.cc/if/user/`.
- Tout nouveau chemin public doit être ajouté dans le hub (Sites → le site →
  Chemins ouverts sans connexion) et signalé à Noë.
- Notifications : via BotPanel (`POST {BOTPANEL_URL}/api/notify`, adresse locale), jamais Discord en direct.
- Dev local : `PASSERELLE_CLE` vide + `PASSERELLE_DEV_EMAIL=...` (+ `PASSERELLE_DEV_ADMIN=1`).
- Variables `.env` : `PASSERELLE_CLE`, `SERVICE_JETONS` (format `nom:jeton,nom2:jeton2`, jetons d'au moins 24 caractères).

Guides complets : `passerelle/docs/brancher-un-projet.md` et `passerelle/docs/mcp-oauth.md` du dépôt SuperNon0/site.
