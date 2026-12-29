/* =========================================================================
   Ciné — affiches (C1 à C4), grilles, rangées qui défilent et
   squelettes de chargement (A4).
   Chaque titre affiché est gardé dans TITRES : la carte ne porte que sa clé.
   Le menu rapide et les mises à jour sur place (après un marquage ou un
   « Annuler ») repartent de cet objet, sans recharger la page.
   ========================================================================= */
"use strict";

const TITRES = new Map();

/* État « dans ma bibliothèque » : toujours posé (null = rien), pour qu'une
   donnée plus récente efface bien l'ancienne. */
const ETAT_LOCAL = {
  lid: null, statut: null, favori: false, nb_vues: 0, date_ajout: null, vu_le: null,
  total_ep: 0, vus_ep: 0, next_saison: null, next_numero: null, next_nom: null,
  next_duree: null, revoit: false, a_venir: 0, prochaine_diffusion: null, dispo: null, dispos: null,
  rangement: null,     // série en cours mise de côté (« cote ») ou abandonnée (« abandon »)
};
const INFOS_TITRE = ["tmdb_id", "type", "titre", "annee", "affiche", "fond", "note_tmdb",
  "genres", "date_sortie", "nb_saisons", "resume", "alerte", "personnage", "duree"];

/* Même forme qu'un titre vienne de la bibliothèque (id local) ou de TMDB
   (local_id quand il y est déjà). */
function normTitre(it) {
  const n = {};
  for (const k of INFOS_TITRE) if (it[k] !== undefined && it[k] !== null) n[k] = it[k];
  for (const k of Object.keys(ETAT_LOCAL)) n[k] = it[k] ?? ETAT_LOCAL[k];
  n.lid = it.lid ?? it.local_id ?? it.id ?? null;
  n.favori = !!it.favori;
  return n;
}
const cleDe = (t) => t.lid ? "l" + t.lid : `t${t.type === "serie" ? "s" : "f"}${t.tmdb_id}`;

/* Range un titre dans le registre (fusion avec ce qu'on en savait déjà). */
function retenir(it) {
  const n = normTitre(it);
  const k = cleDe(n);
  const deja = TITRES.get(k);
  if (deja === it) return it;
  if (deja) {
    // Un résultat TMDB (local_id) ne dit pas tout d'un titre de ma
    // bibliothèque (plateforme incluse…) : ce qu'il ignore est gardé.
    if (n.lid && it.local_id !== undefined) {
      for (const c of Object.keys(ETAT_LOCAL)) if (c !== "lid" && it[c] === undefined) delete n[c];
      // Son affiche et ses infos aussi : pas d'image à recharger pour rien.
      for (const c of INFOS_TITRE) if (deja[c] !== undefined && c !== "alerte" && c !== "personnage") delete n[c];
    }
    Object.assign(deja, n);
    return deja;
  }
  TITRES.set(k, n);
  return n;
}
/* Titre de ma bibliothèque connu par son id local (journal, statistiques) :
   l'objet du registre s'il existe, sans écraser son état par des valeurs vides. */
function titreLocal(lid, infos = {}) {
  return TITRES.get("l" + lid) || retenir({ ...infos, id: lid });
}
const titreDe = (el) => {
  const c = el && el.closest("[data-k]");
  return c ? TITRES.get(c.dataset.k) || null : null;
};
const memeTitre = (a, b) => a === b || (a.lid && a.lid === b.lid)
  || (!!a.tmdb_id && a.tmdb_id === b.tmdb_id && a.type === b.type);

/* « Pas intéressé » : ces titres ne sont plus proposés. Le serveur les retire de
   ses réponses ; ici, ils disparaissent aussi de ce qui est déjà à l'écran (ou
   gardé en mémoire), sur l'accueil et dans Découvrir. */
const ECARTES = new Set(cacheGet("ecartes") || []);
const cleEcarte = (t) => `${t.type === "serie" ? "s" : "f"}${t.tmdb_id}`;
const estEcarte = (t) => !t.lid && ECARTES.has(cleEcarte(t));
function noterEcarte(t, on) {
  const k = cleEcarte(t);
  if (on) ECARTES.add(k); else ECARTES.delete(k);
  cacheSet("ecartes", [...ECARTES].slice(-300));
  majCartes(t);
  signaler("ecarte", { titre: t, on });
}

