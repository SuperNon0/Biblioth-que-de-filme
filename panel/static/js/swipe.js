/* =========================================================================
   Ciné — Swipe : un titre à la fois, plein écran, à trier d'un geste.
   D'un côté « J'aime » (le titre rejoint « À voir plus tard »), de l'autre
   « Passer » (il ne revient pas avant trois mois), vers le haut toute la
   fiche. Toucher l'affiche : « Déjà vu » pour un film, la liste des épisodes
   à cocher pour une série. Le sens se règle dans le menu ⋯ (PREFS.swipe_sens :
   le côté de « J'aime »). Les mêmes actions existent en boutons et au clavier.
   Les titres viennent de /api/swipe : ni dans ma bibliothèque, ni refusés.

   Dans ma bibliothèque (source « bib ») : mes titres déjà sortis, jamais vus,
   déjà vus ou les deux, avec les filtres de la page Bibliothèque, pour choisir
   quoi regarder. « Ce soir » garde le titre dans une petite sélection (sur
   l'appareil, 12 heures) ; « Passer » ne change rien.
   ========================================================================= */
"use strict";

const SWIPE_RESERVE = 6;         // en dessous, un autre paquet est demandé
const SWIPE_PAR_TYPE = [["tout", "Tout"], ["film", "Films"], ["serie", "Séries"]];
const SWIPE_PAR_VU = [["tout", "Tout"], ["jamais", "Jamais vus"], ["deja", "Déjà vus"]];
const reglagesSwipe = () => ({ type: "tout", mes: false, ...(cacheGet("swipe") || {}) });
const aimeAGauche = () => PREFS.swipe_sens !== "droite";
const mouvementReduit = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

BULLES.swipe = {
  t: "Swipe",
  get d() {
    const [oui, non] = aimeAGauche() ? ["gauche", "droite"] : ["droite", "gauche"];
    if (swipeOuvert && swipeOuvert.bib) {
      return `Tes titres déjà sortis, un par un. Glisse l'affiche vers la ${oui} : tu la gardes pour ce soir. Vers la ${non} : au suivant, rien ne change. Vers le haut : toute sa fiche.\n`
        + "Touche l'affiche : « Déjà vu » pour un film, les épisodes pour une série. Une série commencée est dans « Tout ». À la fin, tu retrouves ce que tu as gardé.";
    }
    return `Glisse l'affiche vers la ${oui} : le titre va dans « À voir plus tard ». Vers la ${non} : au suivant, il ne revient pas avant trois mois. Vers le haut : toute sa fiche.\n`
      + "Touche l'affiche : « Déjà vu » pour un film, les épisodes à cocher pour une série. Le menu ⋯ inverse le sens.";
  },
};

/* Les titres gardés « pour ce soir » : une sélection de passage, oubliée au bout
   de 12 heures. Rien n'est écrit dans la bibliothèque. */
const Soir = {
  _titres: null,
  get titres() {
    if (!this._titres) {
      if (!MaBiblio.titres) return [];            // ma bibliothèque n'est pas encore là
      const s = cacheGet("soir");
      this._titres = s && Date.now() - s.t < 12 * 3600e3 ? s.lids.map((l) => TITRES.get("l" + l)).filter(Boolean) : [];
    }
    return this._titres.filter((t) => t.lid);
  },
  poser(titres) {
    this._titres = titres;
    cacheSet("soir", { t: Date.now(), lids: titres.map((t) => t.lid).filter(Boolean) });
  },
  ajouter(t) { this.poser([...this.titres.filter((x) => x !== t), t]); },
  oter(t) { this.poser(this.titres.filter((x) => x !== t)); },
};

function melanger(l) {
  for (let i = l.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [l[i], l[j]] = [l[j], l[i]];
  }
  return l;
}

let swipeOuvert = null;
/* source : « catalogue » (des titres à découvrir) ou « bib » (les miens).
   parmi : seulement ces titres-là (un autre tour de la sélection). */
