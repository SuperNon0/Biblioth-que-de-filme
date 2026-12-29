# Ciné 🎬

Bibliothèque personnelle de **films et séries**, auto-hébergée : enregistre ce
que tu as vu, ce que tu veux voir, suis tes séries épisode par épisode, mesure
le temps passé et découvre de nouveaux films. (Ancien nom : cinéthèque.)

Ciné est un **site du panel de la Passerelle** (super-nono.cc) :
https://cine.super-nono.cc. La connexion, l'apparence, les Paramètres communs,
la mise à jour, la sauvegarde, les notifications et le connecteur Claude
passent par le **kit de la Passerelle** (`panel/passerelle_kit/`). Chaque
personne a **sa propre bibliothèque**. Construit avec **Python + Flask** et
**SQLite**, alimenté par l'**API TMDB**. Aucune dépendance front (HTML/CSS/JS
sans compilation).

---

## Fonctionnalités

- **Bibliothèque** : films et séries, statuts (Vu / À voir plus tard / En cours),
  progression des séries (« où j'en suis : S x E y »), filtres par plateforme,
  durée, années, note et genre, tri ; séries mises de côté ou abandonnées.
- **Fiches** : durée, résumé, bande-annonce, casting, et **« Où regarder »**
  (Abonnement / Achat / Location) ; tes plateformes (**Paramètres → Mes
  plateformes**) ressortent. Films : visionnages multiples. Séries : saisons
  dépliables, épisodes, marquage par épisode / saison / série, ou « j'en ai vu
  5 hier soir » ; une idée de série à la fin de la dernière, et une petite fête
  quand la série est vraiment terminée. Films : **« Reste assis »** quand une scène
  suit le générique.
- **Interface** : charte commune **Encre** de la Passerelle (couleur et thème
  choisis une fois pour tous les sites), barre d'onglets sur téléphone, menu de
  gauche sur ordinateur, « Chercher un titre », menu rapide sur
  chaque affiche, **« Annuler »** pendant 5 s, bulles **« ? »**.
- **Suggestions** (accueil) : carte **« Reprendre »**, rangées Tendances, Au
  cinéma, Populaires, « Parce que tu as aimé », sagas, « Bientôt au cinéma ».
- **Swipe** : un titre à la fois, d'un geste (à voir, passer, fiche, déjà vu) ; aussi dans sa
  bibliothèque, pour choisir quoi regarder ce soir.
- **Découvrir** (« Pas intéressé », titres déjà vus cachés), **Futur** (agenda
  des sorties, alertes, films des acteurs et réalisateurs suivis), **Listes** (dont
  listes « dans l'ordre »), **Profil** (temps total, statistiques, acteurs
  et réalisateurs les plus vus, journal).
- **Plusieurs personnes** : chacune entre par Authentik et a sa bibliothèque,
  ses listes, ses épisodes vus, ses alertes. Un admin peut « voir en tant que »
  (Paramètres → Personnes).
- **Notifications** Discord par BotPanel, **en passant par le hub** : nouvel
  épisode (avec un bouton « Marquer vu »), film au cinéma, film en streaming.
- **Mes données** : export / import (format `cine-export/1` ; les anciens
  fichiers de cinéthèque se lisent encore).

---

## Connexion et personnes

- **Pas de page de connexion ni de mot de passe** : Authentik connecte la
  personne. L'identité se lit **uniquement** par le kit (`passerelle_auth`) : un
  en-tête `X-Authentik-*` n'est cru que si `X-Passerelle-Cle` est une clé
  acceptée (celle de `site.json` écrit par l'agent, sinon `PASSERELLE_CLE`).
- Un **compte** du site par e-mail (en minuscules), créé à la première visite.
  Qui peut **entrer** se règle dans le hub ; **admin** = groupe
  « authentik Admins ».
- **Cloisonnement** : `titres` et `listes` portent `compte_id` ; tout le reste en
  hérite. Chaque requête filtre par `auth.compte_courant_id()`.

---

## Architecture

Tout le code applicatif est dans **`panel/`** :

| Fichier / dossier | Rôle |
|---|---|
| `app.py` | App Flask, kit de la Passerelle, garde anti-CSRF, blueprints. |
| `passerelle.py` | Branchement du kit : `Kit(...)`, sections de Paramètres, Mes données, notifications, outils Claude. |
| `passerelle_kit/` | Kit de la Passerelle, **copié tel quel** (`passerelle_kit.py`, `passerelle_auth.py`, `cas.json`, `LISEZMOI.md`). |
| `config.py` | Config (`PANEL_CONFIG`) et lecture du `.env` (`/etc/cinetheque/.env`). |
| `settings_store.py` | Réglages : TMDB (réglages du kit), plateformes (base). |
| `auth.py` | Compte par e-mail, « voir en tant que », `compte_courant_id()`, appels internes. |
| `db.py` | SQLite, schéma, sauvegarde datée avant chaque migration. |
| `tmdb.py`, `reseau.py` | Client de l'API TMDB, connexion gardée ouverte. |
| `routes/` | `pages`, `accounts_routes`, `library`, `titles`, `discover`, `lists`, `alerts`, `people`, `stats`, `settings`, `prefs`. |
| `services/` | `posters`, `sync`, `fraicheur` (fiches tenues à jour), `memo` (réponses gardées), `statistics`, `notifications` (déclarées au kit), `scheduler`, `mcp_tools` (outils Claude), `donnees` (Mes données). |
| `static/` | `style.css` (composants de Ciné, avec les variables d'Encre), `js/`, `icones/` (favicon, icônes d'appli), `logo.svg`, `logo.png`. |
| `templates/` | `_base.html`, `_icons.html`, `_logo.html`, `index.html`. |

À la racine : `passerelle.json` (description du site pour le panel),
`nouveautes.json` (versions, la première donne la version du site),
`docs/idees-futures.md`.

**Vérifications avant chaque commit**

```bash
python3 -m py_compile panel/*.py panel/routes/*.py panel/services/*.py
for f in panel/static/js/*.js; do node --check "$f"; done
bash -n install.sh scripts/*.sh proxmox/*.sh
cd panel && python3 -m pytest tests
```

---

## Installation

Ciné tourne **depuis son dépôt git** : `/opt/cinetheque` est le dépôt (au compte
`cinetheque`), les données sont dans `/opt/cinetheque/data` (hors git),
`config.json` et `.env` dans `/etc/cinetheque`. L'**agent du panel** fait les
mises à jour (sauvegarde avant, retour tout seul si le site ne redémarre pas).

### Proxmox — une seule commande

```bash
bash -c "$(wget -qLO - https://raw.githubusercontent.com/SuperNon0/Biblioth-que-de-filme/main/proxmox/cinetheque-lxc.sh)"
```

### Dans un conteneur ou une VM Ubuntu

```bash
bash -c "$(wget -qLO - https://raw.githubusercontent.com/SuperNon0/Biblioth-que-de-filme/main/install.sh)"
```

Puis : `PASSERELLE_CLE` dans `/etc/cinetheque/.env` (hub → « Brancher un
projet »), `systemctl restart cinetheque-panel`, le site dans le hub
(sous-domaine `cine`), l'agent du panel dans le conteneur, et la clé TMDB dans
**Paramètres → TMDB**.

### Installation d'avant le panel

Une seule fois, en root dans le conteneur : `scripts/passer-au-panel.sh`
(sauvegarde des données, dépôt cloné dans `/opt/cinetheque`, données déplacées,
même service). Il s'arrête au premier problème et remet l'ancienne
installation.

### Développement local

```bash
cd panel
pip install flask waitress     # ou apt install python3-flask python3-waitress
PASSERELLE_DEV_EMAIL=toi@exemple.fr PASSERELLE_DEV_ADMIN=1 python3 app.py
```

La page a besoin de l'interface commune (`/commun/v1/`) : sans agent, le kit la
prend sur le hub (`PASSERELLE_URL_SITE` ou `PASSERELLE_HUB_URL`).

---

## Connecteur Claude (MCP)

Adresse **`https://cine.super-nono.cc/api/mcp`**, Client ID et secret vides.
Les outils de Ciné (chercher, ajouter_titre, marquer_episodes…) plus l'outil
commun `site`. Détails : [`docs/mcp.md`](docs/mcp.md).

## Notifications

Ciné déclare ses trois notifications au kit ; le hub les crée dans BotPanel
(`cine_episode`, `cine_cine`, `cine_streaming`). Détails :
[`docs/notifications.md`](docs/notifications.md).

---

## Logo

`panel/static/logo.png` (512×512, envoyé comme variable `logo` dans les
notifications) et `panel/static/logo.svg`. Les icônes d'appli (lavande) sont
dans `panel/static/icones/`, produites par `scripts/generer-icones.py`.

---

## Licence & attribution

Ce produit utilise l'API TMDb mais n'est ni approuvé ni certifié par TMDb.
*(This product uses the TMDb API but is not endorsed or certified by TMDb.)*
