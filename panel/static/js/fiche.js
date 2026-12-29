/* =========================================================================
   Ciné — fiche d'un film ou d'une série, et page d'une personne.
   En-tête flouté qui se colle en haut (F1), barre d'actions collée en bas
   (F2), onglets Épisodes / Infos / Casting / Où regarder (F3), mes
   plateformes d'abord (F4), historique du titre (F5), résumé replié et
   casting en ronds (F6). Saisons en accordéon avec anneau (S1), appui long
   « Marquer jusqu'ici » (S2), épisodes à venir à part (S3).
   Chaque fiche est une couche : le bouton retour du téléphone la referme (F7).
   ========================================================================= */
"use strict";

const ONGLETS = [["episodes", "Épisodes"], ["infos", "Infos"], ["casting", "Casting"], ["ou", "Où regarder"]];
const DUREE_EP_DEFAUT = 42;   // minutes, comme les statistiques du serveur (DUREE_EPISODE_DEFAUT)

/* Données de la fiche, qu'elles viennent de ma bibliothèque ou de TMDB. */
function normFiche(d) {
  const t = d.titre;
  const F = {
    lid: t.id, tmdb_id: t.tmdb_id, type: t.type, titre: t.titre, annee: t.annee, date_sortie: t.date_sortie,
    duree: t.duree, resume: t.resume, genres: t.genres || [], note_tmdb: t.note_tmdb, fond: t.fond, affiche: t.affiche,
    bande_annonce: t.bande_annonce, plateformes: t.plateformes || [], casting: t.casting || [], equipe: t.equipe || [],
    pays: t.pays, generique: t.generique, statut: t.statut, rangement: t.rangement || null, favori: !!t.favori, date_ajout: t.date_ajout, nb_saisons: t.nb_saisons,
    manuel: !!t.ajout_manuel, visionnages: d.visionnages || [], saisons: d.saisons || [],
    prochain: d.prochain_episode || null, temps: d.temps || null, alerte: d.alerte || null,
    journal: d.journal || [], sync: !!d.sync_pending, vieille: !!d.a_relire, enBiblio: true,
  };
  F.P = progressionFiche(F);
  return F;
}

/* Série de ma bibliothèque : épisodes diffusés vus / total et prochain à voir
   (un non-vu, sinon le premier moins revu que les autres : revisionnage). */
function progressionFiche(F) {
  if (F.type !== "serie") return null;
  const eps = F.saisons.flatMap((s) => s.episodes || []).filter(estDiffuse);
  if (!eps.length) return { total: 0, vus: 0, next: null, revoit: false };
  const maxi = Math.max(...eps.map((e) => e.nb_vues || 0));
  let next = eps.find((e) => !e.vu) || null, revoit = false;
  if (!next && maxi > 0) { next = eps.find((e) => (e.nb_vues || 0) < maxi) || null; revoit = !!next; }
  return { total: eps.length, vus: eps.filter((e) => e.vu).length, next, revoit };
}
function normApercu(d) {
  const pe = d.prochain_episode;
  return {
    lid: null, tmdb_id: d.tmdb_id, type: d.type, titre: d.titre, annee: d.annee, date_sortie: d.date_sortie,
    duree: d.duree, resume: d.resume, genres: d.genres || [], note_tmdb: d.note_tmdb, fond: d.fond, affiche: d.affiche,
    bande_annonce: d.bande_annonce, plateformes: d.plateformes || [], casting: d.casting || [], equipe: d.equipe || [],
    pays: d.pays, generique: d.generique, realisateur: d.realisateur, statut: null, favori: false, nb_saisons: d.nb_saisons, P: null,
    nb_episodes: d.nb_episodes, visionnages: [], journal: [], temps: null, alerte: null, sync: false, enBiblio: false,
    saisons: (d.saisons || []).map((s) => ({ numero: s.numero, nom: s.nom, nb: s.nb_episodes || 0, episodes: null })),
    prochain: pe && pe.air_date ? { saison: pe.season_number, numero: pe.episode_number, nom: pe.name, date_diff: pe.air_date } : null,
  };
}

const estDiffuse = (e) => e.diffuse !== undefined ? !!e.diffuse : !!e.date_diff && e.date_diff <= isoLocal();

/* Journal du titre → mini frise (F5) : « 28 octobre : S1 · É1 → É4 ». */
function friseTitre(journal) {
  const jours = new Map();
  for (const ev of journal) {
    const j = isoDeTs(ev.cree);
    if (!jours.has(j)) jours.set(j, []);
    jours.get(j).push(ev);
  }
  const lignes = [];
  for (const [jour, evs] of jours) {
    const parts = [];
    const eps = [];
    for (const ev of evs.slice().reverse()) {
      const m = /^S(\d+)E(\d+)/.exec(ev.label || "");
      if (ev.type === "episode" && m) eps.push([+m[1], +m[2]]);
      else if (ev.type === "saison") parts.push(ev.label || "Saison");
      else if (ev.type === "serie") parts.push("Série entière");
      else if (ev.type === "film") parts.push("Film vu");
    }
    // Épisodes qui se suivent dans une même saison : « S1 · É1 → É4 ».
    const plages = [];
    for (const [s, n] of eps.sort((a, b) => a[0] - b[0] || a[1] - b[1])) {
      const der = plages[plages.length - 1];
      if (der && der.s === s && n <= der.b + 1) der.b = Math.max(der.b, n);
      else plages.push({ s, a: n, b: n });
    }
    for (const p of plages) parts.push(p.a === p.b ? codeEp(p.s, p.a) : `${codeEp(p.s, p.a)} → É${p.b}`);
    if (eps.length > 1) parts.push(pluriel(eps.length, "épisode"));
    lignes.push({ jour, txt: parts.join(" · ") });
  }
  return lignes.slice(0, 8);
}

/* ------------------------------------------------------ état d'un titre */
/* Applique à un épisode, à l'écran, ce que le serveur va faire de son côté
   (mêmes règles que _apply_ep) ; renvoie false si rien ne change. */
function marquerEp(e, action, jour = isoLocal()) {
  if (action === "seen" ? e.vu : action !== "revu" && !e.vu) return false;
  const n = e.nb_vues || 0;
  const fois = { seen: Math.max(1, n), revu: e.vu ? n + 1 : 1, remove: n - 1, unmark: 0 }[action];
  e.vu = fois > 0;
  e.nb_vues = Math.max(0, fois);
  if (!e.vu) e.derniere_vue = null;
  else if (action !== "remove") e.derniere_vue = jour;
  return true;
}
/* Pose sur la fiche l'état joint à la réponse d'une action (etat_titre). */
function poserEtatFiche(F, etat) {
  const x = etat.titre;
  Object.assign(F, { lid: x.id, statut: x.statut, rangement: x.rangement || null, favori: !!x.favori, date_ajout: x.date_ajout });
  if (etat.episodes) {
    const vus = new Map(etat.episodes.map(([s, n, fois, quand]) => [`${s}-${n}`, { fois, quand }]));
    for (const e of F.saisons.flatMap((s) => s.episodes || [])) {
      const v = vus.get(`${e.saison}-${e.numero}`);
      Object.assign(e, { vu: !!v, nb_vues: v ? v.fois : 0, derniere_vue: v ? v.quand : null });
    }
    F.temps = etat.temps || null;
  }
  if (etat.visionnages) F.visionnages = etat.visionnages;
  if (etat.journal) F.journal = etat.journal;
  F.P = progressionFiche(F);
}
/* Le fond de la fiche est flouté : la petite image suffit, bien plus légère. */
const fondLeger = (u) => String(u || "").replace("/t/p/w780/", "/t/p/w300/");
const styleFond = (F) => F.fond || F.affiche ? ` style="background-image:url('${cssUrl(fondLeger(F.fond || F.affiche))}')"` : "";

/* Les dernières fiches ouvertes : elles se rouvrent tout de suite, puis se
   rafraîchissent derrière. */
const FICHES = new Map();
function garderFiche(t, V) {
  const k = cleDe(t);
  FICHES.delete(k);
  FICHES.set(k, { F: V.F, extras: V.extras });
  if (FICHES.size > 20) FICHES.delete(FICHES.keys().next().value);
}
document.addEventListener("ct:titre", (e) => {
  const d = e.detail || {};
  if (!d.titre) { FICHES.clear(); return; }     // marquage en lot, réparation
  if (d.par) return;                            // la fiche elle-même : déjà à jour
  const k = cleDe(d.titre), f = FICHES.get(k);
  if (f && f.F.enBiblio && d.etat && d.etat.titre && (d.etat.episodes || d.etat.visionnages)) poserEtatFiche(f.F, d.etat);
  else FICHES.delete(k);
});

/* ------------------------------------------------------------ la fiche */
/* dejaVu : ouverte depuis Swipe pour dire ce qui a déjà été vu ; les marquages
   n'ont alors pas de date (on ne sait plus quand) et le journal n'en parle pas. */
