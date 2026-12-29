/* =========================================================================
   Ciné — Bibliothèque : puces avec compteurs et tri (B1), feuille
   « Filtres » (plateformes, durée, années, note, genre), grille, liste ou
   rangées par statut (B2, B3), sélection multiple par appui long (B4),
   recherche instantanée + TMDB + acteurs (B5). Aussi : « Que regarder ? »
   (au hasard) et l'ajout manuel d'un titre absent de TMDB.
   Les filtres travaillent sur MaBiblio (tous les titres chargés une fois) ; le
   dernier réglage est gardé sur l'appareil.
   ========================================================================= */
"use strict";

const TYPES_BIB = ["film", "serie"];
const STATUTS_BIB = ["en_cours", "a_voir", "vu", "favori", "cote", "abandon"];
/* Les puces se combinent : un type (Films, Séries) et un statut (À voir, Vus…). */
const SANS_FILTRE = { genre: "", plat: "", duree: "", annees: "", note: "" };
const REGLAGES_BIB = { type: "", statut: "", tri: "ajout", ...SANS_FILTRE };
const DUREES_BIB = [["", "Peu importe"], ["90", "Moins de 1 h 30"], ["120", "Moins de 2 h"], ["+120", "2 h et plus"]];
const PAR_LOT_BIB = 90;          // affiches dessinées à la fois (le reste au défilement)
const Biblio = {
  ...REGLAGES_BIB, ...(cacheGet("bib") || {}), q: "",
  vue: ["grille", "liste", "rangees"].includes(PREFS.vue_biblio) ? PREFS.vue_biblio : "grille",
  choix: null,                   // Set des clés choisies (B4), sinon null
  _liste: [], _n: 0, _obs: null, _ext: 0, _ctrl: null, _sel: null, _genres: "",
};

/* ------------------------------------------------------- filtres et tri */
function garderFiltresBib() {
  cacheSet("bib", Object.fromEntries(Object.keys(REGLAGES_BIB).map((k) => [k, Biblio[k]])));
}
/* Le statut d'une puce : une série de côté ou abandonnée n'est plus « en cours ». */
function aStatut(t, s) {
  if (s === "favori") return t.favori;
  if (s === "cote" || s === "abandon") return t.rangement === s;
  return t.statut === s && !(s === "en_cours" && t.rangement);
}
/* Les plateformes incluses dans mes abonnements où se trouve un titre. */
const platsDe = (t) => t.dispos || (t.dispo ? [t.dispo.nom] : []);
/* Swipe dans ma bibliothèque : « Films », « À voir » et « Vus » de la page
   deviennent ses propres choix ; les autres puces, la recherche et la feuille
   « Filtres » restent des filtres, qu'on peut retirer (« libre »). */
const NOMS_STATUT = { en_cours: "En cours", favori: "Favoris", cote: "De côté", abandon: "Abandonnées" };
const choixSwipeBib = () => ({ ...(Biblio.type ? { type: Biblio.type } : {}),
  ...(Biblio.statut ? { vu: { a_voir: "jamais", vu: "deja" }[Biblio.statut] || "tout" } : {}) });
const nomSwipeBib = () => [NOMS_STATUT[Biblio.statut], Biblio.q.trim() && `« ${Biblio.q.trim()} »`,
  nbFiltresBib() && pluriel(nbFiltresBib(), "filtre")].filter(Boolean).join(" · ");
/* Un titre pas encore sorti ne se regarde pas ce soir ; une série abandonnée ne
   revient que si on la demande. */
function filtreSwipeBib({ vu = "tout", libre = false } = {}) {
  const statut = !libre && NOMS_STATUT[Biblio.statut] ? Biblio.statut : "";
  const garde = libre ? () => true : filtresFeuille({ ...Biblio }), q = libre ? "" : sansAccents(Biblio.q.trim());
  return (t) => !aVenir(t.date_sortie) && (vu === "tout" || t.statut === (vu === "deja" ? "vu" : "a_voir"))
    && (statut ? aStatut(t, statut) : t.rangement !== "abandon") && garde(t) && (!q || sansAccents(t.titre).includes(q));
}
/* La feuille « Filtres ». La durée ne parle que des films. */
function filtresFeuille(F) {
  const l = [];
  if (F.genre) l.push((t) => (t.genres || []).includes(F.genre));
  if (F.plat === "mes") l.push((t) => platsDe(t).length > 0);
  else if (F.plat) l.push((t) => platsDe(t).includes(F.plat));
  if (F.duree) {
    const max = Number(F.duree), long = F.duree[0] === "+";
    l.push((t) => t.type === "film" && t.duree > 0 && (long ? t.duree >= max : t.duree < max));
  }
  if (F.annees) {
    const a = Number(F.annees);
    l.push(a < 1980 ? (t) => t.annee && t.annee < 1980 : (t) => t.annee >= a && t.annee < a + 10);
  }
  if (F.note) l.push((t) => (t.note_tmdb || 0) >= Number(F.note));
  return (t) => l.every((f) => f(t));
}
const nbFiltresBib = () => Object.keys(SANS_FILTRE).filter((k) => Biblio[k]).length;
const TRIS_BIB = {
  ajout: (a, b) => (b.date_ajout || 0) - (a.date_ajout || 0),
  titre: (a, b) => String(a.titre).localeCompare(String(b.titre), "fr", { sensitivity: "base", numeric: true }),
  annee: (a, b) => (b.annee || -1) - (a.annee || -1) || TRIS_BIB.titre(a, b),
  note: (a, b) => (b.note_tmdb || -1) - (a.note_tmdb || -1) || TRIS_BIB.titre(a, b),
};

