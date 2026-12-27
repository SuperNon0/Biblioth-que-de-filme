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
/* « Moins d'animations » : réglé dans l'appareil ou dans l'Apparence commune. */
const mouvementReduit = () => window.Anim && Anim.reduit ? Anim.reduit()
  : document.documentElement.dataset.mouvement === "reduit" || matchMedia("(prefers-reduced-motion: reduce)").matches;
/* Une animation du hub (Anim), si elle est là : le site marche aussi sans. */
const animer = (nom, ...a) => { if (window.Anim && Anim[nom] && a[0]) Anim[nom](...a); };
function vibrer(ms = 8) {
  try { if (navigator.vibrate) navigator.vibrate(ms); } catch (_) { /* refusé */ }
}
/* Évènements internes : « ct:titre » (un titre a changé), « ct:listes »… */
function signaler(type, detail = {}) {
  document.dispatchEvent(new CustomEvent("ct:" + type, { detail }));
}

/* ------------------------------------------------- mise à jour sans saut */
/* majHtml(el, html) : comme el.innerHTML = html, mais en ne touchant qu'à ce
   qui change. Les affiches déjà chargées ne clignotent pas, les animations ne
   rejouent pas, le défilement et le focus restent en place.
   - Les enfants qui portent une clé (data-k, data-cle, id, data-s / data-n)
     sont retrouvés même s'ils ont changé de place.
   - data-fige : attributs et contenu gérés par le script, jamais touchés.
   - Un bouton occupé (Encre.occupe) garde sa roue jusqu'à la réponse. */
function cleNoeud(n) {
  if (n.nodeType !== 1) return "";
  const d = n.dataset;
  return d.cle || d.k || n.id || (d.s ? `${d.s}-${d.n || ""}` : "");
}
const OCCUPE_ATTRS = ["data-occupe", "aria-busy"];
function fondreAttributs(vieux, neuf) {
  const occupe = vieux.hasAttribute("data-occupe");
  if (occupe) neuf.classList.add("occupe");
  for (const a of [...vieux.attributes]) {
    if (!neuf.hasAttribute(a.name) && !(occupe && OCCUPE_ATTRS.includes(a.name))) vieux.removeAttribute(a.name);
  }
  for (const a of neuf.attributes) {
    if (vieux.getAttribute(a.name) !== a.value) vieux.setAttribute(a.name, a.value);
  }
  // Case, interrupteur ou choix d'un menu : l'état réel suit l'attribut.
  if (vieux.nodeName === "INPUT" && (vieux.type === "checkbox" || vieux.type === "radio")) {
    vieux.checked = neuf.hasAttribute("checked");
  } else if (vieux.nodeName === "OPTION") vieux.selected = neuf.hasAttribute("selected");
}
function fondreNoeud(vieux, neuf) {
  if (vieux.nodeType !== 1) {
    if (vieux.data !== neuf.data) vieux.data = neuf.data;
    return;
  }
  if (vieux.hasAttribute("data-fige") || vieux.isEqualNode(neuf)) return;
  fondreAttributs(vieux, neuf);
  fondreEnfants(vieux, neuf);
}
function fondreEnfants(vieux, neuf) {
  const nouveaux = [...neuf.childNodes];
  const gardes = new Set(nouveaux.map(cleNoeud).filter(Boolean));
  const parCle = new Map();
  for (const n of [...vieux.childNodes]) {
    const k = cleNoeud(n);
    if (!k) continue;
    if (!gardes.has(k) || parCle.has(k)) n.remove(); else parCle.set(k, n);
  }
  let ici = vieux.firstChild;
  for (const n of nouveaux) {
    const k = cleNoeud(n);
    let v = null;
    if (k) {
      v = parCle.get(k) || null;
      parCle.delete(k);
      if (v && v.nodeName !== n.nodeName) { if (v === ici) ici = ici.nextSibling; v.remove(); v = null; }
    } else {
      // Un simple blanc entre deux éléments ne doit pas décaler la suite.
      while (n.nodeType === 1 && ici && ici.nodeType !== 1 && !ici.data.trim()) { const blanc = ici; ici = ici.nextSibling; blanc.remove(); }
      if (ici && !cleNoeud(ici) && ici.nodeName === n.nodeName) v = ici;
    }
    if (!v) { vieux.insertBefore(n, ici); continue; }
    if (v === ici) ici = ici.nextSibling; else vieux.insertBefore(v, ici);
    fondreNoeud(v, n);
  }
  while (ici) { const apres = ici.nextSibling; ici.remove(); ici = apres; }
}
function majHtml(el, html) {
  const m = document.createElement("template");
  m.innerHTML = html;
  if (el.firstChild) fondreEnfants(el, m.content); else el.append(m.content);
}
/* Le même principe pour un seul élément, redessiné sur place. */
function majElement(el, html) {
  const m = document.createElement("template");
  m.innerHTML = html.trim();
  const neuf = m.content.firstElementChild;
  if (neuf) fondreNoeud(el, neuf);
}

/* ------------------------------------------------------------- appels API */
/* Connexion de la passerelle expirée : c'est l'interface commune qui le dit, avec
   « Se reconnecter » (Commun.connexion, hub 1.38). Avec un hub plus ancien, la
   page se recharge pour repasser par Authentik, au plus une fois par minute
   (sinon elle pourrait boucler) ; au-delà, un message propose de se reconnecter. */