function ouvrirSwipe({ type = null, source = "catalogue", parmi = null } = {}) {
  if (swipeOuvert) return swipeOuvert;
  const bib = source === "bib";
  // Les puces de la page l'emportent (Films, Vus…), sinon le dernier choix fait ici.
  const R = !bib ? reglagesSwipe() : parmi ? { type: "tout", vu: "tout", mes: false, libre: true }
    : { type: "tout", vu: "jamais", mes: false, ...(cacheGet("swipe-bib") || {}), ...choixSwipeBib(), libre: false };
  if (type) R.type = type;
  const el = document.createElement("div");
  el.className = "swipe";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  el.setAttribute("aria-label", "Swipe");
  el.tabIndex = -1;
  /* file : titres à venir (le premier est à l'écran) ; faits : ce que « Revenir »
     sait défaire ; vus : titres déjà montrés pendant cette partie. */
  const S = { file: [], faits: [], vus: new Set(), infos: new Map(), aimes: 0, req: 0, demande: null,
    fini: false, ferme: false, erreur: null, sansPlateformes: false, total: 0, base: 0 };
  const avant = document.activeElement, page = Nav.page;
  el.innerHTML = `<div class="sw-tete"><div class="sw-haut">
      <button type="button" class="ib" data-sw="fermer" aria-label="Fermer Swipe">${ic("x")}</button>
      <div class="seg" role="group" aria-label="Type de titres">${SWIPE_PAR_TYPE.map(([k, nom]) => `<button type="button" data-sw-type="${k}">${nom}</button>`).join("")}</div>
      <button type="button" class="q" data-q="swipe" aria-label="Comment ça marche">?</button>
      <button type="button" class="ib" data-sw="menu" aria-label="Réglages de Swipe">${ic("dots")}</button>
    </div>${bib ? `<div class="sw-haut sw-vus">${parmi ? "" : `<div class="seg" role="group" aria-label="Déjà vus ou non">${SWIPE_PAR_VU.map(([k, nom]) => `<button type="button" data-sw-vu="${k}">${nom}</button>`).join("")}</div>`}<div class="sw-quoi"></div></div>
      <div class="sw-filtre" hidden></div>` : ""}</div>
    <div class="sw-scene"><div class="sw-pile"></div><div class="sw-vol" aria-hidden="true"></div></div>
    <div class="sw-act" role="toolbar" aria-label="Que faire de ce titre"></div>
    <p class="lu" aria-live="polite" data-sw-dit></p>`;
  document.body.append(el);
  const pile = $(".sw-pile", el), vol = $(".sw-vol", el), actions = $(".sw-act", el);

  const retirer = () => {
    if (S.ferme) return;
    S.ferme = true;
    swipeOuvert = null;
    document.removeEventListener("keydown", clavier, true);
    document.removeEventListener("ct:titre", suivre);
    document.removeEventListener("ct:ecarte", suivre);
    el.classList.add("sort");
    setTimeout(() => el.remove(), 210);
    if (avant && avant.focus && document.contains(avant)) avant.focus({ preventScroll: true });
    if (bib) {
      if (parmi && !Soir.titres.length) Soir.poser(parmi);        // aucun gardé : la sélection d'avant reste
      // Ce qui vient d'être gardé se montre tout de suite, sauf si on est parti ailleurs.
      if (S.aimes) setTimeout(() => { if (Nav.page === page && !Couches.ouvertes && !swipeOuvert) ouvrirSoir(); }, 260);
      return;
    }
    if (S.aimes) {
      toast(S.aimes > 1 ? `${S.aimes} titres ajoutés à « À voir plus tard »` : "1 titre ajouté à « À voir plus tard »",
        { action: { texte: "Voir", faire: () => Nav.lien("bibliotheque", "a_voir") }, duree: 4500 });
    }
  };
  const couche = Couches.ouvrir(retirer, { el });
  const fermer = () => Couches.fermer(couche);
  const auDessus = () => Couches.pile[Couches.pile.length - 1] === couche;
  const dire = (txt) => { $("[data-sw-dit]", el).textContent = txt; };
  const cle = (t) => (t.tmdb_id ? `${t.type}${t.tmdb_id}` : `l${t.lid}`);     // sans tmdb_id : ajouté à la main
  // Un tour de la sélection montre tout ce qui y est ; un titre marqué vu en chemin s'en va.
  const vusAvant = new Set((parmi || []).filter((t) => t.statut === "vu"));
  S.convient = parmi ? (t) => t.statut !== "vu" || vusAvant.has(t) : bib ? filtreSwipeBib(R) : null;
  const estTrie = (t) => (bib ? !t.lid || !S.convient(t) : !!t.lid || estEcarte(t));

  /* ------------------------------------------------------- les titres */
  /* Ma bibliothèque : tout est déjà dans la page, rien à demander au serveur. */
  async function remplirBib() {
    const my = S.req;
    try {
      const tous = parmi || await MaBiblio.charger();
      if (S.ferme || my !== S.req) return;
      const gardes = new Set(Soir.titres);
      const base = tous.filter((t) => t.lid && S.convient(t) && (!R.mes || platsDe(t).length) && (R.type === "tout" || t.type === R.type));
      const l = base.filter((t) => !gardes.has(t));
      Object.assign(S, { file: melanger(l), total: l.length, base: base.length, fini: true, erreur: null });
    } catch (e) {
      if (S.ferme || my !== S.req) return;
      S.erreur = e;
    }
    rendre();
  }
  async function remplir() {
    if (bib) return S.fini ? null : remplirBib();
    if (S.demande || S.fini) return S.demande;
    const my = S.req;
    S.demande = (async () => {
      try {
        const d = await api(`/api/swipe?type=${R.type}${R.mes ? "&mes=1" : ""}`);
        if (S.ferme || my !== S.req) return;
        S.sansPlateformes = !!d.sans_plateformes;
        const neufs = (d.results || []).map(retenir).filter((t) => !t.lid && !estEcarte(t) && !S.vus.has(cle(t)));
        neufs.forEach((t) => S.vus.add(cle(t)));
        S.file.push(...neufs);
        S.fini = !neufs.length;          // plus rien de neuf : on ne redemande pas en boucle
        S.erreur = null;
      } catch (e) {
        if (S.ferme || my !== S.req) return;
        S.erreur = e;
      } finally {
        if (my === S.req) S.demande = null;
      }
      if (!S.ferme && my === S.req && !dessus()) rendre();
      else if (!S.ferme && my === S.req) preparer();
    })();
    return S.demande;
  }
  function recommencer(choix) {
    if (choix) Object.assign(R, choix);
    S.req++;
    if (bib && !parmi) S.convient = filtreSwipeBib(R);
    Object.assign(S, { file: [], faits: [], demande: null, fini: false, erreur: null, sansPlateformes: false });
    S.vus.clear();
    sauver(choix);
    rendre();
    remplir();
  }
  // Ma bibliothèque : seul le choix fait ici est retenu, pas celui venu des puces de la page.
  const sauver = (choix) => {
    if (!bib) cacheSet("swipe", { type: R.type, mes: R.mes });
    else if (!parmi && choix) cacheSet("swipe-bib", { ...(cacheGet("swipe-bib") || {}), ...choix });
  };

  /* Genres, durée et plateformes des prochaines cartes, affiches comprises. */
  function preparer() {
    for (const t of S.file.slice(0, 3)) {
      if (S.infos.has(cle(t))) continue;
      S.infos.set(cle(t), null);
      if (t.affiche) new Image().src = t.affiche;
      if (bib) continue;               // genres, durée, plateforme : déjà connus
      api(`/api/preview?tmdb_id=${t.tmdb_id}&type=${t.type}`).then((d) => {
        S.infos.set(cle(t), { genres: d.genres || [], duree: d.duree, saisons: d.nb_saisons, plats: plateformesTriees(d.plateformes) });
        const c = $(`.sw-carte[data-cle="${cle(t)}"] .sw-info`, pile);
        if (c && !S.ferme) majHtml(c, htmlInfo(t));
      }).catch(() => S.infos.delete(cle(t)));
    }
  }

  /* --------------------------------------------------------- dessin */
  function htmlInfo(t) {
    const x = bib ? { genres: t.genres || [], duree: t.duree, saisons: t.nb_saisons, plats: t.dispo ? [{ ...t.dispo, inclus: true }] : [] }
      : S.infos.get(cle(t));
    const kick = [libType(t), t.annee, ...(x ? x.genres.slice(0, 2) : [])].filter(Boolean).map(esc).join(" · ");
    const mt = [];
    if (t.note_tmdb) mt.push(`<span class="note">${ic("staron", "s16")}${noteTxt(t.note_tmdb)}</span>`);
    if (x && t.type === "film" && x.duree) mt.push(`<span>${fmtDuree(x.duree)}</span>`);
    if (x && t.type === "serie" && x.saisons) mt.push(`<span>${pluriel(x.saisons, "saison")}</span>`);
    if (bib && t.type === "serie" && t.vus_ep) mt.push(`<span>${t.vus_ep} / ${t.total_ep} vus</span>`);
    if (bib && t.type === "film" && t.statut === "vu") mt.push(`<span>${etiquetteStatut(t).txt || "Vu"}</span>`);
    const plats = x ? x.plats.slice(0, 4) : [];
    if (plats.length) {
      mt.push(`<span class="pl">${plats.map((p) => `<img src="${posterSrc(p.logo)}" alt="${esc(p.nom)}" title="${esc(p.nom)}${p.inclus ? " · inclus" : ""}">`).join("")}${plats.some((p) => p.inclus) ? "Inclus" : ""}</span>`);
    }
    return `<div class="k">${kick}</div><h2>${esc(t.titre)}</h2><div class="mt">${mt.join("")}</div>`;
  }
  const htmlCarteSwipe = (t, i) => `<div class="sw-carte${i ? " dessous" : ""}" data-cle="${cle(t)}"${i ? ' aria-hidden="true"' : ` tabindex="0" role="button" aria-label="${esc([t.titre, libType(t).toLowerCase(), t.annee].filter(Boolean).join(", "))}. ${t.type === "serie" ? "Cocher les épisodes déjà vus" : t.statut === "vu" ? "Plus d'actions" : "Déjà vu ?"}"`}>
      ${t.affiche ? `<img class="af" src="${posterSrc(t.affiche)}" alt="" draggable="false">` : ""}
      <div class="sw-info">${htmlInfo(t)}</div>
      <span class="sw-tampon" data-t="aimer">${bib ? `${ic("play", "s18")}Ce soir` : `${ic("bookmarkon", "s18")}À voir`}</span>
      <span class="sw-tampon non" data-t="passer">${ic("x", "s18")}Passer</span>
      <span class="sw-tampon non" data-t="fiche">${ic("chevu", "s18")}La fiche</span></div>`;

  function rendre() {
    $$("[data-sw-type], [data-sw-vu]", el).forEach((b) => {
      const on = b.dataset.swType ? b.dataset.swType === R.type : b.dataset.swVu === R.vu;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    el.classList.toggle("aime-g", aimeAGauche());
    const cartes = S.file.slice(0, 2);
    let html;
    if (cartes.length) html = cartes.map(htmlCarteSwipe).reverse().join("");
    else if (S.erreur) html = videHtml("alert", "Impossible de charger des titres", S.erreur.message, `<button type="button" class="btn sm" data-sw="encore">${ic("refresh", "s18")}Réessayer</button>`);
    else if (S.sansPlateformes) {
      html = videHtml("tv", "Aucune plateforme indiquée", "Indique tes abonnements de streaming, ou cherche partout.",
        `<div class="ligne">${SUPER_ADMIN ? `<a class="btn sm" href="#parametres/plateformes">${ic("tv", "s18")}Mes plateformes</a>` : ""}<button type="button" class="btn sm" data-sw="partout">Chercher partout</button></div>`);
    } else if (S.fini && bib) html = htmlFinBib();
    else if (S.fini) {
      html = videHtml("checks", "Plus rien à trier pour l'instant", "Tu as fait le tour de ce tirage. Un autre peut en trouver de nouveaux.",
        `<button type="button" class="btn sm" data-sw="encore">${ic("refresh", "s18")}Un autre tirage</button>`);
    } else html = `<div class="sw-carte sk" data-cle="sk" aria-hidden="true"></div>`;
    majHtml(pile, html);
    rendreActions();
    if (bib) rendreQuoi();
    preparer();
  }
  /* Ma bibliothèque : combien de titres il reste, ou ce qui est gardé ; et les
     filtres de la page, s'il y en a, avec de quoi les retirer. */
  function rendreQuoi() {
    const n = Soir.titres.length, filtre = parmi || R.libre ? "" : nomSwipeBib();
    majHtml($(".sw-quoi", el), `${parmi ? `<b data-cle="tour">Ma sélection</b>` : ""}${n ? `<button type="button" data-cle="soir" data-sw="soir" aria-label="${pluriel(n, "titre gardé", "titres gardés")} pour ce soir">${pluriel(n, "gardé")}${ic("chev", "s16")}</button>`
      : `<span data-cle="reste">${S.file.length ? pluriel(S.file.length, "titre") : ""}</span>`}`);
    const f = $(".sw-filtre", el);
    f.hidden = !filtre;
    majHtml(f, filtre ? `<span data-cle="f">${ic("filter", "s16")}${esc(filtre)}</span><button type="button" data-cle="x" data-sw="libre">Retirer</button>` : "");
  }
  function htmlFinBib() {
    const n = Soir.titres.length;
    const encore = `<button type="button" class="btn sm" data-sw="encore">${ic("refresh", "s18")}Recommencer</button>`;
    if (n && S.base) {
      return videHtml("play", "Tu as fait le tour", n > 1 ? `${n} titres t'attendent pour ce soir.` : "Un titre t'attend pour ce soir.",
        `<div class="ligne"><button type="button" class="btn sm pri" data-sw="soir">Voir ma sélection</button>${S.total ? encore : ""}</div>`);
    }
    if (S.total) return videHtml("checks", "Tu as fait le tour", "Aucun titre gardé cette fois.", encore);
    if (nomSwipeBib() && !R.libre) {
      return videHtml("filter", "Aucun titre avec ces filtres", "Swipe suit les filtres de ta Bibliothèque.",
        `<button type="button" class="btn sm" data-sw="libre">Retirer les filtres</button>`);
    }
    if (R.vu !== "tout" || R.type !== "tout") {
      return videHtml("search", "Aucun titre ici", "Essaie avec « Tout ».", `<button type="button" class="btn sm" data-sw="toutbib">Tout montrer</button>`);
    }
    return videHtml("bookmark", "Rien à regarder ici", "Ajoute des titres « À voir plus tard » : ils passeront ici un par un.",
      `<button type="button" class="btn sm" data-sw="catalogue">${ic("swipe", "s18")}Découvrir des titres</button>`);
  }
  function rendreActions() {
    const actif = !!S.file.length, t = S.file[0];
    // Dans ma bibliothèque, ce bouton dit ce que toucher l'affiche va ouvrir.
    const [icVu, nomVu] = !bib || !t ? ["check", "Déjà vu"] : t.type === "serie" ? ["list", "Épisodes"] : t.statut === "vu" ? ["dots", "Plus"] : ["check", "Déjà vu"];
    const bts = [
      bib ? ["aimer", "play", "Ce soir", "grand oui"] : ["aimer", "bookmark", "À voir", "grand oui"], ["revenir", "undo", "Revenir", ""], ["fiche", "info", "Fiche", ""],
      ["vu", icVu, nomVu, ""], ["passer", "x", "Passer", "grand"],
    ];
    if (!aimeAGauche()) bts.reverse();
    // La petite flèche rappelle le geste qui fait la même chose.
    const [g, d] = aimeAGauche() ? ["aimer", "passer"] : ["passer", "aimer"];
    majHtml(actions, bts.map(([a, i, nom, cls]) => `<button type="button" class="${cls}" data-cle="${a}" data-sw="${a}"${(a === "revenir" ? S.faits.length : actif) ? "" : " disabled"}><span class="rond">${ic(i)}</span>
        <span class="n">${a === g ? ic("chevl") : a === "fiche" ? ic("chevu") : ""}${nom}${a === d ? ic("chev") : ""}</span></button>`).join(""));
  }

  /* ---------------------------------------------------------- gestes */
  const dessus = () => $(".sw-carte:not(.dessous):not(.sk)", pile);
  const poser = (c, x, y, anime) => {
    c.style.transition = anime ? "" : "none";
    c.style.transform = x || y ? `translate3d(${x}px, ${y}px, 0)${mouvementReduit() ? "" : ` rotate(${(x / 22).toFixed(2)}deg)`}` : "";
  };
  const seuilX = (c) => Math.min(110, c.offsetWidth * 0.26);
  const versOu = (x, y, sx) => (y < -80 && -y > Math.abs(x) * 1.1 ? "fiche" : Math.abs(x) >= sx ? ((x < 0) === aimeAGauche() ? "aimer" : "passer") : null);
  const montrerTampon = (c, x, y) => {
    const haut = y < 0 && -y > Math.abs(x) * 1.1;
    const cote = (x < 0) === aimeAGauche() ? "aimer" : "passer";
    for (const s of $$(".sw-tampon", c)) {
      const force = s.dataset.t === "fiche" ? (haut ? -y / 80 : 0) : !haut && s.dataset.t === cote ? Math.abs(x) / seuilX(c) : 0;
      s.style.opacity = Math.max(0, Math.min(1, force)).toFixed(2);
    }
  };
  let g = null;                  // geste en cours : {c, id, x0, y0, x, y, t}
  pile.addEventListener("pointerdown", (e) => {
    const c = e.target.closest(".sw-carte");
    if (g || e.button !== 0 || !c || c !== dessus()) return;
    g = { c, id: e.pointerId, x0: e.clientX, y0: e.clientY, x: 0, y: 0, t: e.timeStamp, bouge: false, sx: seuilX(c) };
    try { c.setPointerCapture(e.pointerId); } catch (_) { /* pointeur déjà levé */ }
  });
  pile.addEventListener("pointermove", (e) => {
    if (!g || e.pointerId !== g.id) return;
    g.x = e.clientX - g.x0;
    g.y = e.clientY - g.y0;
    if (!g.bouge && Math.hypot(g.x, g.y) < 8) return;
    g.bouge = true;
    // Vers le bas, rien à faire : l'affiche résiste.
    poser(g.c, g.x, g.y > 0 ? g.y * 0.25 : g.y, false);
    montrerTampon(g.c, g.x, g.y);
  });
  const lacher = (e) => {
    if (!g || e.pointerId !== g.id) return;
    const { c, x, y, bouge, t, sx } = g;
    g = null;
    const duree = Math.max(1, e.timeStamp - t);
    if (e.type === "pointercancel") { poser(c, 0, 0, true); montrerTampon(c, 0, 0); return; }
    if (!bouge) { if (duree < 600) toucher(); return; }
    // Un petit geste vif compte autant qu'un long geste.
    const vif = duree < 260 && (Math.abs(x) > 40 || y < -45);
    const ou = versOu(x, y, sx) || (vif ? versOu(x * 3, y * 3, sx) : null);
    if (ou === "aimer" || ou === "passer") trier(ou, x < 0 ? -1 : 1, y);
    else { poser(c, 0, 0, true); montrerTampon(c, 0, 0); if (ou === "fiche") voirFiche(); }
  };
  pile.addEventListener("pointerup", lacher);
  pile.addEventListener("pointercancel", lacher);
  pile.addEventListener("dragstart", (e) => e.preventDefault());

  /* --------------------------------------------------------- actions */
  /* La carte s'en va tout de suite ; la demande part derrière. Si elle échoue,
     le titre revient et le message le dit. */
  function suivante(sens, y = 0) {
    const c = dessus();
    const avecFocus = !!c && c.contains(document.activeElement);
    S.file.shift();
    if (c) {
      // Elle s'envole dans son propre calque : la pile dessous peut être redessinée.
      vol.append(c);
      void c.offsetWidth;
      if (sens && !mouvementReduit()) poser(c, sens * (innerWidth * 0.6 + c.offsetWidth), y * 1.5, true);
      else c.style.opacity = "0";
      setTimeout(() => c.remove(), 320);
    }
    rendre();
    if (S.file.length < SWIPE_RESERVE) remplir();
    if (avecFocus) (dessus() || el).focus({ preventScroll: true });
  }
  function trier(quoi, sens, y = 0) {
    const t = S.file[0];
    if (!t) return;
    const fait = { t, quoi, sens };
    vibrer(quoi === "aimer" ? 14 : 6);
    if (bib) {
      // Rien n'est écrit dans la bibliothèque : garder, c'est pour cette sélection.
      if (quoi === "aimer") { S.aimes++; Soir.ajouter(t); }
      dire(quoi === "aimer" ? `${t.titre} : gardé pour ce soir` : `${t.titre} : passé`);
      S.faits.push(fait);
      suivante(sens, y);
      return;
    }
    if (quoi === "passer") {
      fait.envoi = api("/api/ecartes", { method: "POST", body: { ...corpsEcarte(t), raison: "passe" } });
      dire(`${t.titre} : passé`);
    } else {
      S.aimes++;
      fait.envoi = ajouterTitre(t, "a_voir").then((r) => { t.lid = r.id; return actualiserTitre(t, { etat: r.etat }); });
      dire(`${t.titre} ajouté à « À voir plus tard »`);
    }
    fait.envoi.catch((e) => {
      if (S.faits.includes(fait)) S.faits.splice(S.faits.indexOf(fait), 1);
      if (quoi === "aimer") S.aimes--;
      toastErr(e);
      if (!S.ferme) { S.file.splice(1, 0, t); rendre(); }
    });
    S.faits.push(fait);
    suivante(sens, y);
  }
  const sensDe = (quoi) => (quoi === "aimer") === aimeAGauche() ? -1 : 1;

  /* « Revenir » : la dernière carte triée est remise, et ce qu'elle a changé défait. */
  async function revenir() {
    const f = S.faits.pop();
    if (!f) return;
    rendreActions();
    try { await f.envoi; } catch (_) { return; }      // refusée par le serveur : la carte est déjà revenue
    try {
      if (bib) {
        if (f.quoi === "aimer") { S.aimes--; Soir.oter(f.t); }
        if (f.jeton) await defaire(f.jeton, f.t, f.lid);
      } else if (f.quoi === "passer") await api("/api/ecartes/remettre", { method: "POST", body: corpsEcarte(f.t) });
      else {
        await api(`/api/library/${f.t.lid}`, { method: "DELETE" });
        await actualiserTitre(f.t, { etat: { titre: null } });
        if (f.quoi === "aimer") S.aimes--;
      }
    } catch (e) { toastErr(e); return; }
    if (S.ferme) return;
    S.file.unshift(f.t);
    rendre();
    const c = dessus();
    if (c && f.sens && !mouvementReduit()) {
      poser(c, f.sens * innerWidth, 0, false);
      void c.offsetWidth;
      poser(c, 0, 0, true);
    }
    dire(`${f.t.titre} est revenu`);
  }

  /* Toucher l'affiche : « Déjà vu » pour un film, ses épisodes pour une série. */
  function toucher() {
    const t = S.file[0];
    if (!t) return;
    // Une série déjà commencée se coche à la date du jour, comme dans sa fiche.
    if (t.type === "serie") { voirFiche({ onglet: "episodes", dejaVu: !bib || t.statut === "a_voir" }); return; }
    const f = feuille({ classe: "menu-q", html: `<div class="qh">
        <div class="aff">${t.affiche ? `<img src="${posterSrc(t.affiche)}" alt="">` : ""}</div>
        <div class="tx"><span class="ttl">${esc(t.titre)}</span><span>${esc([libType(t), t.annee].filter(Boolean).join(" · "))}</span></div></div>
      ${bib && t.statut === "vu" ? "" : `<button type="button" class="btn pri w q-grand" data-v="vu">${ic("check", "s18")}Déjà vu</button>`}
      <button type="button" class="q-ext" data-v="fiche">${ic("info")}Voir toute la fiche</button>
      ${bib ? `<button type="button" class="q-ext dn" data-v="retirer">${ic("trash")}Retirer de ma bibliothèque</button>`
    : `<button type="button" class="q-ext" data-v="non">${ic("eyeoff")}Pas intéressé, ne plus le proposer</button>`}` });
    f.el.setAttribute("aria-label", t.titre);
    f.el.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-v]");
      if (!b) return;
      if (b.dataset.v === "retirer") { await occupe(b, () => retirerTitre(t, f).catch(toastErr)); return; }
      if (b.dataset.v !== "vu") {
        await f.fermer();
        if (b.dataset.v === "fiche") voirFiche(); else pasInteresse(t).catch(toastErr);
        return;
      }
      await occupe(b, () => marquerVu(t, f).catch(toastErr));
    });
  }
  /* Déjà vu, on ne sait plus quand : compté dans le profil, sans date ni ligne
     dans le journal. */
  async function marquerVu(t, f = null) {
    const r = bib ? await api(`/api/library/${t.lid}?etat=fiche`, { method: "PATCH", body: { statut: "vu", sans_date: true } })
      : await api("/api/library?etat=fiche", { method: "POST", body: { tmdb_id: t.tmdb_id, type: t.type, statut: "vu", sans_date: true } });
    if (!bib) t.lid = r.id;
    if (f) await f.fermer();
    if (S.ferme) return;
    S.faits.push({ t, quoi: "vu", sens: 0, envoi: Promise.resolve(), jeton: r.annuler, lid: t.lid });
    if (S.file[0] === t) suivante(0);         // d'abord : la carte part, puis l'état du titre suit
    await actualiserTitre(t, { etat: r.etat });
    toast(`« ${t.titre} » : déjà vu`);
  }

  /* « Revenir » la remet, avec ses visionnages et ses listes. */
  async function retirerTitre(t, f) {
    const lid = t.lid;
    const r = await api(`/api/library/${lid}`, { method: "DELETE" });
    await f.fermer();
    S.faits.push({ t, quoi: "retirer", sens: 0, envoi: Promise.resolve(), jeton: r.annuler, lid });
    if (S.file[0] === t) suivante(0);
    await actualiserTitre(t, { etat: { titre: null } });
    toast(`« ${t.titre} » retiré de ta bibliothèque`);
  }

  /* La fiche s'ouvre par-dessus ; si le titre a rejoint la bibliothèque en
     chemin, la carte suivante prend sa place au retour. */
  function voirFiche(options = {}) {
    const t = S.file[0];
    if (t) ouvrirFiche(t, options);
  }
  function suivre(e) {
    const t = S.file[0], d = e.detail || {};
    if (!t || !d.titre || !memeTitre(d.titre, t)) return;
    S.aPasser = estTrie(t);
    if (bib && !S.aPasser) rendre();          // sa progression a pu changer
    passerSiFait();
  }
  /* Attend que la fiche et les feuilles ouvertes par-dessus soient refermées. */
  function passerSiFait() {
    if (S.ferme || !S.aPasser) return;
    if (!auDessus()) { clearTimeout(S.attente); S.attente = setTimeout(passerSiFait, 250); return; }
    S.aPasser = false;
    const t = S.file[0];
    if (t && estTrie(t)) suivante(0);
  }
  document.addEventListener("ct:titre", suivre);
  document.addEventListener("ct:ecarte", suivre);

  function menu(ancre) {
    menuAdapte([
      ["sens", "swipe", aimeAGauche() ? "Inverser : « J'aime » vers la droite" : "Inverser : « J'aime » vers la gauche"],
      ["mes", R.mes ? "check" : "tv", R.mes ? "Chercher sur toutes les plateformes" : "Seulement sur mes plateformes"],
      ...(bib ? [
        ...(!parmi && nomSwipeBib() ? [["libre", "filter", R.libre ? "Suivre les filtres de la Bibliothèque" : "Retirer les filtres de la Bibliothèque"]] : []),
        ["catalogue", "compass", "Découvrir des titres"],
      ] : [["bib", "lib", "Choisir dans ma bibliothèque"], ["ecartes", "eyeoff", "Titres « Pas intéressé »"]]),
    ], ancre, async (a) => {
      if (a === "sens") {
        try {
          await enregistrerPrefs({ swipe_sens: aimeAGauche() ? "droite" : "gauche" }, { message: "" });
          toast(aimeAGauche() ? "« J'aime » : de droite à gauche" : "« J'aime » : de gauche à droite");
          if (!S.ferme) rendre();
        } catch (_) { /* déjà dit */ }
      } else if (a === "mes") { R.mes = !R.mes; recommencer(); }
      else if (a === "ecartes") ouvrirEcartes();
      else FAIRE[a]();
    }, "Swipe");
  }

  const FAIRE = {
    fermer, revenir, fiche: () => voirFiche(), vu: () => toucher(),
    aimer: () => trier("aimer", sensDe("aimer")), passer: () => trier("passer", sensDe("passer")),
    encore: () => recommencer(), partout: () => recommencer({ mes: false }),
    libre: () => { R.libre = !R.libre; recommencer(); },
    toutbib: () => recommencer({ type: "tout", vu: "tout" }),
    soir: () => ouvrirSoir(),
    catalogue: () => changerSource("catalogue"), bib: () => changerSource("bib"),
  };
  function changerSource(autre) { S.aimes = bib ? 0 : S.aimes; fermer().then(() => ouvrirSwipe({ source: autre })); }
  el.addEventListener("click", (e) => {
    const ty = e.target.closest("[data-sw-type]");
    if (ty) { if (ty.dataset.swType !== R.type) recommencer({ type: ty.dataset.swType }); return; }
    const vu = e.target.closest("[data-sw-vu]");
    if (vu) { if (vu.dataset.swVu !== R.vu) recommencer({ vu: vu.dataset.swVu }); return; }
    const b = e.target.closest("[data-sw]");
    if (!b || b.disabled) return;
    if (b.dataset.sw === "menu") menu(b); else FAIRE[b.dataset.sw]();
  });
  /* Clavier : flèches pour trier, haut pour la fiche, Entrée pour « Déjà vu ». */
  function clavier(e) {
    if (!auDessus() || e.ctrlKey || e.metaKey || e.altKey) return;
    const surBouton = document.activeElement && document.activeElement.closest(".sw-haut button, .sw-act button, .vide button");
    const k = e.key;
    let f = null;
    if (k === "ArrowLeft") f = aimeAGauche() ? "aimer" : "passer";
    else if (k === "ArrowRight") f = aimeAGauche() ? "passer" : "aimer";
    else if (k === "ArrowUp") f = "fiche";
    else if (k === "Backspace") f = "revenir";
    else if ((k === "Enter" || k === " ") && !surBouton) f = "vu";
    if (!f) return;
    e.preventDefault();
    e.stopPropagation();
    if (!e.repeat && (f === "revenir" || S.file.length)) FAIRE[f]();
  }
  document.addEventListener("keydown", clavier, true);

  swipeOuvert = { el, fermer, bib, rendre };
  rendre();
  remplir();
  setTimeout(() => el.focus({ preventScroll: true }), 40);
  return swipeOuvert;
}

