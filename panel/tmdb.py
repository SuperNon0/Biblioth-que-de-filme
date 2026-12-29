"""Client de l'API TMDB (The Movie Database).

Encapsule tous les appels à TMDB derrière une petite classe, avec la seule
bibliothèque standard : aucune dépendance à installer. Les connexions à TMDB
restent ouvertes d'un appel à l'autre et les réponses voyagent compressées.

Attribution obligatoire (affichée en pied de page du site) :
« This product uses the TMDb API but is not endorsed or certified by TMDb. »
"""
import json
import re
import threading
import time
import urllib.parse
from collections import OrderedDict
from datetime import date, timedelta

import reseau

API_BASE = "https://api.themoviedb.org/3"
IMG_BASE = "https://image.tmdb.org/t/p"


# -- regroupement des variantes de plateformes ------------------------------
# TMDB liste de nombreuses variantes d'une même plateforme (« Netflix »,
# « Netflix basic with Ads », « Paramount+ Amazon Channel »…). On les ramène à
# la plateforme principale en retirant ces suffixes, pour une liste propre.
_PLAT_SUFFIXES = re.compile(
    r"\s*(?:-\s*)?(?:"
    r"(?:basic|standard|premium|essential)?\s*with ads|"
    r"avec (?:pub|pubs|publicit[ée]s?)|"
    r"amazon channel|apple tv channel|"
    r"with showtime|kids)\s*$",
    re.IGNORECASE)


def canon_platform(name):
    """Nom « canonique » d'une plateforme (sans suffixe de variante)."""
    if not name:
        return name
    s = str(name).strip()
    prev = None
    while prev != s:          # retire les suffixes en cascade (ex. « … with Ads Kids »)
        prev = s
        s = _PLAT_SUFFIXES.sub("", s).strip()
    return s or str(name).strip()



# -- cache mémoire partagé des réponses TMDB --------------------------------
# L'accueil enchaîne 20+ requêtes portant sur du catalogue public identique
# d'une ouverture à l'autre (tendances, populaires, genres…). On mémorise
# chaque réponse quelques minutes → premier chargement bien plus rapide et
# beaucoup moins d'appels à TMDB (on s'éloigne aussi des limites de débit).
# Cache en mémoire du processus (vidé au redémarrage/mise à jour), partagé
# entre threads. On ne mémorise QUE le catalogue public : les données perso
# (bibliothèque, statuts) ne passent jamais par TMDB.
_CACHE = OrderedDict()  # ordre = du moins au plus récemment utilisé (LRU)
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 500  # nombre d'entrées max (garde-fou mémoire)

# Listes du catalogue (tendances, populaires…) : elles bougent peu dans la
# journée, et les pages tirées au hasard par les suggestions finissent en cache.
_LISTES = re.compile(r"^/(trending|discover|movie/(popular|top_rated|now_playing|upcoming)"
                     r"|tv/(popular|top_rated)|(movie|tv)/\d+/recommendations)")


def _cache_ttl(path):
    """Durée de vie d'une entrée selon le type de ressource (en secondes)."""
    if path.startswith("/genre/") or path.startswith("/watch/providers"):
        return 86400   # genres / plateformes : quasi statiques → 24 h
    if path.startswith("/search/"):
        return 120     # recherche : court, pour dédupliquer la frappe
    if path.startswith("/person/"):
        return 6 * 3600   # filmographie : bouge peu, et relue pour les personnes suivies
    if _LISTES.match(path):
        return 3 * 3600
    return 600         # fiches : 10 min


def _cache_get(url, perimee=False):
    """Réponse mémorisée si encore valide, sinon None. ``perimee`` : l'accepte
    même trop vieille (TMDB ne répond plus : mieux vaut hier que rien).

    La réponse est gardée en texte et relue à chaque fois : chacun reçoit la
    sienne et peut la modifier, bien plus vite qu'avec une copie complète."""
    with _CACHE_LOCK:
        entry = _CACHE.get(url)
        if not entry or not (perimee or entry[0] > time.time()):
            return None
        _CACHE.move_to_end(url)              # récemment utilisée
    return json.loads(entry[1])