const libType = (t) => t.type === "serie" ? "Série" : "Film";
const noteTxt = (n) => n ? Number(n).toFixed(1).replace(".", ",") : "";
const aVenir = (iso) => !!iso && iso.slice(0, 10) > isoLocal();
const dejaVu = (t) => t.statut === "vu" || (t.type === "film" && t.nb_vues > 0);

/* Ligne d'info sous l'affiche (C2, C4) : épisode à voir, date de sortie… */
function legendeCarte(t) {
  if (t.type === "serie" && t.lid && t.total_ep) {
    if (t.rangement) {
      return { cls: "", txt: `${t.rangement === "abandon" ? "Abandonnée" : "De côté"} · ${t.vus_ep} / ${t.total_ep}` };
    }
    if (t.next_saison && (t.vus_ep > 0 || t.revoit)) {
      return { cls: "p", txt: (t.revoit ? "↻ " : "") + codeEp(t.next_saison, t.next_numero)
        + (t.revoit ? "" : ` · ${t.vus_ep} / ${t.total_ep}`) };
    }
    if (t.statut === "vu") {
      const pd = t.prochaine_diffusion;
      if (pd && pd.date) return { cls: "a", txt: `S${pd.saison} le ${fmtDate(pd.date, { court: true })}` };
      return { cls: "", txt: `Terminée · ${pluriel(t.total_ep, "épisode")}` };
    }
  }
  if (aVenir(t.date_sortie)) {
    return { cls: "a", txt: `Dès le ${fmtDate(t.date_sortie, { court: true })}` };
  }
  if (t.type === "film" && t.statut === "vu" && t.vu_le) {
    return { cls: "", txt: `Vu le ${fmtDate(t.vu_le, { court: true })}${t.nb_vues > 1 ? ` · ×${t.nb_vues}` : ""}` };
  }
  const bits = [libType(t), t.annee].filter(Boolean);
  if (t.note_tmdb) bits.push("★ " + noteTxt(t.note_tmdb));
  return { cls: "", txt: bits.join(" · ") };
}

function etiquetteStatut(t) {
  if (t.statut === "vu") return t.type === "serie" ? "série vue" : "vu";
  if (t.statut === "a_voir") return "à voir";
  if (t.rangement) return t.rangement === "abandon" ? "abandonnée" : "de côté";
  if (t.statut === "en_cours") return "en cours";
  return "";
}

/* Badges (C1) : coche « vu », marque-page « à voir », barre de
   progression, date pour ce qui n'est pas encore sorti. */
function badgesCarte(t, o = {}) {
  let h = "";
  if (o.cloche && t.type === "film" && aVenir(t.date_sortie)) {
    // « Bientôt au cinéma » (A5) : la date de sortie reste sur l'affiche.
    h += `<span class="po-b">${esc(fmtDate(t.date_sortie, { court: true, annee: false }))}</span>`;
  } else if (t.statut === "vu") {
    const fois = t.nb_vues > 1 ? t.nb_vues : 0;
    h += fois ? `<span class="po-b ok">${ic("check")}×${fois}</span>`
      : `<span class="po-b ok ic" title="Vu">${ic("check")}</span>`;
  } else if (t.statut === "a_voir") {
    h += `<span class="po-b acc ic" title="À voir plus tard">${ic("bookmarkon")}</span>`;
  } else if (!t.statut && aVenir(t.date_sortie)) {
    h += `<span class="po-b">${esc(fmtDate(t.date_sortie, { court: true, annee: false }))}</span>`;
  }
  if (t.favori) h += `<span class="po-b r ic coeur" title="Favori">${ic("heartfill")}</span>`;
  if (t.type === "serie" && t.total_ep && (t.vus_ep || t.statut === "vu")) {
    const pct = Math.min(100, Math.round((t.vus_ep || 0) / t.total_ep * 100));
    h += `<span class="po-pin${pct >= 100 ? " ok" : ""}"><i style="width:${pct}%"></i></span>`;
  }
  if (t.dispo && t.dispo.logo) {
    h += `<span class="po-plat" title="Inclus dans ${esc(t.dispo.nom)}"><img src="${posterSrc(t.dispo.logo)}" alt="" loading="lazy"></span>`;
  }
  return h;
}

