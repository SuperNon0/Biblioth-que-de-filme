# Notifications de Ciné (v31)

Ciné **ne parle jamais à BotPanel directement**. Il déclare ses notifications
au kit, et les envoie par `kit.notifier(...)` au hub de la Passerelle, qui les
transmet à BotPanel (module à la carte « BotPanel », allumé ou coupé dans le
hub). Ciné ne crée jamais de notification dans BotPanel : c'est Noë qui les
crée, d'après Paramètres → BotPanel (bouton « Exemple »).

Code : `panel/services/notifications.py` (déclaration, envoi, action) et
`panel/services/scheduler.py` (le cycle).

## Les trois notifications

| Nom court | Dans BotPanel | Variables |
|---|---|---|
| `episode` | `cine_episode` | serie, code, titre, saison, episode, affiche, image, logo, personne, id |
| `cine` | `cine_cine` | titre, canal, affiche, image, logo, personne |
| `streaming` | `cine_streaming` | titre, plateformes, affiche, image, logo, personne |

Toutes les variables de la v30 sont gardées avec les mêmes noms (on peut en
ajouter, jamais en retirer ni en renommer). Dans BotPanel, les anciennes
notifications `cinetheque_*` sont à **renommer** en `cine_*` (pas à recréer), puis
compléter d'après « Exemple » (Paramètres → BotPanel de Ciné).

## Le bouton « Marquer vu »

La notification d'épisode porte le bouton « Marquer vu », qui lance l'action
`episode_vu` (donnée : `id`, le numéro de l'épisode). Le hub vérifie la
signature de BotPanel puis appelle Ciné : l'épisode est marqué vu sur le compte
de son propriétaire, exactement comme le bouton de la fiche. Si l'épisode était
déjà vu, la réponse le dit.

## Quand partent-elles ?

Toutes les 6 heures, un fil de fond :

1. resynchronise les séries suivies de **tous** les comptes ;
2. si le module BotPanel est allumé, envoie les nouveaux épisodes diffusés
   (depuis 7 jours au plus : au-delà, c'est un rattrapage, marqué sans message)
   et les alertes de sortie (cinéma, streaming) ;
3. seulement pour les comptes des **admins** d'Authentik : les bibliothèques
   des autres personnes ne déclenchent aucune notification.

La notification `cine` sert aussi aux **personnes suivies** (bouton « Me
prévenir à la sortie » sur la page d'un acteur ou d'un réalisateur) : même
message, mêmes variables, rien à créer dans BotPanel. Un film déjà suivi par une
alerte n'est annoncé qu'une fois (`sorties_envoyees`).

Chaque notification ne part qu'une fois : `episodes.notifie` et `alertes.vue`
ne sont posés que si l'envoi a réussi.