/* depuis : la carte (ou la ligne) touchée, d'où l'affiche s'envole (envol.js). */
function ouvrirFiche(source, { onglet = null, dejaVu: passe = false, depuis = null } = {}) {
  const t = source && TITRES.get(cleDe(source)) === source ? source : retenir(source || {});
  const el = document.createElement("div");
  el.className = "fiche";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  el.setAttribute("aria-label", t.titre || "Fiche");
  el.tabIndex = -1;
  /* État de la fenêtre, gardé d'un rendu à l'autre : onglet, saisons ouvertes,
     épisodes et résumé dépliés, résumés d'épisodes déjà lus (par saison),
     rangées similaires et saga.
     file / attente : marquages envoyés l'un après l'autre ; tour : nombre de
     marquages, pour écarter une lecture partie avant le dernier. */
  const V = { F: null, onglet, saisons: new Map(), deplies: new Set(), resumes: new Map(), relue: false, resume: false, extras: {}, charges: false,
    ctrl: new AbortController(), ferme: false, rendue: false, file: Promise.resolve(), attente: 0, tour: 0, avant: null, passe };
  const avant = document.activeElement, envol = envolAffiche(el, depuis, t);
  document.body.append(el);
  const retirer = () => {
    if (V.ferme) return;
    V.ferme = true;
    V.ctrl.abort();
    document.removeEventListener("ct:titre", suivre);
    envol.repartir();                       // la place de l'affiche se mesure avant que la fiche parte
    Encre.fermerBulle?.();                  // un « ? » ouvert ici partirait sinon se poser en haut de l'écran
    el.classList.add("sort");
    setTimeout(() => el.remove(), 210);
    if (avant && avant.focus && document.contains(avant)) avant.focus({ preventScroll: true });
  };
  const couche = Couches.ouvrir(retirer, { el });
  const fermer = () => Couches.fermer(couche);
  setTimeout(() => el.focus({ preventScroll: true }), 40);

  const charger = async () => {
    const d = t.lid ? normFiche(await api(`/api/title/${t.lid}?leger=1`, { signal: V.ctrl.signal }))
      : normApercu(await api(`/api/preview?tmdb_id=${t.tmdb_id}&type=${t.type}`, { signal: V.ctrl.signal }));
    if (!d.enBiblio && t.lid) return charger();   // ajouté entre-temps
    return d;
  };

  /* Données fraîches puis rendu : l'écran garde onglet, saisons et défilement. */
  async function recharger() {
    const tour = V.tour;
    let F;
    try {
      F = await charger();
    } catch (e) {
      if (e.name === "AbortError" || V.ferme) return;
      if (t.lid && /introuvable/i.test(e.message)) {     // retiré ailleurs : aperçu TMDB
        Object.assign(t, ETAT_LOCAL);
        if (t.tmdb_id) return recharger();
      }
      if (!V.F) { $(".fi-corps", el).innerHTML = erreurHtml(e); return; }
      toastErr(e);
      return;
    }
    if (V.ferme || tour !== V.tour) return;       // un marquage est parti depuis : sa réponse fera foi
    // Épisodes de l'aperçu déjà chargés : gardés si la série n'est toujours pas ajoutée.
    if (!F.enBiblio && V.F && !V.F.enBiblio) F.saisons.forEach((s) => { s.episodes = (V.F.saisons.find((x) => x.numero === s.numero) || {}).episodes || null; });
    V.F = F;
    rendre();
    majCartes(t);
    if (F.sync) suivreSynchro();
    if (F.vieille && !V.relue) rafraichir();
  }

  /* Fiche trop vieille : TMDB est relu derrière (plateformes, note, sortie…), et
     seul ce qui a changé bouge à l'écran. */
  async function rafraichir() {
    V.relue = true;
    let r;
    try { r = await api(`/api/title/${V.F.lid}/rafraichir?etat=1`, { method: "POST", signal: V.ctrl.signal }); }
    catch (_) { return; }                      // TMDB ne répond pas : la fiche reste comme elle est
    V.F.vieille = false;
    if (V.ferme || !r.titre || !V.F.enBiblio) return;
    const n = normFiche({ titre: r.titre });
    for (const c of ["titre", "annee", "date_sortie", "duree", "resume", "genres", "note_tmdb", "fond", "bande_annonce",
      "plateformes", "casting", "equipe", "pays", "generique", "nb_saisons"]) V.F[c] = n[c];
    for (const c of ["titre", "annee", "date_sortie", "duree", "note_tmdb", "fond"]) t[c] = n[c];
    rendre();
    await actualiserTitre(t, { etat: r.etat, par: V });
  }

  /* Série en cours de remplissage : on rafraîchit les saisons (≤ 1 min). */
  let essais = 0;
  function suivreSynchro() {
    if (essais++ >= 40) return;
    setTimeout(async () => {
      if (V.ferme || !V.F || !V.F.lid) return;
      const tour = V.tour;
      try {
        const d = normFiche(await api(`/api/title/${V.F.lid}?leger=1`, { signal: V.ctrl.signal }));
        if (V.ferme) return;
        if (tour === V.tour) { V.F = d; rendre(); }
        if (d.sync) suivreSynchro();
        else actualiserTitre(t, { par: V }).catch(() => {});
      } catch (_) { /* on réessaiera à la prochaine ouverture */ }
    }, 1500);
  }

  /* Le titre a changé ailleurs (menu rapide, listes, « Annuler ») : la fiche suit. */
  function suivre(e) {
    const d = e.detail || {}, F = V.F;
    if (d.par === V || !F || V.ferme) return;
    if (!d.lot && !memeTitre(d, F)) return;
    if (d.retire && !F.tmdb_id) return;           // ajout manuel retiré : plus rien à montrer
    const etat = d.etat;
    if (F.enBiblio && !F.sync && etat && etat.titre && (etat.episodes || etat.visionnages)) {
      poserEtatFiche(F, etat);
      F.alerte = t.alerte ? F.alerte || {} : null;
      rendre();
    } else recharger();
  }
  document.addEventListener("ct:titre", suivre);

  function ongletParDefaut(F) {
    if (V.onglet && (V.onglet !== "episodes" || F.type === "serie")) return V.onglet;
    return F.type === "serie" && F.enBiblio ? "episodes" : "infos";
  }

  function rendre() {
    const F = V.F;
    const avecFocus = el.contains(document.activeElement);
    V.onglet = ongletParDefaut(F);
    // La saison à regarder s'ouvre d'office ; ensuite chacune reste comme on l'a laissée.
    if (F.type === "serie") {
      const cible = saisonCible(F);
      for (const s of F.saisons) if (!V.saisons.has(s.numero)) V.saisons.set(s.numero, s.numero === cible);
    }
    el.setAttribute("aria-label", F.titre);
    synchroniserCarte(F);
    majHtml(el, htmlBarreHaut(F) + htmlHero(F) + htmlOnglets(F, V.onglet)
      + `<div class="fi-corps">${ONGLETS.filter(([k]) => k !== "episodes" || F.type === "serie").map(([k]) =>
        `<section class="fi-panneau${k === V.onglet ? " on" : ""}" data-cle="${k}" data-p="${k}" role="tabpanel" aria-labelledby="fo-${k}">${htmlPanneau(k, F, t, V)}</section>`).join("")}</div>`
      + htmlActions(F, t));
    if (!V.rendue) { V.rendue = true; el.scrollTop = 0; }
    // Le bouton qui avait le focus a disparu : la fiche le reprend.
    if (avecFocus && !el.contains(document.activeElement)) el.focus({ preventScroll: true });
    majToutesFleches(el);
    plierResume();
    if (V.onglet === "infos") chargerExtras();
    if (V.onglet === "episodes") chargerSaisons();
    majDefile();
    garderFiche(t, V);
  }

  /* Le titre du registre (affiches de la page dessous) reprend l'état de la fiche. */
  function synchroniserCarte(F) {
    if (!F.enBiblio) return;
    Object.assign(t, { lid: F.lid, statut: F.statut, rangement: F.rangement, favori: F.favori, alerte: !!F.alerte });
    if (F.P) {
      const n = F.P.next;
      Object.assign(t, { total_ep: F.P.total, vus_ep: F.P.vus, revoit: F.P.revoit,
        next_saison: n ? n.saison : null, next_numero: n ? n.numero : null, next_nom: n ? n.nom : null, next_duree: n ? n.duree : null });
    } else if (F.type === "film") t.nb_vues = F.visionnages.length;
  }

  /* Le résumé ne garde « Lire la suite » que s'il dépasse 3 lignes. */
  function plierResume() {
    const r = $(".resume", el), b = $("[data-lire]", el);
    if (r && b) b.hidden = !V.resume && r.scrollHeight <= r.clientHeight + 2;
  }

  /* Similaires et saga : chargés à la première visite de l'onglet Infos. */
  function chargerExtras() {
    const F = V.F;
    if (!F.tmdb_id || V.charges) return;
    V.charges = true;
    const poser = (cle, titre, items) => {
      if (!items || !items.length || V.ferme) return;
      V.extras[cle] = { titre, items: items.map(retenir) };
      const box = $(`[data-extra="${cle}"]`, el);
      if (box) { majHtml(box, htmlExtra(V, cle)); majToutesFleches(box); }
    };
    api(`/api/similar?tmdb_id=${F.tmdb_id}&type=${F.type}`, { signal: V.ctrl.signal })
      .then(({ results }) => poser("similaires", "Titres similaires", results)).catch(() => {});
    if (F.type === "film") {
      api(`/api/collection?tmdb_id=${F.tmdb_id}`, { signal: V.ctrl.signal })
        .then(({ results, nom }) => poser("saga", nom ? `La saga « ${nom} »` : "Dans la même saga", results)).catch(() => {});
    }
  }

  const majDefile = () => {
    const h = $(".fi-hero", el);
    el.classList.toggle("defile", el.scrollTop > (h ? h.offsetHeight - 120 : 160));
  };
  el.addEventListener("scroll", majDefile, { passive: true });

  /* ---------------------------------------------------------- actions */
  async function assurerSerie() {
    if (V.F.lid) return V.F.lid;
    const lid = await assurerDansBiblio(t, "a_voir");
    toast("Série ajoutée à ta bibliothèque");
    try { V.F = normFiche(await attendreEpisodes(lid)); }
    catch (e) { actualiserTitre(t).catch(() => {}); throw e; }     // ajoutée quand même : la fiche le montre
    rendre();
    return lid;
  }

  /* Fin d'une action : message avec « Annuler », puis l'état donné par le
     serveur, sans rien relire. Tant que d'autres marquages attendent leur
     tour, on laisse l'écran tel quel : la dernière réponse fera foi. */
  async function finir(r, message, { suite = false } = {}) {
    const dit = toast(message, { annuler: r.annuler, titre: t });
    if (V.attente) return;
    const avant = V.avant || t.statut;       // le statut d'avant ces marquages
    V.avant = null;
    await actualiserTitre(t, { etat: r.etat, par: V });
    if (V.ferme) return;
    if (!r.etat || !r.etat.titre || !V.F.enBiblio || V.F.sync) { await recharger(); return; }
    poserEtatFiche(V.F, r.etat);
    rendre();
    if (suite && !passe) proposerSuite(t, avant, { dit, message, jeton: r.annuler });      // dernier épisode vu : une idée pour la suite
  }

  /* Marque des épisodes : ils changent à l'écran tout de suite, la demande part
     derrière. choix(F) : les épisodes visés ; message(n) : le texte final. */
  async function marquer(action, choix, chemin, corps, message, options = {}) {
    const lid = await assurerSerie();
    const F = V.F;
    const touches = choix(F).filter((e) => marquerEp(e, action, passe ? null : undefined)).length;
    if (!touches && !F.sync) { toast("Rien à changer"); return; }
    if (passe) corps = { ...corps, sans_date: true };
    V.avant = V.avant || F.statut;
    F.P = progressionFiche(F);
    rendre();
    V.tour++;
    V.attente++;
    const envoi = V.file.then(() => api(`/api/title/${lid}/${chemin}?etat=fiche`, { method: "POST", body: corps }));
    V.file = envoi.catch(() => {});
    let r;
    try { r = await envoi; }
    catch (e) {
      toastErr(e);
      V.avant = null;
      if (!--V.attente && !V.ferme) await recharger();   // l'écran revient à ce que le serveur connaît
      return;
    }
    V.attente--;
    await finir(r, message(r.touches ?? touches), options);
  }

  const tousEps = (F) => F.saisons.flatMap((s) => s.episodes || []);
  // « Vu » et « revu » ne touchent que les épisodes déjà diffusés, comme le serveur.
  const marquables = (eps, action) => action === "seen" || action === "revu" ? eps.filter(estDiffuse) : eps;
  const jusqua = (s, n) => (e) => estDiffuse(e) && !e.vu && (e.saison < s || (e.saison === s && e.numero <= n));

  const MSG_EP = { seen: "vu", revu: "revu", remove: "un visionnage retiré", unmark: "décoché" };
  const actionEpisode = (s, n, action) => marquer(action, (F) => [trouverEp(F, s, n)].filter(Boolean),
    `episode/${s}/${n}/toggle`, { action }, () => `${codeEp(s, n)} ${MSG_EP[action]}`, { suite: action === "seen" });

  const actionSaison = (s, action) => marquer(action,
    (F) => marquables(tousEps(F).filter((e) => e.saison === s), action), `season/${s}/mark`, { action },
    (n) => ({ seen: `Saison ${s} marquée vue · ${pluriel(n, "épisode")}`, revu: `Saison ${s} revue`,
      unmark: `Saison ${s} décochée`, remove: `Un visionnage retiré de la saison ${s}` }[action]));

  const actionSerie = (action) => marquer(action, (F) => marquables(tousEps(F), action), "mark", { action },
    (n) => ({ seen: `Toute la série marquée vue · ${pluriel(n, "épisode")}`, revu: "Série revue en entier",
      unmark: "Toute la série décochée", remove: "Un visionnage retiré de la série" }[action]));

  /* S2 : « Marquer jusqu'à É8 » annonce le nombre d'épisodes et leur durée. */
  async function jusquIci(s, n) {
    const F = V.F;
    let eps;
    if (F.enBiblio) eps = tousEps(F).filter(jusqua(s, n));
    else {
      const sa = F.saisons.find((x) => x.numero === s);
      eps = (sa && sa.episodes ? sa.episodes : []).filter((e) => estDiffuse(e) && e.numero <= n);
    }
    if (F.enBiblio && !eps.length) { toast("Rien à marquer : tout est déjà vu jusqu'ici."); return; }
    const minutes = eps.reduce((a, e) => a + (e.duree || DUREE_EP_DEFAUT), 0);
    const detail = F.enBiblio
      ? `${pluriel(eps.length, "épisode encore non vu", "épisodes encore non vus")} jusqu'à ${codeEp(s, n)}, soit environ ${fmtDuree(minutes) || "0 min"}.`
      : `Tous les épisodes déjà diffusés jusqu'à ${codeEp(s, n)}. La série est d'abord ajoutée à ta bibliothèque.`;
    const ok = await confirmer(detail, { titre: `Marquer jusqu'à ${codeEp(s, n)} ?`, ok: eps.length ? `Marquer ${pluriel(eps.length, "épisode")}` : "Marquer" });
    if (!ok) return;
    await marquer("seen", (G) => tousEps(G).filter(jusqua(s, n)), "mark-upto", { saison: s, numero: n },
      (nbEp) => pluriel(nbEp, "épisode marqué vu", "épisodes marqués vus"), { suite: true });
  }

  function menuEpisode(e, btn) {
    const F = V.F;
    const ep = trouverEp(F, +e.dataset.s, +e.dataset.n) || {};
    const s = +e.dataset.s, n = +e.dataset.n;
    const items = [
      ["revu", "rotate", ep.vu ? `Je l'ai revu${ep.nb_vues ? ` (×${ep.nb_vues + 1})` : ""}` : "Marquer vu"],
      ["upto", "checks", `Marquer vu jusqu'à ${codeEp(s, n)}`],
    ];
    if (ep.vu && ep.nb_vues >= 1) items.push(["remove", "minus", ep.nb_vues > 1 ? "Retirer un visionnage" : "Marquer non vu"]);
    if (ep.nb_vues > 1) items.push(["unmark", "x", "Décocher complètement"]);
    const lancer = (a) => (a === "upto" ? jusquIci(s, n) : actionEpisode(s, n, a)).catch(toastErr);
    menuAdapte(items, btn, lancer, `${codeEp(s, n)}${ep.nom ? " · " + ep.nom : ""}`);
  }

  async function noterFilm(corps, message) {
    const lid = V.F.lid || await assurerDansBiblio(t, "a_voir");
    const r = await api(`/api/title/${lid}/watch?etat=fiche`, { method: "POST", body: corps });
    await finir(r, message);
  }

  async function actionPrincipale(nom, btn) {
    const F = V.F;
    await occupe(btn, async () => {
      try {
        if (nom === "suivant") {
          const n = F.P && F.P.next;
          if (n) await actionEpisode(n.saison, n.numero, F.P.revoit ? "revu" : "seen");
        } else if (nom === "revoirFilm") await noterFilm({}, `Revisionnage enregistré · ×${F.visionnages.length + 1}`);
        else if (nom === "vuFilm") await noterFilm({}, "Marqué vu");
        else if (nom === "serieVue") await actionSerie("seen");
        else await Actions[nom](t);          // aVoir, vu, alerte, favori, liste : la fiche suit (« ct:titre »)
      } catch (e) { toastErr(e); }
    });
  }

  /* ------------------------------------------------------- événements */
  el.addEventListener("click", async (e) => {
    const F = V.F;
    if (e.target.closest("[data-fermer]")) { fermer(); return; }
    if (!F) return;
    const o = e.target.closest(".onglets [data-o], [data-o-cible]");
    if (o) { changerOnglet(o.dataset.o || o.dataset.oCible); return; }
    const act = e.target.closest("[data-act]");
    if (act) {
      await actionPrincipale(act.dataset.act, act);
      if (act.dataset.act === "alerte" && t.alerte) animer("sonner", $("[data-act=alerte] svg", el));
      return;
    }
    const lire = e.target.closest("[data-lire]");
    if (lire) {
      V.resume = !V.resume;
      $(".resume", el).classList.toggle("plie", !V.resume);
      lire.textContent = V.resume ? "Réduire" : "Lire la suite";
      return;
    }
    const coeur = e.target.closest("[data-fav]");
    if (coeur) {
      await actionPrincipale("favori", coeur);
      if (V.F.favori) { animer("gonfler", $("[data-fav] svg", el)); animer("eclater", $("[data-fav]", el)); }
      return;
    }
    if (e.target.closest("[data-menu-fiche]")) { menuFiche(e.target.closest("[data-menu-fiche]")); return; }
    const delv = e.target.closest("[data-del-vision]");
    if (delv) {
      await occupe(delv, async () => {
        try { await finir(await api(`/api/watch/${delv.dataset.delVision}?etat=fiche`, { method: "DELETE" }), "Visionnage retiré"); }
        catch (err) { toastErr(err); }
      });
      return;
    }
    const sh = e.target.closest(".saison-h");
    if (sh) { basculerSaison(sh.closest(".saison")); return; }
    const sa = e.target.closest("[data-saison-act]");
    if (sa) {
      occupe(sa, () => actionSaison(Number(sa.closest(".saison").dataset.s), sa.dataset.saisonAct).catch(toastErr));
      return;
    }
    if (e.target.closest("[data-plusieurs]")) { ouvrirPlusieurs(t); return; }
    const rg = e.target.closest("[data-ranger]");
    if (rg) { occupe(rg, () => rangerSerie(t, rg.dataset.ranger).catch(toastErr)); return; }
    const se = e.target.closest("[data-serie-act]");
    if (se) {
      const a = se.dataset.serieAct;
      if (a === "unmark" && !(await confirmer("Tous les épisodes de la série redeviennent « non vus ».", { titre: "Tout décocher ?", ok: "Tout décocher", danger: true }))) return;
      occupe(se, () => actionSerie(a).catch(toastErr));
      return;
    }
    const epEl = e.target.closest(".ep[data-s]");
    if (epEl) {
      const s = +epEl.dataset.s, n = +epEl.dataset.n;
      const ck = e.target.closest("[data-ck]");
      const plus = e.target.closest("[data-ep-menu]");
      if (ck) {
        cocherEpisode(s, n, ck);
      } else if (plus) menuEpisode(epEl, plus);
      else if (e.target.closest(".nm")) {
        const k = `${s}-${n}`;
        if (!V.deplies.delete(k)) V.deplies.add(k);
        epEl.classList.toggle("deplie", V.deplies.has(k));
        lireResumes(s);
      }
    }
  });
  el.addEventListener("submit", async (e) => {
    const form = e.target.closest("[data-vision-date]");
    if (!form) return;
    e.preventDefault();
    const jour = form.jour.value;
    if (!jour) { form.jour.focus(); return; }
    await occupe(form.querySelector("button"), async () => {
      try {
        await noterFilm({ date: jour }, `Visionnage du ${fmtDate(jour, { annee: true })} ajouté`);
        form.reset();
      } catch (err) { toastErr(err); }
    });
  });
  /* Les résumés d'une saison arrivent quand on en déplie un premier : pour une
     longue série, ils pesaient plus que toute la fiche. */
  async function lireResumes(num) {
    const s = V.F.saisons.find((x) => x.numero === num);
    if (!V.F.enBiblio || !s || V.resumes.has(num) || !(s.episodes || []).some((e) => e.r)) return;
    V.resumes.set(num, null);
    try { V.resumes.set(num, (await api(`/api/title/${V.F.lid}/resumes?saison=${num}`, { signal: V.ctrl.signal })).resumes); }
    catch (e) { V.resumes.delete(num); if (e.name !== "AbortError") toastErr(e); return; }
    if (!V.ferme) dessinerSaison(V.F.saisons.find((x) => x.numero === num) || s);
  }
  /* La case d'un épisode : vu, ou un visionnage de moins s'il l'est déjà. */
  function cocherEpisode(s, n, ck) {
    const ep = trouverEp(V.F, s, n) || {};
    const marque = () => actionEpisode(s, n, ep.vu ? "remove" : "seen").catch(toastErr);
    // Série pas encore ajoutée : l'ajout prend un instant, la case attend.
    if (V.F.enBiblio) marque(); else occupe(ck, marque);
  }
  // Glisser un épisode : à droite, sa case ; à gauche, son menu.
  glisserEpisodes(el, {
    cocher: (ep) => cocherEpisode(+ep.dataset.s, +ep.dataset.n, $("[data-ck]", ep)),
    menu: (ep) => menuEpisode(ep, $("[data-ep-menu]", ep) || ep),
  });
  // Appui long sur un épisode : « Marquer jusqu'ici » (S2).
  appuiLong(el, ".ep[data-s]:not(.futur)", (ep) => {
    jusquIci(+ep.dataset.s, +ep.dataset.n).catch(toastErr);
  });
  el.addEventListener("keydown", (e) => {
    const o = e.target.closest(".onglets [data-o]");
    if (!o || (e.key !== "ArrowRight" && e.key !== "ArrowLeft")) return;
    const bts = $$(".onglets [data-o]", el);
    const i = bts.indexOf(o) + (e.key === "ArrowRight" ? 1 : -1);
    const b = bts[(i + bts.length) % bts.length];
    changerOnglet(b.dataset.o);
    b.focus();
  });

  function changerOnglet(k) {
    V.onglet = k;
    $$(".onglets [data-o]", el).forEach((b) => {
      const on = b.dataset.o === k;
      b.classList.toggle("on", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1;
    });
    $$(".fi-panneau", el).forEach((p) => p.classList.toggle("on", p.dataset.p === k));
    const haut = $(".fi-hero", el).offsetHeight - $(".fi-barre", el).offsetHeight;
    if (el.scrollTop > haut) el.scrollTop = haut;
    if (k === "infos") { chargerExtras(); plierResume(); }
    if (k === "episodes") chargerSaisons();
    majToutesFleches(el);
  }

  /* Une saison ne dessine ses épisodes que lorsqu'elle est ouverte. */
  const dessinerSaison = (s) => {
    const sEl = $(`.saison[data-s="${s.numero}"]`, el);
    if (sEl) majElement(sEl, htmlSaison(s, V.F, t, V));
  };
  function basculerSaison(sEl) {
    const s = V.F.saisons.find((x) => String(x.numero) === sEl.dataset.s);
    if (!s) return;
    V.saisons.set(s.numero, !V.saisons.get(s.numero));
    s.erreur = false;
    dessinerSaison(s);
    chargerSaisons();
  }
  /* Aperçu d'une série pas encore ajoutée : les épisodes d'une saison ouverte
     se chargent quand on les regarde. */
  function chargerSaisons() {
    const F = V.F;
    if (F.enBiblio || F.type !== "serie") return;
    for (const s of F.saisons) {
      if (!V.saisons.get(s.numero) || s.episodes || s.enCours || s.erreur) continue;
      s.enCours = true;
      api(`/api/preview/season?tmdb_id=${F.tmdb_id}&saison=${s.numero}`, { signal: V.ctrl.signal })
        .then(({ episodes }) => { s.episodes = episodes || []; })
        .catch((e) => { s.erreur = e.name !== "AbortError"; })
        .finally(() => { s.enCours = false; if (!V.ferme && V.F === F) dessinerSaison(s); });
    }
  }

  function menuFiche(btn) {
    const F = V.F;
    const items = [["liste", "listplus", "Ajouter à une liste…"]];
    if (F.bande_annonce) items.push(["ba", "play", "Voir la bande-annonce"]);
    if (F.tmdb_id) items.push(["tmdb", "external", "Ouvrir sur TMDB"]);
    const enPlus = F.sync ? [] : actionsEnPlus(t);
    enPlus.forEach((x, i) => items.push([`x${i}`, x.ic, x.txt]));
    if (F.lid) items.push(["retirer", "trash", "Retirer de ma bibliothèque", true]);
    const lancer = async (a) => {
      if (a[0] === "x") enPlus[Number(a.slice(1))].f();
      else if (a === "liste") choisirListes(t);
      else if (a === "ba") window.open(`https://www.youtube.com/watch?v=${encodeURIComponent(F.bande_annonce)}`, "_blank", "noopener");
      else if (a === "tmdb") window.open(`https://www.themoviedb.org/${F.type === "serie" ? "tv" : "movie"}/${F.tmdb_id}`, "_blank", "noopener");
      else if (a === "retirer") {
        try { if (await Actions.retirer(t)) fermer(); } catch (e) { toastErr(e); }
      }
    };
    menuAdapte(items, btn, lancer, F.titre);
  }

  /* Déjà ouverte tout à l'heure : elle réapparaît telle quelle, puis se met à
     jour. Sinon, un squelette avec ce qu'on sait déjà (affiche, titre). */
  const deja = FICHES.get(cleDe(t));
  if (deja && deja.F.enBiblio === !!t.lid) {
    V.F = deja.F;
    V.extras = deja.extras;
    rendre();
  } else {
    el.innerHTML = `${htmlBarreHaut(t)}
      <div class="fi-hero"><div class="fond"${styleFond(t)}></div>
        <div class="fi-head"><div class="aff">${t.affiche ? `<img src="${posterSrc(t.affiche)}" alt="">` : ""}</div>
          <div class="tx"><div class="fi-kick">${esc(libType(t))}${t.annee ? " · " + t.annee : ""}</div><h1 class="fi-t">${esc(t.titre || "")}</h1>
            <div class="sk ln" style="width:140px;margin-top:12px"></div></div></div></div>
      <div class="fi-corps">${squeletteLignes(4)}</div>`;
  }
  envol.arriver();
  recharger();
  return { el, fermer };
}

/* Retrouve un épisode (bibliothèque ou aperçu chargé). */
function trouverEp(F, s, n) {
  const sa = (F.saisons || []).find((x) => x.numero === s);
  return sa && sa.episodes ? sa.episodes.find((e) => e.numero === n) : null;
}

/* Petit menu flottant générique (ordinateur). */
function menuSimple(items, ancre, lancer, titre = "") {
  fermerPop();
  const el = document.createElement("div");
  el.className = "pop";
  el.setAttribute("role", "menu");
  el.innerHTML = (titre ? `<div class="pop-t">${esc(titre)}</div>` : "") + items.map(([a, i, txt, dn]) =>
    `<button type="button" class="mi${dn ? " dn" : ""}" role="menuitem" data-a="${a}">${ic(i)}<span>${esc(txt)}</span></button>`).join("");
  document.body.append(el);
  const r = ancre.getBoundingClientRect();
  el.style.left = `${Math.max(8, Math.min(r.right - el.offsetWidth, innerWidth - el.offsetWidth - 8))}px`;
  const y = r.bottom + 6;
  el.style.top = `${y + el.offsetHeight > innerHeight - 8 ? Math.max(8, r.top - el.offsetHeight - 6) : y}px`;
  let ferme = false;
  const dehors = (e) => { if (!el.contains(e.target)) p.fermer(); };
  const retirer = () => {
    if (ferme) return;
    ferme = true;
    el.remove();
    document.removeEventListener("pointerdown", dehors, true);
    if (popOuverte === p) popOuverte = null;
  };
  const couche = Couches.ouvrir(retirer, { el });
  const p = { el, fermer: () => (ferme ? Promise.resolve() : Couches.fermer(couche)) };
  popOuverte = p;
  setTimeout(() => document.addEventListener("pointerdown", dehors, true), 0);
  el.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-a]");
    if (!b) return;
    await p.fermer();
    lancer(b.dataset.a);
  });
  el.querySelector(".mi")?.focus({ preventScroll: true });
  return p;
}