/* Une affiche. o : options (cloche : alerte de sortie en un geste, A5). */
function htmlCarte(t, o = {}) {
  const lg = legendeCarte(t);
  const statut = etiquetteStatut(t);
  const aria = [t.titre, t.annee, libType(t).toLowerCase(), statut].filter(Boolean).join(", ");
  const img = t.affiche
    ? `<img src="${posterSrc(t.affiche)}" alt="" loading="lazy" decoding="async">`
    : `<div class="sans">${esc(t.titre)}</div>`;
  const cloche = o.cloche && t.type === "film"
    ? `<button type="button" class="po-cloche${t.alerte ? " on" : ""}" data-cloche aria-pressed="${t.alerte ? "true" : "false"}"
        aria-label="${t.alerte ? "Retirer l'alerte de sortie" : "M'alerter à la sortie"}">${ic(t.alerte ? "bellon" : "bell")}</button>` : "";
  return `<div class="po${estEcarte(t) ? " ecarte" : ""}" data-k="${cleDe(t)}"${o.cloche ? ' data-o="c"' : ""} tabindex="0" role="button" aria-label="${esc(aria)}">
    <div class="po-img">${img}${badgesCarte(t, o)}${cloche}
      <button type="button" class="po-more" data-more tabindex="-1" aria-label="Actions">${ic("dots", "s18")}</button>
      <span class="po-sel" aria-hidden="true">${ic("check", "s16")}</span></div>
    <div class="po-cap"><b>${esc(t.titre)}</b><span${lg.cls ? ` class="${lg.cls}"` : ""}>${esc(lg.txt)}</span></div>
  </div>`;
}
const htmlCartes = (items, o) => (items || []).map((it) => htmlCarte(retenir(it), o)).join("");

/* Ligne de la vue « liste » (B2) : mini-affiche, titre, info, statut. */
function htmlLigne(t) {
  const lg = legendeCarte(t);
  const statut = etiquetteStatut(t);
  const etat = statut ? `<span class="etat ${esc(t.rangement ? "" : t.statut)}">${t.statut === "vu" ? ic("check", "s16") : ""}${esc(statut)}</span>` : "";
  return `<div class="lt" data-k="${cleDe(t)}" tabindex="0" role="button" aria-label="${esc([t.titre, t.annee, statut].filter(Boolean).join(", "))}">
    <span class="po-sel" aria-hidden="true">${ic("check", "s16")}</span>
    <div class="mini">${t.affiche ? `<img src="${posterSrc(t.affiche)}" alt="" loading="lazy" decoding="async">` : ""}</div>
    <div class="tx"><b>${esc(t.titre)}${t.favori ? ` <span class="coeur-l" title="Favori">${ic("heartfill", "s16")}</span>` : ""}</b>
      <span${lg.cls ? ` class="${lg.cls}"` : ""}>${esc(lg.txt)}</span></div>
    ${etat}
  </div>`;
}

/* Redessine sur place toutes les affiches (et lignes) d'un même titre. */
function majCartes(t) {
  const copier = (e) => {
    if (e === t) return;
    for (const c of Object.keys(ETAT_LOCAL)) e[c] = t[c];
    if (t.alerte !== undefined) e.alerte = t.alerte;
  };
  // Le même titre peut être connu sous deux clés (« t… » trouvé sur TMDB
  // avant d'être ajouté, « l… » dans ma bibliothèque) : même état pour les deux.
  for (const k of [t.lid && "l" + t.lid, t.tmdb_id && cleDe({ ...t, lid: null })]) {
    if (!k) continue;
    const e = TITRES.get(k);
    if (!e) TITRES.set(k, t);
    else if (memeTitre(e, t)) copier(e);
  }
  for (const el of $$(".po[data-k], .lt[data-k]")) {
    const e = TITRES.get(el.dataset.k);
    if (!e || !memeTitre(e, t)) continue;
    copier(e);
    const choisi = el.classList.contains("choisi");
    majElement(el, el.classList.contains("lt") ? htmlLigne(e) : htmlCarte(e, { cloche: el.dataset.o === "c" }));
    if (choisi) el.classList.add("choisi");
  }
}

/* Pose sur un titre l'état renvoyé par le serveur : sa carte complète, ou null
   s'il n'est plus dans la bibliothèque. */
function poserEtat(t, titre) {
  if (!titre) { Object.assign(t, ETAT_LOCAL); return; }
  const n = normTitre(titre);
  for (const c of Object.keys(ETAT_LOCAL)) t[c] = n[c];
  // Ajouté depuis TMDB : ses infos sont complétées, l'affiche montrée reste.
  for (const c of INFOS_TITRE) {
    if (n[c] !== undefined && (t[c] === undefined || t[c] === null || c === "genres")) t[c] = n[c];
  }
}