def _cache_put(url, brut, ttl):
    with _CACHE_LOCK:
        _CACHE[url] = (time.time() + ttl, brut)
        _CACHE.move_to_end(url)
        # Plein : on évince les moins récemment utilisées (avant, tout le cache
        # était vidé d'un coup, genres et plateformes compris).
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


class TMDBError(RuntimeError):
    """Erreur d'appel TMDB (réseau, clé invalide, quota…)."""


_ESSAIS = 3                 # demandes au plus pour une réponse (débit dépassé, panne passagère)
_ATTENTE_MAX = 3            # secondes d'attente au plus avant de redemander


def _telecharger(url, timeout):
    """Le texte JSON d'une adresse. TMDB sature (429) ou bafouille (5xx) : on
    redemande un peu plus tard au lieu d'afficher une erreur."""
    for essai in range(_ESSAIS):
        code, corps, entetes = reseau.lire(url, timeout, "application/json")
        if code == 200:
            return corps
        if essai + 1 < _ESSAIS and (code == 429 or code >= 500):
            try:
                pause = float(entetes.get("Retry-After"))
            except (TypeError, ValueError):
                pause = 0.4 * (essai + 1)
            time.sleep(min(max(pause, 0.1), _ATTENTE_MAX))
            continue
        if code == 401:
            raise TMDBError("Clé API TMDB invalide.")
        raise _Reponse(code)


class _Reponse(TMDBError):
    """TMDB a répondu, mais par un refus."""

    def __init__(self, code):
        super().__init__(f"TMDB a répondu HTTP {code}.")
        self.code = code


def _note(r):
    """Note sur 10, arrondie. TMDB envoie parfois « null » pour un titre sans
    vote : une seule de ces notes faisait échouer toute la page."""
    return round(r.get("vote_average") or 0, 1)