/* Le même menu en feuille du bas au doigt, en menu flottant à la souris. */
function menuAdapte(items, ancre, lancer, titre = "") {
  if (pointeurFin() && dernierPointeur !== "touch") return menuSimple(items, ancre, lancer, titre);
  const f = feuille({ titre: esc(titre),
    html: `<div class="liste-r">${items.map(([a, i, txt, dn]) => `<button type="button" class="li${dn ? " dn" : ""}" data-a="${a}"><span class="li-ic">${ic(i)}</span><span class="tx">${esc(txt)}</span></button>`).join("")}</div>` });
  f.el.addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-a]");
    if (!b) return;
    await f.fermer();
    lancer(b.dataset.a);
  });
  return f;
}

/* ------------------------------------------------------- morceaux HTML */
function htmlBarreHaut(F) {
  return `<div class="fi-barre">
    <button type="button" class="ib verre" data-fermer aria-label="Fermer la fiche">${ic("chevl")}</button>
    <span class="tt">${esc(F.titre || "")}</span>
    <div class="d">${F.lid !== undefined && F.enBiblio !== undefined ? `${F.lid ? `<button type="button" class="ib verre${F.favori ? " on" : ""}" data-fav aria-pressed="${F.favori ? "true" : "false"}" aria-label="${F.favori ? "Retirer des favoris" : "Ajouter aux favoris"}">${ic(F.favori ? "heartfill" : "heart")}</button>` : ""}
      <button type="button" class="ib verre" data-menu-fiche aria-label="Plus d'actions">${ic("dots")}</button>` : ""}</div>
  </div>`;
}