/* Les titres gardés : en ouvrir un, tirer au sort, refaire un tour ou les ranger. */
function ouvrirSoir() {
  const titres = Soir.titres, plusieurs = titres.length > 1;
  if (!titres.length) return null;
  const f = feuille({
    titre: "Pour ce soir", classe: "ensuite soir",
    html: `<p class="muted petit plu-t">${plusieurs ? `${titres.length} titres gardés. Touche une affiche pour ouvrir sa fiche.` : "Un titre gardé. Touche l'affiche pour ouvrir sa fiche."}</p>
      <div class="grille ens-g">${htmlCartes(titres)}</div>
      <div class="soir-b">${plusieurs ? `<button type="button" class="btn pri" data-soir="hasard">${ic("dice", "s18")}Choisis pour moi</button>
        <button type="button" class="btn" data-soir="tour">${ic("swipe", "s18")}Refaire un tour</button>` : ""}
        <button type="button" class="btn" data-soir="liste">${ic("listplus", "s18")}Ranger dans une liste</button>
        <button type="button" class="btn gh" data-soir="vider">${ic("x", "s18")}Vider</button></div>`,
  });
  f.el.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-soir]"), po = e.target.closest(".po[data-k]");
    if (po && !e.target.closest("[data-more]")) {
      e.preventDefault();
      const t = TITRES.get(po.dataset.k);
      if (t) f.fermer().then(() => ouvrirFiche(t));
      return;
    }
    if (!b) return;
    const quoi = b.dataset.soir;
    await f.fermer();
    if (quoi === "hasard") ouvrirFiche(titres[Math.floor(Math.random() * titres.length)]);
    else if (quoi === "liste") listeGroupee(titres);
    else if (quoi === "tour") {
      if (swipeOuvert) await swipeOuvert.fermer();
      Soir.poser([]);
      ouvrirSwipe({ source: "bib", parmi: titres });
    } else {
      Soir.poser([]);
      if (swipeOuvert) swipeOuvert.rendre();
      toast("Sélection vidée", { annuler: async () => { Soir.poser(titres); if (swipeOuvert) swipeOuvert.rendre(); } });
    }
  });
  return f;
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-swipe]");
  if (!b || e.defaultPrevented) return;
  e.preventDefault();
  ouvrirSwipe({ type: b.dataset.swipe || null, source: b.dataset.source || "catalogue" });
});
