# Ciné — mémoire projet

Bibliothèque personnelle de films et séries, auto-hébergée. **Multi-comptes à
données cloisonnées** (chaque personne a SA bibliothèque), derrière la
passerelle Authentik de super-nono.cc (https://cine.super-nono.cc). Depuis la
**v31**, Ciné fait partie du **panel de la Passerelle** : kit
`panel/passerelle_kit/`, Paramètres communs et charte Encre servis par le hub,
mise à jour et sauvegarde par l'agent (`passerelle.json`). Flask, déploiement
Proxmox. Nom affiché : « Ciné » (le dépôt et le service gardent « cinetheque »).

## Stack

- **Backend** : Python 3 + Flask (installable via `apt`).
- **Base** : SQLite (`panel/db.py`), fichier unique, exportable.
- **Front** : HTML + CSS + JS vanilla (aucun build, aucun framework front),
  par-dessus l'interface commune (`/commun/v1/commun.css` et `commun.js`).
- **Données** : API TMDB (`panel/tmdb.py`, urllib, sans dépendance).
- **Kit** : `panel/passerelle_kit/` (`passerelle_kit.py` + `passerelle_auth.py`),
  copié tel quel depuis le dépôt SuperNon0/site. **Ne jamais modifier ses
  fichiers** ; pour une nouvelle version, recopier tout le dossier.

## Charte Encre (interface commune)

- L'apparence (accent, thème clair/sombre, icône) se règle dans les
  Paramètres communs : Ciné ne la gère plus.
- `style.css` ne garde que ce qui est propre à Ciné (affiches, fiche, rangées) et
  ses jetons (`--cols`, `--po-*`, `--img-voile*`, `--coeur`, `--sh-*`). Tout le
  reste vient d'`encre.css` : réutiliser ses classes et composants.
- **Animations** : celles du hub seulement, par `animer("gonfler", …)` (`js/commun.js`), qui ne fait
  rien si le bloc manque. Jamais de `@keyframes` ni d'`.animate()` nouveaux ici : une animation
  qui manque se demande au hub (`passerelle/docs/animations.md` du dépôt SuperNon0/site).
- **Pas de vert** (« vu » = l'accent), **pas d'effet verre** (barres opaques),
  **un seul flou** (le fond de la fiche, `.fi-hero .fond`), explications dans des
  bulles « ? » (`.q`), **un bouton principal au plus** par écran.
- Composants : `Encre.feuille`, `Encre.menu`, `Encre.confirmer`, `toast`,
  `Couches` (le bouton retour du téléphone referme feuilles et menus). Jamais
  de `confirm()`, `alert()` ni `prompt()`.

## Barre de navigation (dessinée par le hub)

- **La barre est dessinée par le hub** (menu de gauche, barre du haut, onglets
  du téléphone, « Plus », bas de barre avec Paramètres, Aide, Se déconnecter).
  Ciné **déclare ses pages avec `kit.menu`** (`_menus()` dans `passerelle.py`,
  adresses en ancres `/#accueil`…) et **« Mes listes » avec `Commun.groupe`**
  (`navigation.js`) ; le nombre de titres avec `Commun.pastille("bibliotheque", n)`
  (`cartes.js`). Voir `passerelle/docs/barre-commune.md` du dépôt SuperNon0/site.
- **Ne jamais redessiner de barre** (pas de `.side`, `.top`, `.tabbar`, `.side-foot`
  dans les gabarits ni dans `style.css`), pas de Paramètres ni de Se déconnecter
  dans `kit.menu`, pas de `data-page` sur `<body>` pour `/` (l'ancre dit la page).
- Pas de Ctrl K (réservé au hub) : la palette « Chercher un titre » s'ouvre par
  les boutons `[data-palette]` des pages (Accueil, Bibliothèque).

## Comptes

- Identité : uniquement par le kit (voir la section passerelle en bas) ;
  `Kit(..., identite="plusieurs")`. Le compte du site est retrouvé **par e-mail
  en minuscules** (`auth.compte_par_email`), créé actif à la première visite.
- Rôles du site : `super_admin` et `membre`. Le **dernier super-admin est
  indestructible**. Qui peut **entrer** : le hub.
- **Cloisonnement** : `titres` et `listes` portent `compte_id` ; tout le reste
  hérite via `titre_id`. Chaque requête métier filtre par `auth.compte_courant_id()`
  (impersonation-aware). Écritures gardées par `_owns()`.
- **Impersonation** (« voir en tant que », section Personnes) : super-admins,
  suivie seulement si la personne réellement connectée est celle qui l'a lancée.
- Sauvegarde datée de la base avant chaque migration de version :
  `data/sauvegardes/`. Aucune migration qui supprime ou réécrit des données
  sans l'accord de Noë ; une colonne ou une table qui ne sert plus reste là.

## Architecture (`panel/`)

- `app.py` — app Flask, chemin du kit, anti-CSRF, compression gzip, blueprints.
- `passerelle.py` — création du `Kit` (id `cine`), sections de Paramètres
  (TMDB, Plateformes, Page d'accueil, Affichage, Entretien, Personnes),
  outils MCP, notifications.
- `config.py` — config (`PANEL_CONFIG`, défauts, surcharge env) + lecture du `.env` (`/etc/cinetheque/.env`).
- `settings_store.py` — réglages propres à Ciné (TMDB, plateformes…).
- `context.py` — accès partagé (config, client TMDB).
- `auth.py` — compte par e-mail, appels internes des outils MCP, impersonation,
  `compte_courant_id()`, décorateurs.
- `db.py` — SQLite par thread ; schéma, migrations, `audit()`.
- `tmdb.py` — client de l'API TMDB (réessaie sur 429 et 5xx, sert la dernière réponse connue si
  TMDB est en panne). Lit par `reseau.py` : une connexion gardée ouverte par fil d'exécution.
- `routes/` — `pages`, `accounts_routes` (Personnes + impersonation),
  `library`, `titles`, `discover`, `lists`, `alerts`, `people`, `stats`,
  `prefs`, `settings`, `propositions` (Swipe, titres écartés, « Et maintenant ? »).
- `services/` — `posters`, `sync` (upsert par compte), `statistics`,
  `propositions` (ce qu'on ne propose plus, paquet de Swipe), `personnes`
  (personnes suivies et leurs sorties), `memo` (réponses gardées), `fraicheur`
  (fiches tenues à jour), `donnees` (export / import du kit), `notifications` (déclarées au kit),
  `scheduler` (toutes les 6 h), `mcp_tools` (outils `@kit.outil` = routes
  /api/* rejouées en interne), `presets`, `undo`.
- `static/` — `style.css`, `js/` (scripts classiques sans compilation, portée
  globale partagée, chargés dans l'ordre : `commun`, `cartes`, `menu`,
  `navigation`, `envol`, `fiche`, `series`, `swipe`, `accueil`, `bibliotheque`, `decouvrir`, `futur`,
  `listes`, `profil`, `parametres`, `aide`, `demarrage` — tout démarrage dans
  `demarrage.js`), `icones/` (régénérées par `scripts/generer-icones.py`),
  `logo.svg`, `logo.png`.
- `templates/` — `_base.html`, `_icons.html` (icônes `#i-…`, `ic()` en JS),
  `_logo.html`, `index.html` (toutes les pages, sans barre : `.app > .main` ;
  `/parametres` y monte les Paramètres communs).
- `tests/` — essais pytest (outils MCP, export/import, notifications,
  cloisonnement, garde d'identité, anti-CSRF ; `test_fluidite.py` : écritures
  groupées, état joint, « Annuler », sélection multiple, journal, compression ;
  `test_choix.py` : rangement, suite, Swipe, écartés, personnes suivies ;
  `test_optimisation.py` : client TMDB, réponses gardées, fiches relues, journal, « Annuler », clé masquée).

## Conventions

- Langue : français partout (UI, docs, commits).
- Couleurs uniquement via les variables de l'interface commune ou de `style.css`.
- Endpoints dynamiques : JSON sous `/api/*`, `Cache-Control: no-store`.
- Écritures `/api/*` : en-tête `X-Cinetheque: 1` (ou `X-Site: 1`, celui de
  l'interface commune) exigé quand le navigateur n'envoie pas `Sec-Fetch-Site`
  (anti-CSRF, `app.py`) — passer par `api()` dans `js/commun.js`.
- Préférences d'affichage par compte (`/api/prefs`) ; un titre changé est
  signalé par l'évènement `ct:titre` et redessiné partout par `majCartes()` ;
  chaque action réversible propose « Annuler » (`toast(…, {annuler})`).
- **Rangement d'une série** (`titres.rangement` : `cote`, `abandon`, `actif`, ou
  vide) : c'est le choix fait à la main ; sans choix, une série en cours sans
  épisode vu depuis deux mois est « de côté » **au calcul** (`_progression`),
  jamais écrite en base. Cocher un épisode la remet dans « Reprendre ». Le front
  ne lit que la valeur calculée (`t.rangement`).
- **Ce qu'on ne propose plus** : table `ecartes` (`non` = « Pas intéressé »,
  `passe` = passé dans Swipe, 90 jours) et préférence `masquer` (`tout`, `vus`,
  `rien`). Toute nouvelle rangée de propositions passe par
  `services/propositions.py`. Évènement `ct:ecarte {titre, on}`.
- **Swipe** (`js/swipe.js`) : sens demandé par Noë, **vers la gauche = j'aime**,
  vers la droite = passer (préférence `swipe_sens`), vers le haut = la fiche,
  toucher = « Déjà vu » ou les épisodes. « Déjà vu » s'enregistre **sans date**.
  Deux sources : `catalogue` (à découvrir, `/api/swipe`) et `bib` (mes titres,
  tout dans la page : `MaBiblio.titres` + `filtreSwipeBib()`), avec « Tout / Films /
  Séries » et « Tout / Jamais vus / Déjà vus » (demandés par Noë). Dans `bib`,
  glisser n'écrit **rien** en base : la gauche garde « pour ce soir » (`Soir`,
  cache local, 12 heures), la droite passe au suivant.
- **L'affiche devient la fiche** (`js/envol.js`) : `ouvrirFiche(t, { depuis: carte })` fait voler l'affiche
  touchée jusqu'à la fiche, et l'y ramène à la fermeture, avec `Anim.deployer` du hub. Tout nouvel endroit
  qui ouvre une fiche depuis une affiche passe `depuis`. Sans affiche visible au retour : fermeture simple.
- **Scène après le générique** (`titres.generique` : `pendant`, `apres`, `deux`, `''` = rien de connu, vide =
  jamais demandé, donc fiche à relire) : lue dans les mots-clés de TMDB, affichée par `htmlAssis()`. TMDB ne
  dit jamais « aucune » : ne pas l'écrire.
- **Fin d'une série** : la fête (confettis, temps passé) seulement quand TMDB dit la série terminée (`finie`
  dans `/et-maintenant`) et au dernier épisode ; jamais pour un simple épisode, une saison ou un revisionnage.
- **Connexion expirée** : le message est celui de l'interface commune
  (`Commun.connexion`), jamais un second de Ciné ; `api()` marque son erreur
  `connexion: true` et `toastErr` se tait.
- **Suite d'épisodes** : `POST /api/title/<id>/suite` (`nombre`, `date`) ; la fin
  d'une série appelle `proposerSuite()` (`js/series.js`).
- **En-têtes sur téléphone** : deux lignes de boutons au plus ; ce qui se replie
  au défilement est dans `.barre-p`. `.si-tel` / `.si-large` : seulement sur
  téléphone / seulement sur grand écran.
- Service worker : celui du kit (`/sw.js`). Incrémenter `VERSION` (et
  `nouveautes.json`) à chaque changement.
- **Redessiner sans saut** : `majHtml(el, html)` (`commun.js`) à la place de
  `el.innerHTML = …` dès qu'un écran est redessiné : seul ce qui change est
  touché (enfants repérés par `data-k`, `data-cle`, `id`, `data-s`/`data-n` ;
  `data-fige` = géré par le script). Un seul élément : `majElement`.
- **Une action = une demande** : les routes d'écriture acceptent `?etat=1`
  (carte à jour) ou `?etat=fiche` (épisodes vus, temps, visionnages, journal du
  titre) et joignent `etat` à leur réponse (`titles.etat_titre`), « Annuler »
  compris (`titre_id`). Le front passe `etat` à `actualiserTitre()`, sans rien
  relire. `ct:titre` porte `{titre, etat, classement, retire}`.
- **Réponses gardées** : `@memo.lecture` (`services/memo.py`) sur une route de lecture qui rend un
  `dict` ne dépendant que de la base et du jour : la réponse, déjà compressée, sert jusqu'à la prochaine
  écriture (`db.version()`). Elle porte `sig` ; redemandée avec `?si=<sig>`, une ligne suffit si rien n'a
  changé. Écrire sans passer par `db.run` ou `db.ensemble` oblige à appeler `db.change()`.
- **N'envoyer que ce que l'écran montre** : `/api/title/<id>?leger=1` (sans les résumés d'épisodes ;
  `/resumes?saison=` les donne quand on en déplie un), `/api/preview?…&leger=1` (menu, Swipe),
  `sans_resumes()` sur les affiches de propositions. Les outils de Claude gardent tout.
- **Fiches tenues à jour** (`services/fraicheur.py`) : TMDB est relu à l'ouverture d'une fiche ancienne
  (`a_relire`, puis `POST /api/title/<id>/rafraichir`) et par petits lots toutes les 6 h. Ne touche
  jamais au statut, au cœur, aux épisodes vus ni aux dates de visionnage.
- **Affiches** : `posters.plus_tard()` les télécharge en arrière-plan ; aucune écriture ne les attend.
- **Journal** : retirer un visionnage retire aussi sa ligne du journal (`_oublier`), « Annuler » la remet.
- **Écritures groupées** : `with db.ensemble():` autour de plusieurs `db.run`
  (un seul enregistrement sur le disque, tout ou rien). Jamais d'appel réseau
  dedans. Sélection multiple : `POST /api/library/lot`.
- Caches locaux du navigateur : `cacheGet` / `cacheSet` (rangés par compte).
- Épisode « diffusé » : date ≤ aujourd'hui (fuseau `timezone`), ou sans date
  mais suivi d'un épisode diffusé — `sync.flag_diffuses()` / `sync.ep_diffuse_sql()`.
  Les marquages groupés et la progression ne comptent que ceux-là.
- Secrets (`.env`, config.json, la base, `data/`) jamais committés. Un réglage secret est déclaré dans
  `KitCine.SECRETS` (`passerelle.py`) : il ne ressort jamais, l'écran reçoit un masque.
- Liens CSS/JS : `asset('…')` dans les gabarits (`?v=<empreinte du contenu>`).

## Vérifications avant commit

```bash
python3 -m py_compile panel/*.py panel/routes/*.py panel/services/*.py
for f in panel/static/js/*.js; do node --check "$f"; done
bash -n install.sh scripts/*.sh proxmox/*.sh
python3 -m pytest -q panel/tests
```

## Déploiement

- Le site **tourne depuis son dépôt** : `/opt/cinetheque` est un clone Git,
  au compte `cinetheque` (plus de sudoers). Service
  `systemd/cinetheque-panel.service`.
- Mise à jour et sauvegarde : l'**agent de la Passerelle**, d'après
  `passerelle.json` (racine du dépôt). Plus de bouton « Mettre à jour » dans
  Ciné.
- `install.sh` : nouvelle installation (clone, config, service).
- `scripts/passer-au-panel.sh` : passage unique d'une installation v30 au
  panel (garde `data/` et le `.env`, retour arrière automatique en cas d'échec).
- `scripts/verifier-site.sh` (kit) : vérifie le branchement depuis le LXC de la passerelle.
- `/sante` répond « ok » sans connexion.
- `proxmox/cinetheque-lxc.sh` : déploiement LXC en une commande.
- L'agent ne touche jamais à `/etc/cinetheque/`.

## Hors périmètre

Animés, notation/avis, notifications e-mail, statistiques par période,
chronologie manuelle (remplacée par les listes).

## Connexion : passerelle Authentik (super-nono.cc)

Ce site est publié derrière la passerelle de Noë (Authentik). Règles à respecter :

- **Pas de page de connexion, pas de mot de passe, pas de Cloudflare Access** dans
  l'app. Authentik connecte les personnes avant qu'elles n'arrivent ici.
- L'identité se lit **uniquement** par le kit (`passerelle_auth`, copié tel
  quel). Ne jamais lire `X-Authentik-*` directement : ils ne valent que si
  `X-Passerelle-Cle` est une clé acceptée (celle de `site.json`, sinon
  `PASSERELLE_CLE`). Ne jamais affaiblir ce contrôle.
- Une personne est identifiée par son **e-mail** (`X-Authentik-Email`), en minuscules.
  Admin = groupe « authentik Admins » (`u.admin`).
- Pages : `@connexion_requise` ou `@admin_requis`. API appelées aussi par des
  machines : `@personne_ou_machine`. Appels de machines seulement : `@machine_requise`.
- Tout ce qui est appelé par une machine (autre site sur l'IP locale, Home
  Assistant, webhook) arrive **sans** Authentik : vérifier un jeton
  (`SERVICE_JETONS`, `Authorization: Bearer`) ou une signature HMAC
  (`signature_valide`). Jamais de chemin public qui modifie des données sans vérification.
- **MCP (connecteur Claude)** : servi par le kit (OAuth, `/api/mcp`), outils
  déclarés par `@kit.outil` dans `services/mcp_tools.py` (voir `docs/mcp.md`).
  Rien à créer dans Authentik. Ne pas réécrire l'OAuth, ne pas inventer de clé
  dans l'URL ni d'en-tête.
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
- **Appli sur l'écran d'accueil** : servie par le kit (`/manifest.webmanifest`,
  `/icone-*.png`, `/apple-touch-icon.png`), entrée « Ajouter à l'écran d'accueil » dans
  Réglages. Le hub laisse toujours passer ces chemins sans connexion (le téléphone
  les lit sans cookie) : ne les déplace pas, sinon le raccourci prend l'icône de la
  page de connexion.
- Lien « Se déconnecter » : `/outpost.goauthentik.io/sign_out`.
  Lien « Mon compte » : `https://auth.super-nono.cc/if/user/`.
- Tout nouveau chemin public doit être ajouté dans le hub (Sites → le site →
  Chemins ouverts sans connexion) et signalé à Noë.
- Notifications : `kit.notification` / `kit.notifier` → hub → BotPanel. Ciné ne parle jamais à BotPanel directement (voir `docs/notifications.md`).
- Dev local : `PASSERELLE_CLE` vide + `PASSERELLE_DEV_EMAIL=...` (+ `PASSERELLE_DEV_ADMIN=1`).
- Variables `.env` : `PASSERELLE_CLE`, `SERVICE_JETONS` (format `nom:jeton,nom2:jeton2`, jetons d'au moins 24 caractères).

Guides complets : `passerelle/docs/brancher-un-projet.md` et `passerelle/docs/mcp-oauth.md` du dépôt SuperNon0/site.