function htmlHero(F) {
  const kick = [libType(F), F.annee, ...(F.genres || []).slice(0, 2)].filter(Boolean).map(esc).join(" · ");
  const mt = [];
  if (F.note_tmdb) mt.push(`<span class="note">${ic("staron", "s16")}${noteTxt(F.note_tmdb)}</span>`);
  if (F.type === "film" && F.duree) mt.push(`<span>${fmtDuree(F.duree)}</span>`);
  if (F.type === "serie") {
    const n = F.enBiblio ? (F.saisons || []).length : F.nb_saisons;
    if (n) mt.push(`<span>${pluriel(n, "saison")}</span>`);
  }
  if (aVenir(F.date_sortie)) mt.push(`<span class="acc">Sortie le ${esc(fmtDate(F.date_sortie, { annee: true }))}</span>`);
  if (F.bande_annonce) mt.push(`<a class="lien" href="https://www.youtube.com/watch?v=${encodeURIComponent(F.bande_annonce)}" target="_blank" rel="noopener">${ic("play", "s16")}Bande-annonce</a>`);
  let prog = "";
  if (F.P && F.P.total) {
    const pct = Math.round(F.P.vus / F.P.total * 100);
    prog = `<div class="fi-prog"><span class="pg${pct >= 100 ? " ok" : ""}"><i style="width:${pct}%"></i></span><span>${F.P.vus} / ${pluriel(F.P.total, "épisode")}</span></div>
      ${F.rangement ? `<div class="fi-prog"><span class="etq-s">${ic(F.rangement === "abandon" ? "x" : "pause", "s16")}${F.rangement === "abandon" ? "Abandonnée" : "De côté"}</span></div>` : ""}`;
  } else if (F.enBiblio && F.statut) {
    const lib = { vu: F.type === "serie" ? "Série vue" : (F.visionnages.length > 1 ? `Vu ×${F.visionnages.length}` : "Vu"),
      a_voir: "À voir plus tard", en_cours: "En cours" }[F.statut];
    prog = `<div class="fi-prog"><span class="etq-s ${F.statut}">${ic(F.statut === "vu" ? "check" : F.statut === "a_voir" ? "bookmarkon" : "play", "s16")}${esc(lib)}</span></div>`;
  }
  return `<div class="fi-hero"><div class="fond"${styleFond(F)}></div>
    <div class="fi-head"><div class="aff">${F.affiche ? `<img src="${posterSrc(F.affiche)}" alt="">` : ""}</div>
      <div class="tx"><div class="fi-kick">${kick}</div><h1 class="fi-t">${esc(F.titre)}</h1>
        <div class="fi-mt">${mt.join("")}</div>${prog}</div></div></div>`;
}