function calculBib() {
  const tous = MaBiblio.titres || [];
  const q = sansAccents(Biblio.q.trim());
  let base = tous.filter(filtresFeuille(Biblio));
  if (q) base = base.filter((t) => sansAccents(t.titre).includes(q));
  const { type, statut } = Biblio;
  // Le nombre d'une puce : ce qu'elle montrerait, l'autre choix gardé.
  const comptes = { tout: base.length };
  for (const c of [...TYPES_BIB, ...STATUTS_BIB]) comptes[c] = 0;
  for (const t of base) {
    if (t.type in comptes && (!statut || aStatut(t, statut))) comptes[t.type]++;
    if (!type || t.type === type) for (const s of STATUTS_BIB) if (aStatut(t, s)) comptes[s]++;
  }
  const liste = base.filter((t) => (!type || t.type === type) && (!statut || aStatut(t, statut)))
    .sort(TRIS_BIB[Biblio.tri] || TRIS_BIB.ajout);
  return { tous, liste, comptes };
}

function majChipsBib(comptes) {
  $$("#bib-chips [data-f]").forEach((b) => {
    const f = b.dataset.f, on = f === "tout" ? !Biblio.type && !Biblio.statut : f === Biblio.type || f === Biblio.statut;
    // « De côté » et « Abandonnées » n'apparaissent que s'il y en a.
    if (f === "cote" || f === "abandon") b.hidden = !on && !(comptes && comptes[f]);
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
    const n = b.querySelector(".n");
    if (n) n.textContent = comptes ? nb(comptes[b.dataset.f] || 0) : "";
  });
  const nf = nbFiltresBib(), past = $("#bib-nb-filtres");
  if (past) { past.hidden = !nf; past.textContent = nf || ""; }
  const tri = $("#bib-tri");
  if (tri) tri.value = Biblio.tri;
  $$("#bib-vue [data-vue]").forEach((b) => {
    const on = b.dataset.vue === Biblio.vue;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

/* Genres (ou plateformes) présents dans ma bibliothèque, du plus fréquent au plus rare. */
function compter(tous, valeurs) {
  const compte = new Map();
  for (const t of tous) for (const v of valeurs(t)) compte.set(v, (compte.get(v) || 0) + 1);
  return [...compte].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "fr"));
}
const htmlGenresBib = (tous) => `<option value="">Tous les genres</option>` + compter(tous, (t) => t.genres || []).map(([g, n]) =>
  `<option value="${esc(g)}">${esc(g)} (${nb(n)})</option>`).join("");
function majGenresBib(tous) {
  const sel = $("#bib-genre");
  if (!sel) return;
  if (Biblio.genre && !tous.some((t) => (t.genres || []).includes(Biblio.genre))) Biblio.genre = "";
  if (Biblio.plat && Biblio.plat !== "mes" && !tous.some((t) => platsDe(t).includes(Biblio.plat))) Biblio.plat = "";
  const html = htmlGenresBib(tous);
  if (html !== Biblio._genres) { Biblio._genres = html; sel.innerHTML = html; }
  sel.value = Biblio.genre;
}

/* ------------------------------------------------------------- affichage */
function rendreBib({ garder = false } = {}) {
  const box = $("#bib-contenu");
  if (!box) return;
  if (!MaBiblio.titres) { box.innerHTML = `<div class="grille">${squeletteGrille(12)}</div>`; return; }
  const { tous, liste, comptes } = calculBib();
  $("#bib-total").textContent = tous.length ? nb(tous.length) : "";
  majChipsBib(comptes);
  majGenresBib(tous);
  if (Biblio._obs) { Biblio._obs.disconnect(); Biblio._obs = null; }
  Biblio._liste = liste;

  if (!tous.length) {
    box.innerHTML = videHtml("lib", "Ta bibliothèque est vide",
      "Cherche un film ou une série pour l'ajouter, ou pioche dans les suggestions de l'accueil.",
      `<div class="ligne" style="justify-content:center"><button type="button" class="btn sm pri" data-palette>${ic("search", "s18")}Chercher un titre</button>
       <a class="btn sm" href="#decouvrir">${ic("compass", "s18")}Découvrir</a></div>`);
    return;
  }
  if (!liste.length) {
    const filtre = Biblio.type || Biblio.statut || nbFiltresBib();
    box.innerHTML = videHtml("search", "Aucun titre ne correspond",
      Biblio.q.trim() ? `Rien pour « ${Biblio.q.trim()} » dans ta bibliothèque${filtre ? " avec ces filtres" : ""}.` : "Retire un filtre pour en voir plus.",
      filtre ? `<button type="button" class="btn sm" data-bib-effacer>${ic("x", "s18")}Effacer les filtres</button>` : "");
    return;
  }
  const sel = Biblio.choix ? " selection" : "";
  // Rangées par statut (B3) : seulement quand aucun statut n'est filtré.
  if (Biblio.vue === "rangees" && (!Biblio.statut || Biblio.statut === "favori")) {
    const groupes = [["en_cours", "En cours"], ["a_voir", "À voir plus tard"], ["vu", "Vus"], ["cote", "De côté"], ["abandon", "Abandonnées"]];
    majHtml(box, `<div class="rangees-l${sel}">${groupes.map(([st, nom]) => {
      const items = liste.filter((t) => aStatut(t, st));
      if (!items.length) return "";
      const lien = items.length > 30 ? `<a class="lien-r" href="#bibliotheque/${st}">Tout voir · ${nb(items.length)}${ic("chev", "s16")}</a>`
        : `<span class="muted petit mono">${nb(items.length)}</span>`;
      return htmlRangee(nom, items.slice(0, 30), { cle: st, lien });
    }).join("")}</div>`);
    majToutesFleches(box);
    marquerChoisis();
    return;
  }
  const n = garder ? Math.max(Biblio._n, PAR_LOT_BIB) : PAR_LOT_BIB;
  Biblio._n = Math.min(n, liste.length);
  const morceau = liste.slice(0, Biblio._n);
  majHtml(box, Biblio.vue === "liste"
    ? `<div class="liste-t${sel}" id="bib-items" data-cle="liste">${morceau.map(htmlLigne).join("")}</div>`
    : `<div class="grille${sel}" id="bib-items" data-cle="grille">${morceau.map((t) => htmlCarte(t)).join("")}</div>`);
  if (Biblio._n < liste.length) suiteBib(box);
  marquerChoisis();
}

/* La suite des affiches arrive quand on approche du bas (grandes bibliothèques). */
function suiteBib(box) {
  const repere = document.createElement("div");
  repere.className = "suite-l";
  repere.setAttribute("aria-hidden", "true");
  box.append(repere);
  if (!("IntersectionObserver" in window)) {
    const reste = Biblio._liste.slice(Biblio._n);
    $("#bib-items").insertAdjacentHTML("beforeend", reste.map((t) => Biblio.vue === "liste" ? htmlLigne(t) : htmlCarte(t)).join(""));
    Biblio._n = Biblio._liste.length;
    repere.remove();
    return;
  }
  Biblio._obs = new IntersectionObserver((entrees) => {
    if (!entrees.some((e) => e.isIntersecting)) return;
    const items = $("#bib-items");
    if (!items) return;
    const lot = Biblio._liste.slice(Biblio._n, Biblio._n + PAR_LOT_BIB);
    items.insertAdjacentHTML("beforeend", lot.map((t) => Biblio.vue === "liste" ? htmlLigne(t) : htmlCarte(t)).join(""));
    Biblio._n += lot.length;
    marquerChoisis();
    if (Biblio._n >= Biblio._liste.length) { Biblio._obs.disconnect(); Biblio._obs = null; repere.remove(); }
  }, { rootMargin: "900px 0px" });
  Biblio._obs.observe(repere);
}

/* ------------------------------------------------ feuille « Filtres » */
/* Ce qui se règle une fois de temps en temps : le bouton annonce tout de suite
   combien de titres vont rester. Type et statut restent les puces de la page. */
function ouvrirFiltresBib() {
  const tous = MaBiblio.titres || [];
  const B = Object.fromEntries([...Object.keys(SANS_FILTRE), "tri"].map((k) => [k, Biblio[k]]));
  const puces = (nom, options) => `<div class="chips filtre-c" role="group" data-filtre="${nom}">${options.map(([v, l, n]) =>
    `<button type="button" class="chip${B[nom] === v ? " on" : ""}" data-v="${esc(v)}" aria-pressed="${B[nom] === v}">${esc(l)}${n ? ` <span class="n">${nb(n)}</span>` : ""}</button>`).join("")}</div>`;
  const plats = compter(tous, platsDe);
  const decennies = compter(tous, (t) => (t.annee ? [t.annee < 1980 ? "1970" : String(Math.floor(t.annee / 10) * 10)] : [])).sort((a, b) => b[0] - a[0]);
  const f = feuille({
    titre: "Filtres", classe: "filtres-f",
    html: `<div class="form">
      <div class="si-tel"><div class="lbl">Trier par</div>${puces("tri", [["ajout", "Ajout récent"], ["titre", "Titre"], ["annee", "Année"], ["note", "Note"]])}</div>
      <div><div class="lbl">Où regarder</div>${plats.length
        ? puces("plat", [["", "Partout"], ["mes", "Sur mes plateformes", tous.filter((t) => platsDe(t).length).length], ...plats.map(([p, n]) => [p, p, n])])
        : `<p class="muted petit">Aucun titre n'est inclus dans ${SUPER_ADMIN ? `<a href="#parametres/plateformes">tes plateformes</a>` : "tes plateformes"}.</p>`}</div>
      <div><div class="lbl">Durée (films)</div>${puces("duree", DUREES_BIB)}</div>
      <div><div class="lbl">Années</div>${puces("annees", [["", "Toutes"], ...decennies.map(([a, n]) => [a, a === "1970" ? "Avant 1980" : `Années ${a}`, n])])}</div>
      <div><div class="lbl">Note TMDB</div>${puces("note", NOTES_DEC)}</div>
      <div><label class="lbl" for="fb-genre">Genre</label><select class="select" id="fb-genre">${htmlGenresBib(tous)}</select></div>
      <div class="conf"><div class="bts"><button type="button" class="btn" data-fb-effacer>Tout effacer</button>
        <button type="button" class="btn pri" data-fb-ok></button></div></div>
    </div>`,
  });
  const sel = $("#fb-genre", f.el), ok = $("[data-fb-ok]", f.el);
  sel.value = B.genre;
  const compte = () => {
    const garde = filtresFeuille(B);
    const n = tous.filter((t) => garde(t) && (!Biblio.type || t.type === Biblio.type) && (!Biblio.statut || aStatut(t, Biblio.statut))).length;
    ok.textContent = n ? `Voir ${pluriel(n, "titre")}` : "Aucun titre";
  };
  compte();
  f.el.addEventListener("click", (e) => {
    const c = e.target.closest("[data-filtre] [data-v]");
    if (c) {
      const g = c.closest("[data-filtre]");
      B[g.dataset.filtre] = c.dataset.v;
      $$(".chip", g).forEach((x) => { x.classList.toggle("on", x === c); x.setAttribute("aria-pressed", x === c ? "true" : "false"); });
      compte();
      return;
    }
    const effacer = e.target.closest("[data-fb-effacer]");
    if (!effacer && !e.target.closest("[data-fb-ok]")) return;
    Object.assign(Biblio, B, effacer ? SANS_FILTRE : {});
    f.fermer();
    changerBib();
  });
  sel.addEventListener("change", () => { B.genre = sel.value; compte(); });
}
/* Un filtre ou un tri a changé : gardé, puis la liste repart du haut. */
function changerBib() {
  garderFiltresBib();
  rendreBib();
  deplierBarre();
  if (scrollY > 120) scrollTo(0, 0);
}

async function chargerBib({ forcer = false } = {}) {
  const avant = MaBiblio.titres, lecture = MaBiblio.charger({ forcer });
  if (!avant) rendreBib();           // la dernière connue de l'appareil, sinon un squelette
  try {
    await lecture;
    rendreBib({ garder: true });
  } catch (e) {
    if (!MaBiblio.titres) $("#bib-contenu").innerHTML = erreurHtml(e);
    else toastErr(e);
  }
}

/* Après un marquage : la bibliothèque se range à nouveau un instant plus tard,
   pour ne pas faire disparaître une affiche sous le doigt. Tout est déjà en
   mémoire (MaBiblio) : rien n'est redemandé au serveur, sauf après un import. */
const rafraichirBib = plusTard(() => {
  if (Nav.page !== "bibliotheque") return;      // elle se redessine en y revenant
  if (Biblio.choix || Couches.pile.some((c) => !c.vue)) { rafraichirBib(); return; }
  if (MaBiblio._perimee) chargerBib(); else rendreBib({ garder: true });
}, 1500);
document.addEventListener("ct:titre", () => { if (MaBiblio.titres) rafraichirBib(); });

/* ------------------------------------------------- recherche (B5) */
const chercherExtBib = plusTard(async () => {
  const box = $("#bib-ext");
  const q = Biblio.q.trim();
  const my = ++Biblio._ext;
  if (Biblio._ctrl) Biblio._ctrl.abort();
  if (q.length < 2 || !CT.tmdb) { box.innerHTML = ""; return; }
  Biblio._ctrl = new AbortController();
  box.innerHTML = `<div class="sec-h"><h2 class="sec-t">Sur TMDB</h2></div><div class="grille">${squeletteGrille(6)}</div>`;
  try {
    const [tm, pe] = await Promise.all([
      api(`/api/search?q=${encodeURIComponent(q)}`, { signal: Biblio._ctrl.signal }),
      q.length >= 3 ? api(`/api/search/person?q=${encodeURIComponent(q)}`, { signal: Biblio._ctrl.signal }).catch(() => ({ results: [] }))
        : Promise.resolve({ results: [] }),
    ]);
    if (my !== Biblio._ext) return;
    const locaux = new Set(calculBib().liste.map(cleDe));
    const ext = (tm.results || []).map(retenir).filter((t) => !locaux.has(cleDe(t)));
    const pers = (pe.results || []).filter((p) => p.id);
    let h = "";
    if (pers.length) {
      h += `<div class="sec-h"><h2 class="sec-t">${ic("users", "s18")}Personnes</h2></div>
        <div class="cast">${pers.slice(0, 8).map((p) => htmlPersonne(p, p.metier)).join("")}</div>`;
    }
    if (ext.length) {
      h += `<div class="sec-h"><h2 class="sec-t">${ic("sparkle", "s18")}Sur TMDB<span class="muted petit mono">pas encore chez toi</span></h2></div>
        <div class="grille">${ext.map((t) => htmlCarte(t)).join("")}</div>`;
    }
    box.innerHTML = h || `<p class="muted petit" style="text-align:center">Rien d'autre sur TMDB pour « ${esc(q)} ».</p>`;
  } catch (e) {
    if (e.name === "AbortError" || my !== Biblio._ext) return;
    box.innerHTML = `<p class="muted petit" style="text-align:center">${esc(e.message)}</p>`;
  }
}, 380);

/* ----------------------------------------------- sélection multiple (B4) */
function marquerChoisis() {
  $$("#bib-contenu .grille, #bib-contenu .liste-t, #bib-contenu .rangees-l").forEach((x) => x.classList.toggle("selection", !!Biblio.choix));
  $$("#bib-contenu [data-k]").forEach((el) => el.classList.toggle("choisi", !!Biblio.choix && Biblio.choix.has(el.dataset.k)));
}
function majBarreSel() {
  const b = Biblio._sel;
  if (!b) return;
  const n = Biblio.choix.size;
  b.el.querySelector(".compte").textContent = n ? pluriel(n, "choisi") : "Touche des affiches";
  $$("[data-sel]", b.el).forEach((x) => { if (x.dataset.sel !== "fin") x.disabled = !n; });
}
function entrerSelection(premier = null) {
  if (Biblio.choix) { if (premier) basculerChoix(premier); return; }
  Biblio.choix = new Set(premier && premier.dataset.k ? [premier.dataset.k] : []);
  document.body.classList.add("mode-sel");
  const el = document.createElement("div");
  el.className = "barre-act sel";
  el.setAttribute("role", "toolbar");
  el.setAttribute("aria-label", "Titres choisis");
  el.innerHTML = `<button type="button" class="ib" data-sel="fin" aria-label="Terminer la sélection">${ic("x")}</button>
    <span class="compte" aria-live="polite"></span>
    <button type="button" class="btn sm" data-sel="liste" title="Ajouter à une liste" aria-label="Ajouter à une liste">${ic("listplus", "s18")}<span class="lib">Liste</span></button>
    <button type="button" class="btn sm" data-sel="vu" title="Marquer vu" aria-label="Marquer vu">${ic("check", "s18")}<span class="lib">Vu</span></button>
    <button type="button" class="btn sm dn" data-sel="retirer" title="Retirer de ma bibliothèque" aria-label="Retirer de ma bibliothèque">${ic("trash", "s18")}<span class="lib">Retirer</span></button>`;
  document.body.append(el);
  const couche = Couches.ouvrir(() => sortirSelection(), { el, vue: true });
  Biblio._sel = { el, couche };
  el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-sel]");
    if (!b) return;
    if (b.dataset.sel === "fin") { Couches.fermer(couche); return; }
    actionGroupee(b.dataset.sel, b);
  });
  $("#bib-choisir")?.classList.add("on");
  marquerChoisis();
  majBarreSel();
}
function sortirSelection() {
  if (!Biblio.choix) return;
  Biblio.choix = null;
  document.body.classList.remove("mode-sel");
  if (Biblio._sel) Biblio._sel.el.remove();
  Biblio._sel = null;
  $("#bib-choisir")?.classList.remove("on");
  marquerChoisis();
}
function basculerChoix(el) {
  const k = el.dataset.k;
  if (!k || !Biblio.choix) return;
  if (Biblio.choix.has(k)) Biblio.choix.delete(k); else Biblio.choix.add(k);
  el.classList.toggle("choisi", Biblio.choix.has(k));
  vibrer(6);
  majBarreSel();
}