/* Met à jour un titre après un marquage ou un « Annuler », redessine ses
   affiches et prévient les pages concernées. L'état vient de la réponse de
   l'action (etat = {titre, …}) ; sans lui, il est relu sur le serveur. */
async function actualiserTitre(t, { signal = true, etat = null, par = null } = {}) {
  const lid = t.lid;
  const rang = () => [t.lid, t.statut, t.favori].join();
  const avant = rang();
  if (etat) poserEtat(t, etat.titre);
  else if (t.lid) {
    try {
      poserEtat(t, (await api(`/api/library/${t.lid}`)).titre);
    } catch (e) {
      if (!/introuvable/i.test(e.message)) throw e;
      poserEtat(t, null);       // retiré de la bibliothèque
    }
  }
  majCartes(t);
  if (signal) {
    signaler("titre", {
      titre: t, lid: t.lid || lid, tmdb_id: t.tmdb_id, type: t.type, retire: !t.lid, etat, par,
      // Statut, cœur ou présence changés, pas seulement un épisode de plus :
      // les listes et leurs nombres sont à revoir.
      classement: rang() !== avant,
    });
  }
  return t;
}

/* Une personne (casting d'une fiche, recherche d'acteurs) : sa page s'ouvre
   au toucher, où qu'elle soit affichée. */
const htmlPersonne = (p, role = "") => `<button type="button" class="pers" data-pers="${Number(p.id) || 0}">
    <span class="ph">${p.photo ? `<img src="${posterSrc(p.photo)}" alt="" loading="lazy">` : esc((p.nom || "?")[0])}</span>
    <b>${esc(p.nom)}</b>${role ? `<span>${esc(role)}</span>` : ""}</button>`;
document.addEventListener("click", (e) => {
  const p = e.target.closest("[data-pers]");
  if (!p || e.defaultPrevented || !Number(p.dataset.pers)) return;
  e.preventDefault();
  ouvrirPersonne(Number(p.dataset.pers), { reste: "reste" in p.dataset });
});

/* ------------------------------------------------------------ squelettes */
const SK_CARTE = `<div class="po" aria-hidden="true"><div class="sk po-sk"></div>
  <div class="sk-cap"><div class="sk ln"></div><div class="sk ln"></div></div></div>`;
const squeletteGrille = (n = 12) => SK_CARTE.repeat(n);
const squeletteRangees = (n = 3) => Array.from({ length: n }, () =>
  `<div aria-hidden="true"><div class="sk ln t"></div><div class="rangee"><div class="bande">${SK_CARTE.repeat(8)}</div></div></div>`).join("");
const squeletteLignes = (n = 5) => `<div aria-hidden="true">${'<div class="sk sk-l"></div>'.repeat(n)}</div>`;

function videHtml(icone, titre, texte = "", action = "") {
  return `<div class="vide">${ic(icone)}<b>${esc(titre)}</b>${texte ? `<span>${esc(texte)}</span>` : ""}${action}</div>`;
}
const erreurHtml = (e) => videHtml("alert", "Impossible d'afficher cette partie", e && e.message ? e.message : String(e || ""));

/* -------------------------------------------- rangées qui défilent (A1) */
function htmlRangee(titre, items, { cle = "", cloche = false, lien = "" } = {}) {
  return `<section class="rang"${cle ? ` data-cle="${esc(cle)}"` : ""}>
    <div class="sec-h"><h2 class="sec-t">${esc(titre)}</h2>${lien}</div>
    <div class="rangee">
      <button type="button" class="fl g cache" data-fl="-1" data-fige aria-label="Précédents" tabindex="-1">${ic("chevl")}</button>
      <div class="bande">${htmlCartes(items, { cloche })}</div>
      <button type="button" class="fl d" data-fl="1" data-fige aria-label="Suivants" tabindex="-1">${ic("chev")}</button>
    </div></section>`;
}
/* Flèches (à la souris seulement) : masquées en butée. Tout est mesuré avant
   d'être changé : la page est mise en forme une fois, pas une fois par rangée. */
function majFleches(bandes) {
  if (!pointeurFin()) return;
  const mesures = bandes.map((b) => [b.closest(".rangee"), b.scrollLeft, b.scrollWidth - b.clientWidth]);
  for (const [r, x, max] of mesures) {
    r?.querySelector(".fl.g")?.classList.toggle("cache", x <= 2);
    r?.querySelector(".fl.d")?.classList.toggle("cache", x >= max - 2);
  }
}
const majToutesFleches = (racine = document) => majFleches($$(".rangee .bande", racine));