let _messageConnexion = false;
function connexionExpiree() {
  const commune = window.Commun && window.Commun.connexion;
  if (commune) {
    // Elle vérifie elle-même. « d » vide sans « expiree » : elle n'avait encore rien lu.
    commune.verifier().then(({ expiree, d }) => { if (!expiree && !d) commune.montrer(true); }).catch(() => {});
    return Object.assign(new Error("Ta connexion a expiré."), { connexion: true });
  }
  let der = 0;
  try { der = Number(sessionStorage.getItem("ct-reload")) || 0; } catch (_) { /* privé */ }
  if (Date.now() - der >= 60000) {
    try { sessionStorage.setItem("ct-reload", String(Date.now())); } catch (_) { /* privé */ }
    location.reload();
  } else if (!_messageConnexion) {
    _messageConnexion = true;
    Encre.toast("Ta connexion a expiré.", { erreur: true, duree: Infinity,
      action: { texte: "Se reconnecter", faire: () => location.reload() } });
  }
  return new Error("Ta connexion a expiré.");
}

async function api(path, { method = "GET", body, signal } = {}) {
  // X-Cinetheque : preuve que l'appel vient de notre propre page (anti-CSRF).
  // redirect: "manual" : l'API ne redirige jamais ; une redirection vient de la
  // passerelle (page de connexion), donc la session a expiré.
  const opts = { method, headers: { "X-Cinetheque": "1" }, signal, redirect: "manual" };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let resp;
  try {
    resp = await fetch(path, opts);
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new Error(navigator.onLine ? "Le site ne répond pas. Réessaie dans un instant." : "Pas de connexion internet.");
  }
  if (resp.type === "opaqueredirect" || resp.status === 401) throw connexionExpiree();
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
// Connexion expirée : le bandeau commun le dit déjà, pas de second message.
const toastErr = (e) => (e && e.connexion ? null : Encre.toastErr(e));
const occupe = Encre.occupe;
const copier = Encre.copier;
const animerEntree = Encre.animerEntree;
const BULLES = Encre.bulles;
const ouvrirBulle = Encre.ouvrirBulle;
const fermerBulle = Encre.fermerBulle;

/* Défait une action : l'état retrouvé du titre est redessiné partout. */
async function defaire(jeton, t = null, lid = t && t.lid) {
  const r = await api(`/api/undo${lid ? "?etat=fiche" : ""}`, { method: "POST",
    body: { jeton, ...(lid ? { titre_id: lid } : {}) } });
  if (r.etat) await actualiserTitre(t, { etat: r.etat });
}

/* toast(texte, {annuler, titre, apres}) : annuler peut être un jeton du serveur
   ou une fonction. Avec « titre » (l'objet du registre), l'annulation rapporte
   l'état retrouvé de ce titre et le redessine partout, sans autre lecture.
   Le message et son « Annuler » sont ceux d'Encre. */
function toast(message, opts = {}) {
  const { annuler: jeton = null, titre: t = null } = opts;
  if (jeton && typeof jeton !== "function") {
    const lid = opts.lid || (t && t.lid);      // lid : titre qui vient d'être retiré
    opts = { ...opts, annuler: () => defaire(jeton, t, lid) };
  }
  return Encre.toast(message, opts);
}

/* ---------------------------------------------------- préférences d'affichage */
/* Couleur et thème : Apparence commune (tous les sites). Ici, seulement ce qui
   est propre à Ciné : taille des affiches, titres sous les affiches, vue de la
   bibliothèque, carte « Reprendre », rangées de l'accueil, ce qui n'est plus
   proposé (masquer) et le sens de Swipe (le côté de « J'aime »). */
const PREFS = Object.assign({ affiche: "m", legendes: true,
  vue_biblio: "grille", reprendre: "carte", rangees: [], masquer: "tout", swipe_sens: "gauche" }, CT.prefs || {});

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
/* Affiche tout de suite le dernier contenu connu, puis rafraîchit. Rangé par
   compte (un appareil peut servir à plusieurs personnes), jamais lu ni écrit
   pendant « voir en tant que ». Tolérant aux erreurs (navigation privée,
   quota) : n'empêche jamais l'affichage. */
const cleCache = (key) => `ct:${CT.moi || ""}:${key}`;
function cacheGet(key) {
  if (CT.imp) return null;
  try { const v = localStorage.getItem(cleCache(key)); return v ? JSON.parse(v) : null; }
  catch (_) { return null; }
}
function cacheSet(key, value) {
  if (CT.imp) return;
  try {
    const s = JSON.stringify(value);
    if (s.length < 600000) localStorage.setItem(cleCache(key), s);  // garde-fou de quota
  } catch (_) { /* quota plein / mode privé */ }
}
// Caches d'avant la version 31.2, communs à tous les comptes de l'appareil.
try {
  ["futur", "genres:film", "genres:serie", "sug2:all", "sug2:movie", "sug2:tv"].forEach((k) => localStorage.removeItem(k));
} catch (_) { /* privé */ }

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
    declenche = false;       // un appui long sans clic derrière n'avale pas le prochain
    // Doigt ou stylet seulement : à la souris, il y a le clic droit et « ⋯ ».
    if (e.button !== 0 || e.pointerType === "mouse") return;
    const el = e.target.closest(selecteur);
    if (!el || !racine.contains(el) || e.target.closest(".po-more, .po-cloche, .ck, .plus, button.ib")) return;
    x0 = e.clientX; y0 = e.clientY;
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