/* Liste / Vu / Retirer pour tous les titres choisis, avec un seul « Annuler ». */
async function actionGroupee(nom, btn) {
  const titres = [...Biblio.choix].map((k) => TITRES.get(k)).filter((t) => t && t.lid);
  if (!titres.length) return;
  if (nom === "liste") { listeGroupee(titres); return; }
  if (nom === "retirer") {
    const ok = await confirmer(`Retirer ${pluriel(titres.length, "titre")} de ta bibliothèque ?`, {
      ok: "Retirer", danger: true, detail: "Leurs épisodes vus et visionnages partent avec eux. « Annuler » reste possible 5 secondes." });
    if (!ok) return;
  }
  await occupe(btn, async () => {
    try {
      const r = await envoyerLot(titres, { action: nom });
      if (!r.touches) toast(nom === "vu" ? "Ces titres sont déjà vus" : "Rien à changer");
      else {
        toast(nom === "retirer" ? pluriel(r.touches, "titre retiré", "titres retirés")
          : pluriel(r.touches, "titre marqué vu", "titres marqués vus"), { annuler: r.annuler, apres: apresLotAnnule });
      }
      if (Biblio._sel) await Couches.fermer(Biblio._sel.couche);
      rendreBib({ garder: true });
    } catch (e) { toastErr(e); }
  });
}