document.addEventListener("click", (e) => {
  const fl = e.target.closest(".rangee .fl");
  if (!fl) return;
  const bande = fl.parentElement.querySelector(".bande");
  bande.scrollBy({ left: Number(fl.dataset.fl) * bande.clientWidth * 0.85, behavior: "smooth" });
});
document.addEventListener("scroll", plusTard((e) => {
  if (e.target && e.target.classList && e.target.classList.contains("bande")) majFleches([e.target]);
}, 80), { capture: true, passive: true });
/* Molette verticale → défilement horizontal d'une rangée, tant qu'elle peut
   avancer dans ce sens ; en butée, la page défile normalement. */
document.addEventListener("wheel", (e) => {
  const b = e.target.closest && e.target.closest(".bande");
  if (!b || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
  const max = b.scrollWidth - b.clientWidth;
  if ((e.deltaY > 0 && b.scrollLeft >= max - 1) || (e.deltaY < 0 && b.scrollLeft <= 0)) return;
  b.scrollLeft += e.deltaY;
  e.preventDefault();
}, { passive: false });
addEventListener("resize", plusTard(() => majToutesFleches(), 150));

/* ---------------------------------------------------- ma bibliothèque */
/* Tous mes titres, chargés une fois puis gardés : filtres instantanés de la
   Bibliothèque (B1, B5), palette « Chercher un titre » (N3), nombre de titres de la barre.
   Un marquage la met à jour sur place ; un import la rend « périmée » : elle se
   recharge à la prochaine lecture. */
const MaBiblio = {
  titres: null,
  _p: null,
  _perimee: false,
  _sig: null,
  charger({ forcer = false } = {}) {
    if (this._p && !forcer && !this._perimee) return this._p;
    this._perimee = false;
    // La dernière connue de l'appareil se montre tout de suite. Le serveur la
    // confirme en une ligne (« pareil »), ou envoie la nouvelle.
    const garde = this.titres ? null : cacheGet("biblio");
    if (garde && Array.isArray(garde.titres)) {
      this._sig = garde.sig;
      this.titres = garde.titres.map((it) => TITRES.get(cleDe(normTitre(it))) || retenir(it));
      majPastilleBiblio();
    }
    const p = api(`/api/library?tri=ajout${this._sig ? `&si=${this._sig}` : ""}`).then(({ titres, sig, pareil }) => {
      if (this._p !== p) return this.titres;          // une lecture plus récente a pris la main
      if (!pareil) cacheSet("biblio", { sig, titres });
      this._sig = sig;
      if (pareil) titres = garde && garde.titres;     // sans copie sous la main : l'écran est déjà à jour
      if (!titres) return this.titres;
      this.titres = titres.map(retenir);
      // Les affiches venues de TMDB (accueil en cache…) prennent le même état.
      for (const t of this.titres) {
        const e = t.tmdb_id && TITRES.get(cleDe({ ...t, lid: null }));
        if (e && e !== t) for (const c of Object.keys(ETAT_LOCAL)) e[c] = t[c];
      }
      majPastilleBiblio();
      signaler("biblio");
      return this.titres;
    });
    this._p = p;
    p.catch(() => { if (this._p === p) this._p = null; });
    return p;
  },
  perimer() { this._perimee = true; },
  /* Un titre ajouté, retiré ou marqué ailleurs : la liste suit, sans relecture. */
  suivre(t) {
    if (!this.titres) { if (this._p) this._perimee = true; return; }   // lecture en route, peut-être déjà dépassée
    const i = this.titres.findIndex((x) => memeTitre(x, t));
    if (t.lid && i < 0) this.titres.unshift(t);
    else if (!t.lid && i >= 0) this.titres.splice(i, 1);
    else return;
    majPastilleBiblio();
  },
};
document.addEventListener("ct:titre", (e) => {
  const d = e.detail || {};
  if (d.titres) d.titres.forEach((t) => MaBiblio.suivre(t));     // action groupée
  else if (d.titre) MaBiblio.suivre(d.titre);
  else MaBiblio.perimer();
});

/* Le nombre de titres à côté de « Bibliothèque », dans la barre commune du hub :
   sur ordinateur seulement (Noë ne le veut pas sur l'onglet du téléphone). */
function majPastilleBiblio() {
  const n = MaBiblio.titres ? MaBiblio.titres.length : 0;
  window.Commun?.pastille?.("bibliotheque", ecranOrdi() ? n : 0);
}
matchMedia("(min-width: 1000px)").addEventListener?.("change", majPastilleBiblio);