class TMDB:
    def __init__(self, api_key, language="fr-FR", region="FR", timeout=8, cache=True):
        self.api_key = api_key
        self.language = language
        self.region = region
        self.timeout = timeout
        # cache=False : appels de fond (planificateur) qui ne doivent pas
        # évincer du cache partagé ce que l'interface vient de charger.
        self.cache = cache

    # -- bas niveau --------------------------------------------------------
    def _get(self, path, **params):
        if not self.api_key:
            raise TMDBError("Clé API TMDB manquante (à renseigner dans Paramètres).")
        params.setdefault("api_key", self.api_key)
        params.setdefault("language", self.language)
        url = f"{API_BASE}{path}?{urllib.parse.urlencode(params)}"
        cached = _cache_get(url) if self.cache else None  # mémorisée → pas d'appel réseau
        if cached is not None:
            return cached
        try:
            brut = _telecharger(url, self.timeout)
            data = json.loads(brut)
            if not isinstance(data, dict):
                raise ValueError("réponse inattendue")
        except (TMDBError, reseau.Panne, ValueError) as exc:
            panne = not isinstance(exc, TMDBError) or getattr(exc, "code", 0) >= 500
            ancienne = _cache_get(url, perimee=True) if panne else None
            if ancienne is not None:
                return ancienne
            if isinstance(exc, TMDBError):
                raise
            raise TMDBError("TMDB ne répond pas. Réessaie dans un instant.") from exc
        if self.cache:
            _cache_put(url, brut, _cache_ttl(path))   # on ne mémorise que les succès
        return data

    # -- images ------------------------------------------------------------
    @staticmethod
    def image_url(path, size="w500"):
        return f"{IMG_BASE}/{size}{path}" if path else None

    # -- recherche ---------------------------------------------------------
    def search(self, query, page=1):
        """Recherche multi (films + séries), filtrée sur ces deux types."""
        data = self._get("/search/multi", query=query, page=page,
                          include_adult="false")
        results = [r for r in data.get("results", [])
                   if r.get("media_type") in ("movie", "tv")]
        return [self._brief(r) for r in results]

    # -- listes de découverte ---------------------------------------------
    def trending(self, media="all", window="week", page=1):
        data = self._get(f"/trending/{media}/{window}", page=page)
        return [self._brief(r) for r in data.get("results", [])
                if r.get("media_type") in ("movie", "tv") or media != "all"]

    def popular(self, media="movie", page=1):
        data = self._get(f"/{media}/popular", page=page, region=self.region)
        return [self._brief(r, media) for r in data.get("results", [])]

    def top_rated(self, media="movie", page=1):
        data = self._get(f"/{media}/top_rated", page=page)
        return [self._brief(r, media) for r in data.get("results", [])]

    def now_playing(self, page=1):
        """Films actuellement au cinéma (l'esprit « box-office »)."""
        data = self._get("/movie/now_playing", page=page, region=self.region)
        return [self._brief(r, "movie") for r in data.get("results", [])]

    def upcoming(self, page=1):
        return self.upcoming_page(page)["results"]

    def upcoming_page(self, page=1):
        """Une page des prochaines sorties au cinéma, avec le nombre de pages."""
        data = self._get("/movie/upcoming", page=page, region=self.region)
        return {"results": [self._brief(r, "movie") for r in data.get("results", [])],
                "total_pages": min(data.get("total_pages", 1) or 1, 500)}

    def recommendations(self, media, tmdb_id, page=1):
        data = self._get(f"/{media}/{tmdb_id}/recommendations", page=page)
        return [self._brief(r, media) for r in data.get("results", [])]

    def discover(self, media="movie", page=1, sort_by="popularity.desc",
                 genre=None, year=None, country=None, vote_count_gte=None,
                 year_gte=None, year_lte=None, provider=None, note_min=None,
                 runtime_lte=None, inclus=False, jusqu_a=None):
        """Catalogue filtrable pour l'onglet Découverte et les suggestions.

        ``runtime_lte`` : durée maximale (minutes) ; ``inclus`` : avec
        ``provider``, seulement ce qui est compris dans l'abonnement (ni achat
        ni location) ; ``jusqu_a`` : sorti au plus tard ce jour (AAAA-MM-JJ)."""
        params = {"page": page, "sort_by": sort_by, "include_adult": "false"}
        if runtime_lte:
            params["with_runtime.lte"] = runtime_lte
        if genre:
            params["with_genres"] = genre
        if country:
            params["with_origin_country"] = country
        if vote_count_gte:
            params["vote_count.gte"] = vote_count_gte
        if note_min:
            # Note minimale, avec un seuil de votes pour éviter les titres
            # obscurs notés 10/10 par 2 personnes.
            params["vote_average.gte"] = note_min
            params.setdefault("vote_count.gte", 100)
        if provider:
            # Filtre par plateforme de streaming (région requise par TMDB).
            params["with_watch_providers"] = provider
            params["watch_region"] = self.region
            if inclus:
                params["with_watch_monetization_types"] = "flatrate|free|ads"
        date_field = "primary_release_date" if media == "movie" else "first_air_date"
        if year:
            params["primary_release_year" if media == "movie"
                   else "first_air_date_year"] = year
        if year_gte:
            params[f"{date_field}.gte"] = f"{year_gte}-01-01"
        if year_lte:
            params[f"{date_field}.lte"] = f"{year_lte}-12-31"
        elif jusqu_a:
            params[f"{date_field}.lte"] = jusqu_a
        data = self._get(f"/discover/{media}", **params)
        return {
            "results": [self._brief(r, media) for r in data.get("results", [])],
            "page": data.get("page", 1),
            "total_pages": min(data.get("total_pages", 1), 500),
        }

    def genres(self, media="movie"):
        data = self._get(f"/genre/{media}/list")
        return data.get("genres", [])

    def watch_providers(self, media="movie"):
        """Plateformes de streaming disponibles dans la région, triées par
        priorité d'affichage (pour le filtre « Plateforme » de Découverte)."""
        data = self._get(f"/watch/providers/{media}", watch_region=self.region)
        provs = []
        for p in data.get("results", []):
            prio = (p.get("display_priorities") or {}).get(self.region,
                    p.get("display_priority", 999))
            provs.append({
                "id": p.get("provider_id"),
                "nom": p.get("provider_name"),
                "logo": self.image_url(p.get("logo_path"), "w92"),
                "prio": prio,
            })
        provs.sort(key=lambda x: x["prio"])
        return provs

    # -- fiches détaillées -------------------------------------------------
    def movie(self, tmdb_id):
        d = self._get(f"/movie/{tmdb_id}",
                      append_to_response="videos,watch/providers,credits,keywords")
        return self._movie_detail(d)

    def tv(self, tmdb_id):
        d = self._get(f"/tv/{tmdb_id}",
                      append_to_response="videos,watch/providers,credits")
        return self._tv_detail(d)

    def tv_light(self, tmdb_id):
        """Fiche série sans vidéos, plateformes ni casting (planificateur) :
        les saisons et l'affiche suffisent, pour une réponse bien plus légère."""
        return self._tv_detail(self._get(f"/tv/{tmdb_id}"))

    def season(self, tmdb_id, season_number):
        d = self._get(f"/tv/{tmdb_id}/season/{season_number}")
        return [self._episode(e) for e in d.get("episodes") or []]

    def sortie_salles(self, tmdb_id):
        """Date de sortie au cinéma dans la région (type 3, sinon 2 = sortie
        limitée), ou None. La date principale de TMDB est souvent celle des
        États-Unis : une alerte « au cinéma » partait trop tôt."""
        d = self._get(f"/movie/{tmdb_id}/release_dates")
        for bloc in d.get("results", []):
            if bloc.get("iso_3166_1") != self.region:
                continue
            for typ in (3, 2):
                dates = sorted(r["release_date"][:10] for r in bloc.get("release_dates", [])
                               if r.get("type") == typ and r.get("release_date"))
                if dates:
                    return dates[0]
        return None

    # -- normalisation -----------------------------------------------------
    def _brief(self, r, media=None):
        media = media or r.get("media_type") or "movie"
        typ = "serie" if media == "tv" else "film"
        titre = r.get("title") or r.get("name") or "Sans titre"
        date = r.get("release_date") or r.get("first_air_date") or ""
        return {
            "tmdb_id": r.get("id"),
            "type": typ,
            "titre": titre,
            "annee": int(date[:4]) if date[:4].isdigit() else None,
            "date_sortie": date or None,
            "resume": r.get("overview") or "",
            "affiche": self.image_url(r.get("poster_path")),
            "fond": self.image_url(r.get("backdrop_path"), "w780"),
            "note_tmdb": _note(r),
        }

    def _providers(self, d):
        """Plateformes de streaming (région courante), avec le MODE d'accès :
        Abonnement / Gratuit / Avec pubs / Location / Achat. Une même plateforme
        peut proposer plusieurs modes → on garde le plus favorable (abonnement en
        tête). Renvoie [{nom, logo, mode}] trié (abonnement d'abord)."""
        block = (d.get("watch/providers", {}).get("results", {})
                 .get(self.region, {}))
        found = {}  # nom -> {logo, cats:set}
        for key in ("flatrate", "free", "ads", "rent", "buy"):
            for p in block.get(key, []):
                name = p.get("provider_name")
                if not name:
                    continue
                e = found.setdefault(name, {
                    "logo": self.image_url(p.get("logo_path"), "w92"), "cats": set()})
                e["cats"].add(key)

        def mode_of(cats):
            if "flatrate" in cats:
                return "Abonnement"
            if "free" in cats:
                return "Gratuit"
            if "ads" in cats:
                return "Avec pubs"
            if "rent" in cats and "buy" in cats:
                return "Achat/Location"
            if "rent" in cats:
                return "Location"
            if "buy" in cats:
                return "Achat"
            return ""

        order = {"Abonnement": 0, "Gratuit": 1, "Avec pubs": 2,
                 "Achat/Location": 3, "Location": 4, "Achat": 5}
        out = [{"nom": n, "logo": e["logo"], "mode": mode_of(e["cats"])}
               for n, e in found.items()]
        out.sort(key=lambda x: order.get(x["mode"], 9))
        return out

    @staticmethod
    def _trailer(d):
        for v in d.get("videos", {}).get("results", []):
            if v.get("site") == "YouTube" and v.get("type") == "Trailer":
                return v.get("key")
        return None

    @staticmethod
    def _director(d):
        for c in d.get("credits", {}).get("crew", []):
            if c.get("job") == "Director":
                return c.get("name")
        return None

    # Mots-clés posés par les bénévoles de TMDB (retrouvés par leur nom ou leur numéro).
    _GENERIQUE = {"duringcreditsstinger": "pendant", 179431: "pendant",
                  "aftercreditsstinger": "apres", 179430: "apres"}

    @classmethod
    def _generique(cls, d):
        """Une scène cachée ? « pendant » ou « apres » le générique, « deux » quand il y
        en a une de chaque, sinon « » (rien de connu : TMDB ne dit jamais « aucune »)."""
        vues = set()
        for m in (d.get("keywords") or {}).get("keywords") or []:
            vues |= {cls._GENERIQUE.get(m.get("name")), cls._GENERIQUE.get(m.get("id"))}
        vues.discard(None)
        return "deux" if len(vues) == 2 else "".join(vues)

    def _cast(self, d, limit=20):
        return [{"id": c.get("id"), "nom": c.get("name"),
                 "personnage": c.get("character"),
                 "photo": self.image_url(c.get("profile_path"), "w185")}
                for c in d.get("credits", {}).get("cast", [])[:limit]]

    _JOB_FR = {
        "Director": "Réalisateur", "Writer": "Scénariste",
        "Screenplay": "Scénario", "Story": "Histoire", "Producer": "Producteur",
        "Director of Photography": "Directeur photo",
        "Original Music Composer": "Musique", "Creator": "Créateur",
    }

    def _crew(self, d, limit=8):
        """Membres clés de l'équipe (réalisateur, scénariste, musique…)."""
        seen, out = set(), []
        for c in d.get("credits", {}).get("crew", []):
            job = c.get("job")
            if job not in self._JOB_FR:
                continue
            pid = c.get("id")
            if pid in seen:
                continue
            seen.add(pid)
            out.append({"id": pid, "nom": c.get("name"),
                        "poste": self._JOB_FR[job],
                        "photo": self.image_url(c.get("profile_path"), "w185")})
            if len(out) >= limit:
                break
        return out

    METIERS = {"Acting": "Interprétation", "Directing": "Réalisation",
               "Writing": "Scénario", "Production": "Production", "Sound": "Musique",
               "Camera": "Image", "Editing": "Montage", "Art": "Décors",
               "Costume & Make-Up": "Costumes", "Visual Effects": "Effets visuels",
               "Lighting": "Lumière", "Crew": "Équipe technique"}

    def search_person(self, query):
        """Acteurs et réalisateurs dont le nom correspond (recherche « acteurs »)."""
        data = self._get("/search/person", query=query, include_adult="false")
        out = []
        for r in data.get("results", [])[:12]:
            connu = [k.get("title") or k.get("name") for k in r.get("known_for", [])
                     if k.get("title") or k.get("name")]
            metier = r.get("known_for_department") or ""
            out.append({"id": r.get("id"), "nom": r.get("name"),
                        "metier": self.METIERS.get(metier, metier),
                        "photo": self.image_url(r.get("profile_path"), "w185"),
                        "connu_pour": connu[:3]})
        return out

    @staticmethod
    def _invite(c):
        """De passage dans un talk-show, un journal ou une téléréalité ? Très populaires,
        ces émissions passaient devant tous les films d'un acteur."""
        role = (c.get("character") or "").lower()
        return bool({10767, 10763, 10764} & set(c.get("genre_ids") or [])) \
            and (not role or "self" in role) and "host" not in role and "present" not in role

    def person(self, person_id):
        """Fiche d'une personne : infos + filmographie (films et séries), rôles et
        réalisations, sans les émissions où elle est seulement invitée. ``films`` : les
        60 titres les plus connus ; ``a_venir`` : ses films pas encore sortis, du plus
        proche au plus lointain ; ``recents`` : ceux sortis il y a moins de six mois."""
        d = self._get(f"/person/{person_id}",
                      append_to_response="combined_credits")
        credits = d.get("combined_credits", {})
        # Un réalisateur n'apparaît que dans l'équipe : sans elle, sa filmographie
        # ne montrait que ses rôles.
        titres = [(c, c.get("character")) for c in credits.get("cast", [])]
        titres += [(c, "Réalisation") for c in credits.get("crew", []) if c.get("job") == "Director"]
        seen, films = set(), []
        for c, role in titres:
            media = c.get("media_type")
            if media not in ("movie", "tv") or self._invite(c):
                continue
            key = (c.get("id"), media)
            if key in seen:
                continue
            seen.add(key)
            brief = self._brief(c, media)
            brief["personnage"] = role
            brief["_pop"] = c.get("popularity") or 0
            films.append(brief)
        # Tri par popularité décroissante (les titres les plus connus d'abord).
        films.sort(key=lambda x: x.pop("_pop"), reverse=True)
        jour, il_y_a_6_mois = date.today().isoformat(), (date.today() - timedelta(days=180)).isoformat()
        dates = sorted((f for f in films if f["type"] == "film" and f["date_sortie"]),
                       key=lambda f: f["date_sortie"])
        return {
            "id": d.get("id"),
            "nom": d.get("name"),
            "bio": d.get("biography") or "",
            "naissance": d.get("birthday"),
            "lieu": d.get("place_of_birth"),
            "metier": self.METIERS.get(d.get("known_for_department") or "",
                                       d.get("known_for_department")),
            "photo": self.image_url(d.get("profile_path"), "w185"),
            "films": films[:60],
            "a_venir": [f for f in dates if f["date_sortie"] > jour],
            "recents": [f for f in dates if il_y_a_6_mois <= f["date_sortie"] <= jour],
        }

    def _movie_detail(self, d):
        brief = self._brief(d, "movie")
        coll = d.get("belongs_to_collection")
        brief.update({
            "duree": d.get("runtime"),
            "genres": [g["name"] for g in d.get("genres") or []],
            "pays": (d.get("origin_country") or [None])[0],
            "revenue": d.get("revenue"),
            "bande_annonce": self._trailer(d),
            "plateformes": self._providers(d),
            "realisateur": self._director(d),
            "casting": self._cast(d),
            "equipe": self._crew(d),
            "generique": self._generique(d),
            # Saga / chronologie (ex. « Le Labyrinthe » 1-2-3) si le film en fait partie.
            "collection": ({"id": coll.get("id"), "nom": coll.get("name")}
                           if coll else None),
        })
        return brief

    def collection(self, collection_id):
        """Films d'une saga (collection TMDB), triés par date de sortie."""
        d = self._get(f"/collection/{collection_id}")
        films = [self._brief(p, "movie") for p in d.get("parts", [])]
        films.sort(key=lambda f: f.get("date_sortie") or "9999")
        return {"nom": d.get("name"), "films": films}

    def _tv_detail(self, d):
        brief = self._brief(d, "tv")
        saisons = [{"numero": s.get("season_number"),
                    "nom": s.get("name"),
                    "nb_episodes": s.get("episode_count"),
                    "affiche": self.image_url(s.get("poster_path"))}
                   for s in d.get("seasons") or []
                   if (s.get("season_number") or 0) >= 1]
        brief.update({
            "genres": [g["name"] for g in d.get("genres") or []],
            "pays": (d.get("origin_country") or [None])[0],
            "duree": (d.get("episode_run_time") or [None])[0],
            # Saisons qui ont des épisodes : une saison annoncée vide faisait
            # croire à une synchro incomplète, relancée à chaque ouverture.
            "nb_saisons": (sum(1 for s in saisons if s["nb_episodes"] != 0)
                           if d.get("seasons") else d.get("number_of_seasons")),
            "nb_episodes": d.get("number_of_episodes"),
            "en_cours": d.get("in_production"),
            "prochain_episode": d.get("next_episode_to_air"),
            "bande_annonce": self._trailer(d),
            "plateformes": self._providers(d),
            "casting": self._cast(d),
            "equipe": self._crew(d),
            "saisons": saisons,
        })
        return brief

    def _episode(self, e):
        return {
            "saison": e.get("season_number"),
            "numero": e.get("episode_number"),
            "nom": e.get("name"),
            "resume": e.get("overview") or "",
            "image": self.image_url(e.get("still_path"), "w300"),
            "duree": e.get("runtime"),
            "date_diff": e.get("air_date"),
        }