/* Une seule demande et un seul « Annuler » pour toute la sélection. Les titres
   prennent l'état rendu par le serveur (retirés : plus rien). */
async function envoyerLot(titres, corps) {
  const r = await api("/api/library/lot", { method: "POST", body: { ids: titres.map((t) => t.lid), ...corps } });
  const cartes = new Map((r.titres || []).map((x) => [x.id, x]));
  for (const t of titres) await actualiserTitre(t, { etat: { titre: cartes.get(t.lid) || null }, signal: false });
  signaler("titre", { lot: true, titres });
  return r;
}
async function apresLotAnnule() {
  await MaBiblio.charger({ forcer: true }).catch(() => {});
  rendreBib({ garder: true });
  signaler("titre", { lot: true, titres: [] });
}

async function listeGroupee(titres) {
  const f = feuille({ titre: `Ranger ${pluriel(titres.length, "titre")} dans…`, html: squeletteLignes(3) });
  let listes = [];
  const rendre = async () => {
    try {
      ({ listes } = await api("/api/lists"));
      if (f.ferme) return;
      const perso = listes.filter((l) => l.systeme !== "a_voir");
      f.corps.innerHTML = `<div class="liste-r">${perso.map((l) => `<button type="button" class="li" data-liste="${l.id}">
          <span class="li-ic">${ic(l.systeme === "favoris" ? "heart" : l.ordonnee ? "hash" : "list")}</span>
          <span class="tx">${esc(l.nom)}<small>${pluriel(l.nb, "titre")}${l.ordonnee ? " · dans l'ordre" : ""}</small></span>
          ${ic("plus", "s18 muted")}</button>`).join("")}</div>
        <form class="ligne" data-nouvelle style="margin-top:12px">
          <input class="input" name="nom" placeholder="Nouvelle liste" autocomplete="off" aria-label="Nom de la nouvelle liste" maxlength="80">
          <button class="btn pri" type="submit">${ic("plus", "s18")}Créer</button></form>`;
    } catch (e) { f.corps.innerHTML = erreurHtml(e); }
  };
  const ranger = async (id, nom, btn) => occupe(btn, async () => {
    try {
      const r = await envoyerLot(titres, { action: "liste", liste_id: Number(id) });
      toast(r.touches ? `${pluriel(r.touches, "titre rangé", "titres rangés")} dans « ${nom} »` : `Déjà dans « ${nom} »`,
        { annuler: r.touches ? r.annuler : null, apres: () => { apresLotAnnule(); signaler("listes", { id: Number(id) }); } });
      signaler("listes", { id: Number(id) });
      await f.fermer();
      if (Biblio._sel) Couches.fermer(Biblio._sel.couche);
    } catch (e) { toastErr(e); }
  });
  await rendre();
  f.el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-liste]");
    if (!b) return;
    const l = listes.find((x) => String(x.id) === b.dataset.liste);
    ranger(b.dataset.liste, l ? l.nom : "la liste", b);
  });
  f.el.addEventListener("submit", async (e) => {
    const form = e.target.closest("[data-nouvelle]");
    if (!form) return;
    e.preventDefault();
    const nom = form.nom.value.trim();
    if (!nom) { form.nom.focus(); return; }
    try {
      const r = await api("/api/lists", { method: "POST", body: { nom } });
      await ranger(r.id, nom, form.querySelector("button"));
    } catch (err) { toastErr(err); }
  });
}