function htmlOnglets(F, actif) {
  return `<div class="onglets" role="tablist" aria-label="Sections de la fiche">${ONGLETS.filter(([k]) => k !== "episodes" || F.type === "serie").map(([k, nom]) =>
    `<button type="button" role="tab" id="fo-${k}" data-o="${k}" class="${k === actif ? "on" : ""}" aria-selected="${k === actif}" tabindex="${k === actif ? 0 : -1}">${nom}</button>`).join("")}</div>`;
}

function htmlPanneau(k, F, t, V) {
  if (k === "episodes") return htmlEpisodes(F, t, V);
  if (k === "infos") return htmlInfos(F, t, V);
  if (k === "casting") return htmlCasting(F);
  return htmlOu(F);
}

/* Barre d'actions collée en bas (F2) : l'action la plus utile en grand. */
function htmlActions(F, t) {
  const liste = `<button type="button" class="btn ico" data-act="liste" title="Ajouter à une liste" aria-label="Ajouter à une liste">${ic("listplus")}</button>`;
  const lib = (txt) => `<span class="lib">${txt}</span>`;
  let h = "";
  if (F.type === "serie") {
    const n = F.P && F.P.next;
    if (F.enBiblio && n) {
      h = `<button type="button" class="btn pri croit" data-act="suivant">${ic("check", "s18")}${lib(`${F.P.revoit ? "Revu" : "Marquer"} ${codeEp(n.saison, n.numero)}${F.P.revoit ? "" : " vu"}`)}</button>`;
      if (F.statut !== "a_voir" && !F.P.vus) h += `<button type="button" class="btn ico" data-act="aVoir" aria-label="À voir plus tard">${ic("bookmark")}</button>`;
    } else if (F.enBiblio && F.statut === "vu") {
      h = `<button type="button" class="btn okb croit" data-o-cible="episodes">${ic("checks", "s18")}${lib("Série vue · les épisodes")}</button>`;
    } else if (F.enBiblio) {
      h = `<button type="button" class="btn pri croit" data-act="serieVue">${ic("checks", "s18")}${lib("Marquer toute la série vue")}</button>`;
    } else {
      h = `<button type="button" class="btn pri croit" data-act="aVoir">${ic("bookmark", "s18")}${lib("À voir plus tard")}</button>
        <button type="button" class="btn" data-act="vu">${ic("check", "s18")}Déjà vue</button>`;
    }
  } else {
    const sortie = aVenir(F.date_sortie) && !F.visionnages.length;
    if (sortie) {
      const al = F.alerte || t.alerte;
      h = `<button type="button" class="btn ${al ? "okb" : "pri"} croit" data-act="alerte" aria-pressed="${al ? "true" : "false"}">${ic(al ? "bellon" : "bell", "s18")}${lib(al ? "Alerte posée" : "M'alerter à la sortie")}</button>`;
      if (F.statut !== "a_voir") h += `<button type="button" class="btn ico" data-act="aVoir" aria-label="À voir plus tard">${ic("bookmark")}</button>`;
    } else if (F.enBiblio && F.visionnages.length) {
      h = `<button type="button" class="btn okb croit" data-act="revoirFilm">${ic("rotate", "s18")}${lib(`Vu${F.visionnages.length > 1 ? " ×" + F.visionnages.length : ""} · J'ai revu`)}</button>`;
    } else if (F.enBiblio) {
      h = `<button type="button" class="btn pri croit" data-act="vuFilm">${ic("check", "s18")}${lib("Marquer vu")}</button>`;
      if (F.statut !== "a_voir") h += `<button type="button" class="btn ico" data-act="aVoir" aria-label="À voir plus tard">${ic("bookmark")}</button>`;
    } else {
      h = `<button type="button" class="btn pri croit" data-act="aVoir">${ic("bookmark", "s18")}${lib("À voir plus tard")}</button>
        <button type="button" class="btn" data-act="vu">${ic("check", "s18")}Déjà vu</button>`;
    }
  }
  return `<div class="fi-act">${h}${liste}</div>`;
}

