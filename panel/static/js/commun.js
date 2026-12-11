/* =========================================================================
   Ciné — outils communs (JavaScript sans dépendance ni compilation).
   Chargé en premier : sélecteurs, appels d'API, dates, préférences
   d'affichage. Messages, feuilles, confirmations, couches et bulles « ? »
   viennent d'Encre (interface commune, /commun/v1/commun.js).
   Les fichiers suivants partagent la portée globale des scripts classiques ;
   le démarrage se fait dans demarrage.js, chargé en dernier.
   ========================================================================= */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/* Configuration posée par le serveur : rôle, préférences, droits. */
const CT = (() => {
  try { return JSON.parse(document.getElementById("ct-config")?.textContent || "{}"); }
  catch (_) { return {}; }
})();
const SUPER_ADMIN = !!CT.superAdmin;

const ecranOrdi = () => matchMedia("(min-width: 1000px)").matches;
const ecranLarge = () => matchMedia("(min-width: 760px)").matches;
const pointeurFin = () => matchMedia("(hover: hover) and (pointer: fine)").matches;

/* Icône du jeu dessiné (templates/_icons.html). */
function ic(nom, cls = "") {
  return `<svg class="i${cls ? " " + cls : ""}" aria-hidden="true"><use href="#i-${nom}"/></svg>`;
}