/* --------------------------------------------- « Que regarder ? » (roulette) */
function ouvrirRoulette(source = "library", type = "film") {
  const catalogue = source === "catalog";
  const f = feuille({
    titre: catalogue ? "Au hasard dans le catalogue" : "Que regarder ?", large: true, classe: "roulette",
    html: `<p class="muted petit roul-intro">${catalogue ? "Des titres populaires tirés au sort sur TMDB."
      : "Tiré au sort dans ta liste « À voir plus tard »."}</p>
      ${catalogue ? `<div class="seg roul-type" role="group" aria-label="Films ou séries">
        <button type="button" data-type="film">Films</button><button type="button" data-type="serie">Séries</button></div>` : ""}
      <div class="grille roul-g"></div>
      <div class="plus-res roul-b"><button type="button" class="btn pri" data-relancer>${ic("dice", "s18")}Relancer</button>
        <button type="button" class="btn" data-roul-swipe>${ic("swipe", "s18")}Un par un : Swipe</button></div>`,
  });
  const g = f.el.querySelector(".roul-g");
  const nbTitres = () => (ecranLarge() ? 8 : 6);
  const tirer = async () => {
    $$(".roul-type [data-type]", f.el).forEach((b) => b.classList.toggle("on", b.dataset.type === type));
    g.innerHTML = squeletteGrille(nbTitres());
    try {
      const qs = new URLSearchParams({ source, count: String(nbTitres()) });
      if (catalogue) qs.set("type", type);
      const { results = [] } = await api(`/api/roulette?${qs}`);
      if (f.ferme) return;
      g.innerHTML = results.length ? htmlCartes(results) : videHtml("bookmark", "Rien à tirer au sort",
        "Ajoute des titres « À voir plus tard » : le tirage se fera parmi eux.");
      animerEntree(g);
    } catch (e) { g.innerHTML = erreurHtml(e); }
  };
  f.el.addEventListener("click", (e) => {
    const relancer = e.target.closest("[data-relancer]");
    if (relancer) {
      relancer.querySelector("svg")?.classList.add("tourne");
      tirer().finally(() => relancer.querySelector("svg")?.classList.remove("tourne"));
      return;
    }
    if (e.target.closest("[data-roul-swipe]")) { f.fermer().then(() => ouvrirSwipe(catalogue ? { type } : { source: "bib" })); return; }
    const ty = e.target.closest(".roul-type [data-type]");
    if (ty) { type = ty.dataset.type; tirer(); return; }
    // Une affiche choisie : la feuille se ferme avant d'ouvrir la fiche.
    const po = e.target.closest(".po[data-k]");
    if (po && !e.target.closest("[data-more], [data-cloche]")) {
      const t = TITRES.get(po.dataset.k);
      if (!t) return;
      e.preventDefault();
      f.fermer().then(() => activerTitre(t));
    }
  });
  tirer();
  return f;
}