/* --- Infos (F5, F6) */
const htmlExtra = (V, cle) => V.extras[cle] ? htmlRangee(V.extras[cle].titre, V.extras[cle].items) : "";
/* « Reste assis » : une scène pendant ou après le générique. TMDB ne sait dire que
   « oui » : sans information, rien ne s'affiche. */
const SCENES = {
  pendant: "Il y a une scène pendant le générique.",
  apres: "Il y a une scène après le générique.",
  deux: "Il y a une scène pendant le générique, et une autre tout à la fin.",
};
BULLES.generique = {
  t: "Reste assis",
  d: "Cette information est remplie par des bénévoles sur TMDB. Si une fiche ne dit rien, c'est qu'on ne sait pas : il y a peut-être une scène quand même.",
};
const htmlAssis = (F) => SCENES[F.generique] ? `<div class="assis">${ic("seat")}<div class="tx"><b>Reste assis
    <button type="button" class="q" data-q="generique" aria-label="D'où vient cette information">?</button></b><span>${SCENES[F.generique]}</span></div></div>` : "";

function htmlInfos(F, t, V) {
  let h = htmlAssis(F);
  if (F.resume) {
    h += `<p class="resume${V.resume ? "" : " plie"}">${esc(F.resume)}</p><button type="button" class="lire" data-lire>${V.resume ? "Réduire" : "Lire la suite"}</button>`;
  } else h += `<p class="muted">Pas de résumé pour l'instant.</p>`;
  const tags = (F.genres || []).map((g) => `<span class="tag">${esc(g)}</span>`);
  if (F.pays) tags.push(`<span class="tag">${esc(F.pays)}</span>`);
  if (tags.length) h += `<div class="tags">${tags.join("")}</div>`;

  const infos = [];
  if (F.date_sortie) infos.push(["Sortie", fmtDate(F.date_sortie, { annee: true })]);
  if (F.type === "film" && F.duree) infos.push(["Durée", fmtDuree(F.duree)]);
  if (F.type === "serie") {
    const nbEp = F.enBiblio ? F.saisons.reduce((a, s) => a + (s.total || 0), 0) : F.nb_episodes;
    if (nbEp) infos.push(["Épisodes", `${nb(nbEp)} · ${pluriel(F.enBiblio ? F.saisons.length : F.nb_saisons || 0, "saison")}`]);
    if (F.type === "serie" && F.duree) infos.push(["Par épisode", fmtDuree(F.duree)]);
  }
  if (F.note_tmdb) infos.push(["Note TMDB", `★ ${noteTxt(F.note_tmdb)} / 10`]);
  const real = F.realisateur || ((F.equipe || []).find((p) => p.poste === "Réalisateur") || {}).nom;
  if (real) infos.push(["Réalisation", real]);
  const crea = ((F.equipe || []).find((p) => p.poste === "Créateur") || {}).nom;
  if (crea) infos.push(["Création", crea]);
  if (F.enBiblio && F.date_ajout) infos.push(["Ajouté le", fmtDate(isoDeTs(F.date_ajout), { annee: true })]);
  if (F.manuel) infos.push(["Origine", "Ajout manuel"]);
  if (infos.length) h += `<div class="infos-g">${infos.map(([k, v]) => `<div class="info-b"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join("")}</div>`;

  if (F.enBiblio) h += htmlHistorique(F, t);
  h += ["similaires", "saga"].map((cle) => `<div data-cle="x-${cle}" data-extra="${cle}">${htmlExtra(V, cle)}</div>`).join("");
  return h;
}

/* F5 : épisodes vus, temps passé, revisionnages, mini frise. */
function htmlHistorique(F, t) {
  const tuiles = [];
  if (F.type === "serie") {
    const tp = F.temps || {};
    tuiles.push(["Épisodes vus", nb(tp.episodes || 0)]);
    tuiles.push(["Temps passé", tp.minutes ? tp.texte : "—"]);
    tuiles.push(["Série vue", tp.fois ? `×${tp.fois}` : "—"]);
  } else {
    const n = F.visionnages.length;
    tuiles.push(["Visionnages", nb(n)]);
    tuiles.push(["Temps passé", n && F.duree ? fmtDuree(n * F.duree) : "—"]);
    const der = F.visionnages.find((v) => v.date);
    tuiles.push(["Dernier", der ? fmtDate(der.date, { court: true }) : (n ? "date inconnue" : "—")]);
  }
  let h = `<h3 class="fi-h3">${ic("clock", "s18 acc")}Ton historique</h3>
    <div class="hist">${tuiles.map(([k, v]) => `<div class="info-b"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join("")}</div>`;
  if (F.type === "film") {
    if (F.visionnages.length) {
      h += `<div class="vision">${F.visionnages.map((v) => `<span class="tag">${ic("check", "s16 okc")}${v.date ? esc(fmtDate(v.date, { annee: true })) : "déjà vu"}
        <button type="button" data-del-vision="${v.id}" aria-label="Retirer ce visionnage" title="Retirer ce visionnage">${ic("x", "s16")}</button></span>`).join("")}</div>`;
    }
    h += `<form class="ligne vision-date" data-vision-date><label class="lbl" for="vd-${F.lid}">Vu un autre jour ?</label>
      <input class="input" id="vd-${F.lid}" type="date" name="jour" max="${isoLocal()}">
      <button class="btn sm" type="submit">${ic("plus", "s16")}Ajouter</button></form>`;
  }
  const frise = friseTitre(F.journal || []);
  if (frise.length) {
    h += `<div class="frise">${frise.map((l) => `<div class="e"><b>${esc(fmtDate(l.jour))}</b> : ${esc(l.txt)}</div>`).join("")}</div>`;
  }
  return h;
}

/* --- Casting (F6) */
function htmlCasting(F) {
  const pers = htmlPersonne;
  let h = "";
  if ((F.casting || []).length) h += `<h3 class="fi-h3">Distribution</h3><div class="cast">${F.casting.map((p) => pers(p, p.personnage)).join("")}</div>`;
  if ((F.equipe || []).length) h += `<h3 class="fi-h3">Équipe</h3><div class="cast">${F.equipe.map((p) => pers(p, p.poste)).join("")}</div>`;
  return h || videHtml("users", "Casting inconnu", "TMDB ne donne pas encore la distribution de ce titre.");
}

/* --- Où regarder (F4) */
function htmlOu(F) {
  const plats = plateformesTriees(F.plateformes);
  if (!plats.length) return videHtml("tv", "Pas encore en streaming", "Aucune plateforme ne le propose en France pour l'instant.");
  const ligne = (p) => `<div class="prov"><img src="${posterSrc(p.logo)}" alt="" loading="lazy">
    <div class="tx"><b>${esc(p.nom)}</b><span>${esc(p.mode || "Disponible")}</span></div>
    ${p.inclus ? `<span class="inclus">${ic("check", "s16")}Inclus</span>` : ""}</div>`;
  const miens = plats.filter((p) => p.inclus), autres = plats.filter((p) => !p.inclus);
  let h = "";
  if (miens.length) h += `<div class="prov-g">Sur tes plateformes</div><div class="prov-l">${miens.map(ligne).join("")}</div>`;
  if (autres.length) h += `${miens.length ? '<div class="prov-g">Ailleurs</div>' : ""}<div class="prov-l">${autres.map(ligne).join("")}</div>`;
  if (!MES_PLATEFORMES.size && SUPER_ADMIN) h += `<p class="muted petit" style="margin-top:12px">Indique tes abonnements dans <a href="#parametres/plateformes">Paramètres → Mes plateformes</a> : ils passeront en premier, avec la mention « Inclus ».</p>`;
  h += `<p class="muted petit" style="margin-top:12px">Données JustWatch, via TMDB.</p>`;
  return h;
}

/* --- Épisodes (S1 à S3) */
function saisonCible(F) {
  if (F.P && F.P.next) return F.P.next.saison;
  const s = (F.saisons || []).find((x) => (x.episodes || []).some((e) => estDiffuse(e) && !e.vu));
  if (s) return s.numero;
  return F.enBiblio ? null : (F.saisons[0] || {}).numero;
}

function htmlEpisodes(F, t, V) {
  let h = "";
  if (F.enBiblio && F.temps && F.temps.minutes > 0) {
    h += `<div class="temps-serie">${ic("clock")}<span><b>${esc(F.temps.texte)}</b> passés sur cette série · ${pluriel(F.temps.episodes, "épisode vu", "épisodes vus")}${F.temps.fois > 1 ? ` · revue ×${F.temps.fois}` : ""}${F.temps.converti && F.temps.converti !== F.temps.texte ? ` · ≈ ${esc(F.temps.converti)}` : ""}</span></div>`;
  }
  if (F.prochain && F.prochain.date_diff && aVenir(F.prochain.date_diff)) {
    const p = F.prochain;
    h += `<div class="annonce">${ic("cal")}<span>Prochain épisode : <b>${codeEp(p.saison, p.numero)}</b>${p.nom ? ` « ${esc(p.nom)} »` : ""} le ${esc(fmtJour(p.date_diff).toLowerCase())} · <span class="decompte">${dans(joursJusqua(p.date_diff))}</span></span></div>`;
  }
  if (V.passe) h += `<div class="annonce">${ic("checks")}<span>Coche ce que tu as <b>déjà vu</b>. Appui long sur un épisode : tout cocher jusque-là.</span></div>`;
  else if (!F.enBiblio) h += `<div class="annonce">${ic("info")}<span>Coche un épisode : la série s'ajoute à ta bibliothèque et ta progression est suivie.</span></div>`;
  if (F.enBiblio && F.rangement && !F.sync) {
    h += `<div class="annonce">${ic(F.rangement === "abandon" ? "x" : "pause")}<span>${F.rangement === "abandon" ? "Tu as <b>abandonné</b> cette série." : "Cette série est <b>de côté</b>, dans « À reprendre un jour »."}</span>
      <button type="button" class="btn sm" data-ranger="actif">Reprendre</button></div>`;
  }
  if (F.enBiblio && F.P && F.P.next && !V.passe && !F.sync) {
    h += `<div class="serie-act haut"><button type="button" class="btn sm" data-plusieurs>${ic("checks", "s16")}J'en ai vu plusieurs…</button></div>`;
  }
  if (F.sync) h += `<div class="annonce">${ic("spin", "tourne")}<span>Chargement des épisodes…</span></div>`;
  if (!(F.saisons || []).length) return h + (F.sync ? "" : videHtml("tv", "Épisodes indisponibles", "TMDB ne liste pas encore d'épisode pour cette série."));
  for (const s of F.saisons) h += htmlSaison(s, F, t, V);
  if (F.enBiblio) {
    const diff = F.saisons.reduce((a, s) => a + (s.diffuses || 0), 0);
    const vus = F.saisons.reduce((a, s) => a + (s.episodes || []).filter((e) => estDiffuse(e) && e.vu).length, 0);
    const btns = [];
    if (diff && vus < diff) btns.push(`<button type="button" class="btn sm" data-serie-act="seen">${ic("checks", "s16")}Marquer toute la série vue</button>`);
    if (diff && vus >= diff) btns.push(`<button type="button" class="btn sm" data-serie-act="revu">${ic("rotate", "s16")}J'ai revu toute la série</button>`);
    if (vus) btns.push(`<button type="button" class="btn sm gh" data-serie-act="unmark">${ic("x", "s16")}Tout décocher</button>`);
    if (btns.length) h += `<div class="serie-act">${btns.join("")}</div>`;
  }
  return h;
}

/* Seule une saison ouverte dessine ses épisodes : la fiche d'une série de plus
   de mille épisodes s'ouvre aussi vite que les autres. */
function htmlSaison(s, F, t, V) {
  const ouverte = !!V.saisons.get(s.numero);
  let diff, vus, total, futurs = 0, premiere = null, fois = 0;
  if (F.enBiblio) {
    const eps = s.episodes || [];
    const aired = eps.filter(estDiffuse);
    diff = aired.length;
    vus = aired.filter((e) => e.vu).length;
    total = eps.length;
    futurs = total - diff;
    const f = eps.find((e) => !estDiffuse(e) && e.date_diff);
    premiere = f ? f.date_diff : null;
    fois = diff && vus >= diff ? Math.min(...aired.map((e) => e.nb_vues || 0)) : 0;
  } else {
    total = s.episodes ? s.episodes.length : s.nb;
    diff = s.episodes ? s.episodes.filter(estDiffuse).length : total;
    vus = 0;
  }
  const pct = diff ? Math.round(vus / diff * 100) : 0;
  const aVenirTout = F.enBiblio && total > 0 && diff === 0;
  let sous;
  if (aVenirTout) sous = premiere ? `À venir · dès le ${fmtDate(premiere)}` : "À venir";
  else if (F.enBiblio && diff && vus >= diff) sous = `Vue${fois > 1 ? " ×" + fois : ""} · ${pluriel(diff, "épisode")}${futurs ? ` · ${futurs} à venir` : ""}`;
  else if (F.enBiblio) sous = `${vus} / ${diff} vus${futurs ? ` · ${futurs} à venir` : ""}`;
  else sous = pluriel(total || 0, "épisode");
  const nom = s.nom && !/^saison \d+$/i.test(s.nom) ? ` · ${s.nom}` : "";
  return `<div class="saison${ouverte ? " ouverte" : ""}${aVenirTout ? " futur" : ""}" data-s="${s.numero}">
    <button type="button" class="saison-h" aria-expanded="${ouverte ? "true" : "false"}">
      <span class="anneau${pct > 0 && pct < 100 ? " cours" : ""}" style="--p:${pct}"><b>${vus}/${diff || total || 0}</b></span>
      <span class="tx"><b>Saison ${s.numero}${esc(nom)}</b><span>${esc(sous)}</span></span>
      ${ic("chev", "s18 chev")}</button>
    <div class="saison-c">${!ouverte ? "" : F.enBiblio || s.episodes ? htmlContenuSaison(s, F, V)
      : s.erreur ? `<p class="muted petit" style="padding:12px 14px">Impossible de charger les épisodes.</p>` : `<div style="padding:10px 14px">${squeletteLignes(3)}</div>`}</div>
  </div>`;
}

function htmlContenuSaison(s, F, V) {
  const eps = s.episodes || [];
  const aired = eps.filter(estDiffuse), futurs = eps.filter((e) => !estDiffuse(e));
  const vus = aired.filter((e) => e.vu).length;
  const btns = [];
  if (aired.length && vus < aired.length) btns.push(`<button type="button" class="btn xs" data-saison-act="seen">${ic("checks", "s16")}Marquer la saison vue</button>`);
  if (F.enBiblio && aired.length && vus >= aired.length) btns.push(`<button type="button" class="btn xs" data-saison-act="revu">${ic("rotate", "s16")}J'ai revu la saison</button>`);
  if (F.enBiblio && vus) btns.push(`<button type="button" class="btn xs gh" data-saison-act="unmark">${ic("x", "s16")}Décocher</button>`);
  let h = btns.length ? `<div class="saison-act">${btns.join("")}</div>` : "";
  h += aired.map((e) => htmlEp(e, F, V)).join("");
  if (!eps.length) h += `<p class="muted petit" style="padding:12px 14px">Aucun épisode pour l'instant.</p>`;
  if (futurs.length) {
    h += `<div class="eps-futurs"><div class="lbl-mono">${ic("hourglass", "s16")}À venir</div>${futurs.map((e) => htmlEp(e, F, V)).join("")}</div>`;
  }
  return h;
}

function htmlEp(e, F, V) {
  const diffuse = estDiffuse(e);
  const nx = F.P && F.P.next;
  const hl = !!nx && nx.saison === e.saison && nx.numero === e.numero;
  const meta = [];
  if (e.duree) meta.push(fmtDuree(e.duree));
  if (e.date_diff) meta.push(diffuse ? fmtDate(e.date_diff, { court: true, annee: true }) : `le ${fmtDate(e.date_diff, { court: true })}`);
  if (e.vu && e.nb_vues > 1) meta.push(`vu ×${e.nb_vues}`);
  else if (e.vu && e.derniere_vue) meta.push(`vu le ${fmtDate(e.derniere_vue, { court: true })}`);
  const etat = e.vu ? (e.nb_vues > 1 ? `vu ${e.nb_vues} fois` : "vu") : "pas vu";
  const ck = diffuse
    ? `<button type="button" class="ck${e.vu ? " on" : ""}" data-ck aria-pressed="${e.vu ? "true" : "false"}" aria-label="${codeEp(e.saison, e.numero)}, ${etat}. ${e.vu ? "Retirer un visionnage" : "Marquer vu"}">${e.vu && e.nb_vues > 1 ? `<span class="nb">×${e.nb_vues}</span>` : ic("check", "s16")}</button>`
    : `<span class="decompte">${e.date_diff ? dans(joursJusqua(e.date_diff)) : "sans date"}</span>`;
  const resume = e.resume || (V.resumes.get(e.saison) || {})[e.numero] || "";
  return `<div class="ep${hl ? " hl" : ""}${diffuse ? "" : " futur"}${V.deplies.has(`${e.saison}-${e.numero}`) ? " deplie" : ""}" data-s="${e.saison}" data-n="${e.numero}">
    <span class="nb">É${e.numero}</span>
    <div class="nm"><b>${esc(e.nom || "Épisode " + e.numero)}</b>${meta.length ? `<span>${esc(meta.join(" · "))}</span>` : ""}${resume ? `<p>${esc(resume)}</p>` : e.r ? `<p class="sk ln" aria-hidden="true"></p>` : ""}</div>
    ${diffuse ? `<button type="button" class="plus" data-ep-menu aria-label="Plus d'actions pour ${codeEp(e.saison, e.numero)}">${ic("dots", "s18")}</button>` : ""}
    ${ck}</div>`;
}

/* -------------------------------------------------------- une personne */
/* reste : arrive sur les titres pas encore vus (depuis « Tes acteurs », Profil). */
function ouvrirPersonne(id, { reste = false } = {}) {
  const el = document.createElement("div");
  el.className = "fiche perso";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  el.tabIndex = -1;
  const ctrl = new AbortController();
  const avant = document.activeElement;
  let ferme = false;
  el.innerHTML = `${htmlBarreHaut({ titre: "" })}<div class="fi-corps perso-c">${squeletteLignes(2)}<div class="grille">${squeletteGrille(8)}</div></div>`;
  document.body.append(el);
  const couche = Couches.ouvrir(() => {
    if (ferme) return;
    ferme = true;
    ctrl.abort();
    document.removeEventListener("ct:titre", suivreTitres);
    Encre.fermerBulle?.();
    el.classList.add("sort");
    setTimeout(() => el.remove(), 210);
    if (avant && avant.focus && document.contains(avant)) avant.focus({ preventScroll: true });
  }, { el });
  let p = null;
  /* Suivre : ses prochains films arrivent dans Futur ; la cloche prévient le jour
     de leur sortie (BotPanel, donc pour un admin). */
  const htmlSuivre = () => `<button type="button" class="btn sm ${p.suivie ? "okb" : "pri"}" data-suivre aria-pressed="${p.suivie ? "true" : "false"}">${ic(p.suivie ? "check" : "plus", "s18")}${p.suivie ? "Suivi" : "Suivre"}</button>
    ${p.suivie && SUPER_ADMIN ? `<button type="button" class="btn sm" data-prevenir aria-pressed="${p.notifier ? "true" : "false"}">${ic(p.notifier ? "bellon" : "bell", "s18")}${p.notifier ? "Prévenu à chaque sortie" : "Me prévenir à la sortie"}</button>` : ""}`;
  const suivre = async (suivie, notifier) => {
    const r = await api(`/api/person/${id}/suivre`, suivie ? { method: "POST", body: { notifier } } : { method: "DELETE" });
    const etait = p.suivie;
    Object.assign(p, { suivie, notifier: suivie && notifier });
    if (!ferme) majHtml($(".perso-act", el), htmlSuivre());
    signaler("suivis", { id });
    if (!suivie) toast(`Tu ne suis plus ${p.nom}`, { annuler: () => suivre(true, notifier) });
    else if (!etait) toast(r.a_venir ? `Tu suis ${p.nom} : ${pluriel(r.a_venir, "film à venir", "films à venir")} dans Futur` : `Tu suis ${p.nom} : ses prochains films arriveront dans Futur`);
    else toast(notifier ? "Tu seras prévenu le jour de la sortie de ses films" : "Tu ne seras plus prévenu de ses sorties");
  };
  /* Sa filmographie : tout, ou seulement ce qu'il me reste à voir. */
  const htmlFilms = () => {
    const films = p.films, aVoir = films.filter((t) => !dejaVu(t));
    const choix = aVoir.length && aVoir.length < films.length;
    const seg = (on, v, txt, n) => `<button type="button" data-reste="${v}" class="${on ? "on" : ""}" aria-pressed="${on ? "true" : "false"}">${txt} <span class="muted">${nb(n)}</span></button>`;
    return `<h3 class="fi-h3">Filmographie${choix ? "" : `<span class="muted petit">${pluriel(films.length, "titre")}</span>`}</h3>
      ${choix ? `<div class="seg perso-seg" role="group" aria-label="Quels titres montrer">${seg(reste, 1, "Pas encore vus", aVoir.length)}${seg(!reste, 0, "Tous", films.length)}</div>` : ""}
      <div class="grille">${htmlCartes(choix && reste ? aVoir : films)}</div>`;
  };
  const rendreFilms = () => { if (p && !ferme) majHtml($(".perso-f", el), htmlFilms()); };
  // Un titre marqué vu quitte « Pas encore vus » ; « Annuler » l'y remet.
  const suivreTitres = (e) => { if (e.detail && (e.detail.lot || e.detail.classement)) rendreFilms(); };
  document.addEventListener("ct:titre", suivreTitres);
  el.addEventListener("click", (e) => {
    const br = e.target.closest("[data-reste]");
    if (br) { reste = br.dataset.reste === "1"; rendreFilms(); return; }
    const bs = e.target.closest("[data-suivre], [data-prevenir]");
    if (bs && p) {
      occupe(bs, () => (bs.hasAttribute("data-suivre") ? suivre(!p.suivie, !!p.notifier) : suivre(true, !p.notifier)).catch(toastErr));
    } else if (e.target.closest("[data-fermer]")) Couches.fermer(couche);
    else if (e.target.closest("[data-lire]")) {
      const r = $(".resume", el);
      r.classList.toggle("plie");
      e.target.closest("[data-lire]").textContent = r.classList.contains("plie") ? "Lire la suite" : "Réduire";
    }
  });
  el.addEventListener("scroll", () => el.classList.toggle("defile", el.scrollTop > 60), { passive: true });
  setTimeout(() => el.focus({ preventScroll: true }), 40);
  (async () => {
    try {
      p = await api(`/api/person/${id}`, { signal: ctrl.signal });
      if (ferme) return;
      p.films = (p.films || []).map(retenir);      // une fois : ensuite, ces objets suivent mes marquages
      el.setAttribute("aria-label", p.nom);
      const infos = [p.metier, p.naissance ? `Né(e) le ${fmtDate(p.naissance, { annee: true })}` : "", p.lieu].filter(Boolean);
      el.innerHTML = `${htmlBarreHaut({ titre: p.nom })}
        <div class="fi-corps perso-c">
          <div class="perso-h"><div class="ph">${p.photo ? `<img src="${posterSrc(p.photo)}" alt="">` : ""}</div>
            <div class="tx"><div class="fi-kick">${esc(p.metier || "Personne")}</div><h1 class="fi-t">${esc(p.nom)}</h1></div></div>
          <div class="serie-act perso-act">${htmlSuivre()}</div>
          ${infos.length ? `<div class="tags">${infos.map((x) => `<span class="tag">${esc(x)}</span>`).join("")}</div>` : ""}
          ${p.bio ? `<p class="resume plie" style="margin-top:14px">${esc(p.bio)}</p><button type="button" class="lire" data-lire>Lire la suite</button>` : ""}
          ${(p.a_venir || []).length ? `<h3 class="fi-h3">À venir</h3><div class="grille">${htmlCartes(p.a_venir, { cloche: true })}</div>` : ""}
          <div class="perso-f">${htmlFilms()}</div>
        </div>`;
      const r = $(".resume", el), b = $("[data-lire]", el);
      if (r && b) b.hidden = r.scrollHeight <= r.clientHeight + 2;
    } catch (e) {
      if (e.name !== "AbortError" && !ferme) $(".fi-corps", el).innerHTML = erreurHtml(e);
    }
  })();
}