function esc(str) {
  return String(str ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
const IMG_VIDE = "data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27/%3E";
// URL d'image prête pour un attribut HTML (échappée), ou une image vide.
const posterSrc = (u) => u ? esc(u) : IMG_VIDE;
// Valeur sûre pour url('…') dans un attribut style (guillemets, parenthèses…).
const cssUrl = (u) => esc(String(u || "").replace(/[\x00-\x20'"()\\]/g,
  (c) => "%" + c.charCodeAt(0).toString(16).padStart(2, "0")));

const plusTard = (fn, ms = 250) => {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
};
function vibrer(ms = 8) {
  try { if (navigator.vibrate) navigator.vibrate(ms); } catch (_) { /* refusé */ }
}
/* Évènements internes : « ct:titre » (un titre a changé), « ct:listes »… */
function signaler(type, detail = {}) {
  document.dispatchEvent(new CustomEvent("ct:" + type, { detail }));
}

/* ------------------------------------------------------------- appels API */
// Recharge la page pour repasser par la connexion, au plus une fois par minute
// (évite une boucle de rechargements si le serveur est simplement injoignable).
function reloadForLogin() {
  let last = 0;
  try { last = Number(sessionStorage.getItem("ct-reload")) || 0; } catch (_) { /* privé */ }
  if (Date.now() - last < 60000) return;
  try { sessionStorage.setItem("ct-reload", String(Date.now())); } catch (_) { /* privé */ }
  location.reload();
}

async function api(path, { method = "GET", body, signal } = {}) {
  // X-Cinetheque : preuve que l'appel vient de notre propre page (anti-CSRF).
  const opts = { method, headers: { "X-Cinetheque": "1" }, signal };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let resp;
  try {
    resp = await fetch(path, opts);
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    // En ligne mais requête bloquée : en pratique, session de la passerelle expirée
    // (redirection vers la page de connexion Authentik). On recharge pour se reconnecter.
    if (navigator.onLine) reloadForLogin();
    throw new Error(navigator.onLine ? "Le site ne répond pas." : "Pas de connexion internet.");
  }
  // Session de l'app expirée : retour au parcours de connexion.
  if (resp.status === 401) { reloadForLogin(); throw new Error("Session expirée."); }
  let data = {};
  try { data = await resp.json(); } catch (_) { /* réponse vide */ }
  if (!resp.ok) throw new Error(data.erreur || data.error || `Erreur ${resp.status}`);
  return data;
}

/* ------------------------------------------------------------------ dates */
const MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
  "août", "septembre", "octobre", "novembre", "décembre"];
const MOIS_COURTS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août",
  "sept.", "oct.", "nov.", "déc."];
const JOURS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"];
const deux = (n) => String(n).padStart(2, "0");
const majuscule = (s) => s ? s[0].toUpperCase() + s.slice(1) : s;

function isoLocal(d = new Date()) {
  return `${d.getFullYear()}-${deux(d.getMonth() + 1)}-${deux(d.getDate())}`;
}
function dateDe(iso) {
  const [a, m, j] = String(iso || "").slice(0, 10).split("-").map(Number);
  return new Date(a, (m || 1) - 1, j || 1);
}
/* Jours entre aujourd'hui et une date (négatif : passée). */
function joursJusqua(iso) {
  return Math.round((dateDe(iso) - dateDe(isoLocal())) / 86400000);
}
/* « 4 novembre », « 4 nov. 2027 » (année seulement si ce n'est pas l'année en cours). */
function fmtDate(iso, { court = false, annee = "auto" } = {}) {
  if (!iso) return "";
  const d = dateDe(iso);
  if (isNaN(d)) return String(iso);
  const jour = d.getDate() === 1 ? "1er" : String(d.getDate());
  const avecAnnee = annee === true || (annee === "auto" && d.getFullYear() !== new Date().getFullYear());
  return `${jour} ${(court ? MOIS_COURTS : MOIS)[d.getMonth()]}${avecAnnee ? " " + d.getFullYear() : ""}`;
}
/* « Mercredi 4 novembre ». */
function fmtJour(iso) {
  const d = dateDe(iso);
  return majuscule(`${JOURS[d.getDay()]} ${fmtDate(iso)}`);
}
/* « aujourd'hui », « demain », « dans 6 jours », « dans 3 semaines »… */
function dans(n) {
  if (n === 0) return "aujourd'hui";
  if (n === 1) return "demain";
  if (n === -1) return "hier";
  if (n < 0) return `il y a ${-n} jours`;
  if (n < 14) return `dans ${n} jours`;
  if (n < 60) return `dans ${Math.round(n / 7)} semaines`;
  return `dans ${Math.round(n / 30.4)} mois`;
}
function isoDeTs(ts) { return isoLocal(new Date(ts * 1000)); }
function fmtHeure(ts) {
  const d = new Date(ts * 1000);
  return `${d.getHours()} h ${deux(d.getMinutes())}`;
}
/* Durée en minutes → « 1 h 49 », « 45 min ». */
function fmtDuree(min) {
  min = Math.round(min || 0);
  if (!min) return "";
  const h = Math.floor(min / 60), m = min % 60;
  return h ? (m ? `${h} h ${deux(m)}` : `${h} h`) : `${m} min`;
}
const nb = (n) => Number(n || 0).toLocaleString("fr-FR");
/* « 1 épisode », « 4 épisodes » (0 et 1 au singulier, comme en français). */
function pluriel(n, mot, motPluriel = mot + "s") {
  return `${nb(n)} ${Math.abs(n) > 1 ? motPluriel : mot}`;
}
const codeEp = (s, e) => `S${s} · É${e}`;

/* ------------------------------------- outils de la charte Encre (commun.js) */
/* Messages, feuilles, confirmations, questions, couches, bulles « ? » : ceux
   d'Encre (chargé par /commun/v1/commun.js dans l'en-tête). Ciné garde ses
   noms courts pour ne pas réécrire chaque écran. */
const Couches = Encre.Couches;
const feuille = Encre.feuille;
const confirmer = Encre.confirmer;
const demander = Encre.demander;
const toastErr = Encre.toastErr;
const occupe = Encre.occupe;
const copier = Encre.copier;
const animerEntree = Encre.animerEntree;
const BULLES = Encre.bulles;
const ouvrirBulle = Encre.ouvrirBulle;
const fermerBulle = Encre.fermerBulle;

/* toast(texte, {annuler, apres}) : annuler peut être un jeton du serveur (ou
   une liste de jetons, action groupée, annulés du plus récent au plus ancien),
   ou une fonction. Le message et son « Annuler » sont ceux d'Encre. */
function toast(message, opts = {}) {
  const { annuler = null } = opts;
  if (annuler && typeof annuler !== "function") {
    const jetons = Array.isArray(annuler) ? [...annuler].reverse() : [annuler];
    opts = { ...opts, annuler: async () => {
      for (const jeton of jetons) await api("/api/undo", { method: "POST", body: { jeton } });
    } };
  }
  return Encre.toast(message, opts);
}

/* ---------------------------------------------------- préférences d'affichage */
/* Couleur et thème : Apparence commune (tous les sites). Ici, seulement ce qui
   est propre à Ciné : taille des affiches, titres sous les affiches, vue de la
   bibliothèque, carte « Reprendre », rangées de l'accueil. */
const PREFS = Object.assign({ affiche: "m", legendes: true,
  vue_biblio: "grille", reprendre: "carte", rangees: [] }, CT.prefs || {});

function appliquerPrefs() {
  const h = document.documentElement;
  h.dataset.affiche = PREFS.affiche;
  h.dataset.legendes = PREFS.legendes ? "1" : "0";
}

async function enregistrerPrefs(patch, { message = "Enregistré" } = {}) {
  const avant = { ...PREFS };
  Object.assign(PREFS, patch);
  appliquerPrefs();
  try {
    const r = await api("/api/prefs", { method: "POST", body: patch });
    Object.assign(PREFS, r.prefs || {});
    appliquerPrefs();
    if (message) toast(message);
    signaler("prefs", patch);
  } catch (e) {
    Object.assign(PREFS, avant);
    appliquerPrefs();
    toastErr(e);
    throw e;
  }
}

/* -------------------------------------------------- petit cache local */
/* Affiche tout de suite le dernier contenu connu, puis rafraîchit. Tolérant
   aux erreurs (navigation privée, quota) : n'empêche jamais l'affichage. */
function cacheGet(key) {
  try { const v = localStorage.getItem(key); return v ? JSON.parse(v) : null; }
  catch (_) { return null; }
}
function cacheSet(key, value) {
  try {
    const s = JSON.stringify(value);
    if (s.length < 600000) localStorage.setItem(key, s);  // garde-fou de quota
  } catch (_) { /* quota plein / mode privé */ }
}

/* ------------------------------------------------------- mes plateformes */
/* Variantes d'une même plateforme (miroir de canon_platform côté serveur) :
   « Netflix basic with Ads » → « Netflix ». */
const _PLAT_SUFFIXE = /\s*(?:-\s*)?(?:(?:basic|standard|premium|essential)?\s*with ads|avec (?:pub|pubs|publicit[ée]s?)|amazon channel|apple tv channel|with showtime|kids)\s*$/i;
function canonPlatform(nom) {
  let s = String(nom || "").trim(), prev = null;
  while (prev !== s) { prev = s; s = s.replace(_PLAT_SUFFIXE, "").trim(); }
  return s || String(nom || "").trim();
}
let MES_PLATEFORMES = new Set();
const ownsPlatform = (nom) => MES_PLATEFORMES.has(canonPlatform(nom).toLowerCase());
async function chargerMesPlateformes() {
  try {
    const s = await api("/api/settings");
    MES_PLATEFORMES = new Set((s.mes_plateformes || []).map((x) => canonPlatform(x).toLowerCase()));
    return s;
  } catch (_) { return null; }
}
/* Type indicatif d'une plateforme (TMDB ne le donne pas globalement). */
function platformType(nom) {
  const n = String(nom || "").toLowerCase();
  const achat = ["vod", "google play", "play store", "microsoft", "rakuten", "youtube", "amazon video"];
  if (achat.some((k) => n.includes(k))) return "buy";
  const abo = ["netflix", "disney", "prime video", "amazon prime", "paramount", "max", "hbo",
    "mycanal", "canal+", "ciné+", "cine+", "crunchyroll", "adn", "animation digital", "ocs",
    "universal+", "pass warner", "mubi", "shadowz", "filmo", "insomnia", "molotov", "tf1+",
    "m6+", "6play", "france tv", "arte", "britbox", "skyshowtime", "starz", "peacock", "hulu",
    "apple tv+", "apple tv plus", "universcine"];
  if (abo.some((k) => n.includes(k)) || n.includes("+") || /\bplus\b/.test(n)) return "sub";
  if (["apple tv", "orange", "bbox", "sfr", "fnac"].some((k) => n.includes(k))) return "buy";
  return "";
}

/* ------------------------------------------------------------- divers */
/* Appui long (B4, S2) : déclenche surAppui(el) après ~0,5 s sans bouger, et
   avale le clic qui suit pour ne pas ouvrir la fiche en plus. */
let dernierPointeur = "mouse";
addEventListener("pointerdown", (e) => { dernierPointeur = e.pointerType || "mouse"; }, true);
function appuiLong(racine, selecteur, surAppui, { delai = 480 } = {}) {
  let t = null, x0 = 0, y0 = 0, declenche = false;
  const annuler = () => { clearTimeout(t); t = null; };
  racine.addEventListener("pointerdown", (e) => {
    // Doigt ou stylet seulement : à la souris, il y a le clic droit et « ⋯ ».
    if (e.button !== 0 || e.pointerType === "mouse") return;
    const el = e.target.closest(selecteur);
    if (!el || !racine.contains(el) || e.target.closest(".po-more, .po-cloche, .ck, .plus, button.ib")) return;
    x0 = e.clientX; y0 = e.clientY; declenche = false;
    annuler();
    t = setTimeout(() => { t = null; declenche = true; vibrer(12); surAppui(el, e); }, delai);
  });
  racine.addEventListener("pointermove", (e) => {
    if (t && (Math.abs(e.clientX - x0) > 9 || Math.abs(e.clientY - y0) > 9)) annuler();
  }, { passive: true });
  racine.addEventListener("pointerup", annuler);
  racine.addEventListener("pointercancel", annuler);
  racine.addEventListener("scroll", annuler, { passive: true, capture: true });
  racine.addEventListener("click", (e) => {
    if (declenche) { e.preventDefault(); e.stopPropagation(); declenche = false; }
  }, true);
  racine.addEventListener("contextmenu", (e) => {
    if (dernierPointeur === "touch" && e.target.closest(selecteur)) e.preventDefault();
  });
}