/* --------------------------------------------------- ajout manuel */
function ajoutManuel() {
  const f = feuille({
    titre: "Ajouter un titre absent de TMDB",
    html: `<form class="form" id="am-form">
      <div><label class="lbl" for="am-titre">Titre</label>
        <input class="input" id="am-titre" name="titre" required maxlength="200" autocomplete="off" autofocus></div>
      <div class="ligne am-l">
        <div class="seg" role="group" aria-label="Type"><button type="button" class="on" data-am-type="film">Film</button><button type="button" data-am-type="serie">Série</button></div>
        <div class="seg" role="group" aria-label="Statut"><button type="button" class="on" data-am-statut="a_voir">À voir</button><button type="button" data-am-statut="vu">Déjà vu</button></div>
      </div>
      <div class="ligne am-l">
        <div class="am-c"><label class="lbl" for="am-annee">Année</label>
          <input class="input" id="am-annee" name="annee" type="number" inputmode="numeric" min="1880" max="2100" placeholder="ex. 1998"></div>
        <div class="am-c" data-am-duree><label class="lbl" for="am-duree">Durée (minutes)</label>
          <input class="input" id="am-duree" name="duree" type="number" inputmode="numeric" min="1" max="1000" placeholder="ex. 105"></div>
      </div>
      <div><label class="lbl" for="am-resume">Résumé <span class="muted">(facultatif)</span></label>
        <textarea class="input" id="am-resume" name="resume" rows="3" maxlength="2000"></textarea></div>
      <p class="muted petit">La durée sert au temps total du Profil. Les séries ajoutées à la main n'ont pas d'épisodes.</p>
      <button class="btn pri w" type="submit">${ic("plus", "s18")}Ajouter à ma bibliothèque</button>
    </form>`,
  });
  let type = "film", statut = "a_voir";
  const form = f.el.querySelector("#am-form");
  f.el.addEventListener("click", (e) => {
    const ty = e.target.closest("[data-am-type]");
    if (ty) {
      type = ty.dataset.amType;
      $$("[data-am-type]", f.el).forEach((b) => b.classList.toggle("on", b === ty));
      f.el.querySelector("[data-am-duree]").hidden = type !== "film";
    }
    const st = e.target.closest("[data-am-statut]");
    if (st) {
      statut = st.dataset.amStatut;
      $$("[data-am-statut]", f.el).forEach((b) => b.classList.toggle("on", b === st));
    }
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const titre = form.titre.value.trim();
    if (!titre) { form.titre.focus(); return; }
    await occupe(form.querySelector("[type=submit]"), async () => {
      try {
        const r = await api("/api/library/manual", { method: "POST", body: {
          titre, type, statut, annee: form.annee.value || null,
          duree: type === "film" ? form.duree.value || null : null, resume: form.resume.value.trim() || null } });
        await f.fermer();
        toast(`« ${titre} » ajouté à ta bibliothèque`);
        await MaBiblio.charger({ forcer: true }).catch(() => {});
        rendreBib({ garder: true });
        signaler("titre", { titre: TITRES.get("l" + r.id), lid: r.id, type, classement: true });
      } catch (err) { toastErr(err); }
    });
  });
}

/* ----------------------------------------------------------- évènements */
/* Une puce s'ajoute à l'autre dimension (Films + À voir) ; la toucher encore la
   retire. Si l'association ne donne rien, l'autre choix s'efface. */
$("#bib-chips")?.addEventListener("click", (e) => {
  const b = e.target.closest("[data-f]");
  if (!b) return;
  const f = b.dataset.f, nom = TYPES_BIB.includes(f) ? "type" : "statut";
  if (f === "tout") {
    if (!Biblio.type && !Biblio.statut) return;
    Biblio.type = Biblio.statut = "";
  } else {
    Biblio[nom] = Biblio[nom] === f ? "" : f;
    if (Biblio[nom] && MaBiblio.titres && !calculBib().liste.length) Biblio[nom === "type" ? "statut" : "type"] = "";
  }
  changerBib();
});
function changerVueBib(vue) {
  if (vue === Biblio.vue) return;
  Biblio.vue = vue;
  rendreBib();
  // Le dernier affichage choisi devient celui du démarrage (Paramètres → Affichage).
  enregistrerPrefs({ vue_biblio: Biblio.vue }, { message: "" }).catch(() => {});
}
$("#bib-vue")?.addEventListener("click", (e) => {
  const b = e.target.closest("[data-vue]");
  if (b) changerVueBib(b.dataset.vue);
});
$("#bib-filtres")?.addEventListener("click", ouvrirFiltresBib);
$("#bib-genre")?.addEventListener("change", (e) => { Biblio.genre = e.target.value; changerBib(); });
$("#bib-tri")?.addEventListener("change", (e) => { Biblio.tri = e.target.value; changerBib(); });
$("#bib-q")?.addEventListener("input", (e) => {
  Biblio.q = e.target.value;
  rendreBib();
  chercherExtBib();
});
$("#bib-q")?.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && e.target.value) { e.preventDefault(); e.stopPropagation(); e.target.value = ""; Biblio.q = ""; rendreBib(); chercherExtBib(); }
});
$("[data-bib-roulette]")?.addEventListener("click", () => ouvrirRoulette("library"));
const MENU_BIB = [{ icone: "edit", texte: "Ajouter un titre absent de TMDB", action: () => ajoutManuel() }];
$("#bib-plus")?.addEventListener("click", (e) => Encre.menu(e.currentTarget, MENU_BIB, { titre: "Bibliothèque" }));
/* Téléphone : ce qui avait son bouton en haut de la page se range ici. */
$("#bib-plus-tel")?.addEventListener("click", (e) => Encre.menu(e.currentTarget, [
  ...[["grille", "grid", "Voir en grille"], ["liste", "rows", "Voir en liste"], ["rangees", "layers", "Voir en rangées par statut"]]
    .filter(([v]) => v !== Biblio.vue).map(([v, icone, texte]) => ({ icone, texte, action: () => changerVueBib(v) })),
  { icone: "dice", texte: "Que regarder ? Au hasard", action: () => ouvrirRoulette("library") },
  { icone: "checks", texte: "Choisir plusieurs titres", action: () => entrerSelection() },
  ...MENU_BIB,
], { titre: "Bibliothèque" }));
$("#bib-choisir")?.addEventListener("click", () => {
  if (Biblio.choix && Biblio._sel) Couches.fermer(Biblio._sel.couche);
  else entrerSelection();
});
const _bibContenu = $("#bib-contenu");
// Enregistré avant l'écouteur ci-dessous : le clic qui suit l'appui long est avalé d'abord.
if (_bibContenu) appuiLong(_bibContenu, ".po[data-k], .lt[data-k]", (el) => entrerSelection(el));
$("#bib-contenu")?.addEventListener("click", (e) => {
  if (e.target.closest("[data-bib-effacer]")) {
    Object.assign(Biblio, SANS_FILTRE, { type: "", statut: "", q: "" });
    $("#bib-q").value = "";
    changerBib();
    chercherExtBib();
    return;
  }
  if (!Biblio.choix) return;
  const el = e.target.closest("[data-k]");
  if (!el) return;
  e.preventDefault();
  e.stopPropagation();
  basculerChoix(el);
}, true);

Pages.bibliotheque = {
  afficher(sous, { change }) {
    if (sous) {
      // #bibliotheque/en_cours : ouvre sur ce filtre, puis l'adresse redevient simple.
      // Un lien de l'accueil montre tout ce qu'il annonce : les autres filtres s'effacent.
      if (TYPES_BIB.includes(sous) || STATUTS_BIB.includes(sous)) {
        // (« Tout voir » d'une rangée de cette page garde les filtres posés.)
        if (change) Object.assign(Biblio, SANS_FILTRE, { type: "", statut: "" });
        Biblio[TYPES_BIB.includes(sous) ? "type" : "statut"] = sous;
        garderFiltresBib();
      }
      Nav.sous = null;
      history.replaceState(history.state, "", "#bibliotheque");
    }
    if (!MaBiblio.titres || MaBiblio._perimee) chargerBib();
    else if (change || sous) rendreBib({ garder: true });
  },
};
