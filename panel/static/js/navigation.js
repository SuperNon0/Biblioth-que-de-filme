/* =========================================================================
   Ciné — navigation : pages, « Mes listes » dans la barre commune et
   palette « Chercher un titre » (N3).
   La barre (menu de gauche, barre du haut, onglets, « Plus », bas de barre)
   est dessinée par le hub (Commun.barre, d'après les kit.menu de
   passerelle.py) : Ciné n'en dessine aucune. Il y donne seulement « Mes
   listes » (Commun.groupe) et le nombre de titres (Commun.pastille).
   Une page = une ancre (#accueil, #bibliotheque…) ; les sous-pages (une
   liste) s'empilent dans l'historique : le bouton retour du téléphone y
   revient. Paramètres est une vraie adresse, /parametres (page commune de
   la Passerelle) : là, l'ancre appartient aux sections (#tmdb, #apparence…).
   ========================================================================= */
"use strict";

const PAGES = ["accueil", "bibliotheque", "decouvrir", "futur", "listes", "profil", "parametres", "aide"];
const NOMS_PAGES = { accueil: "Accueil", bibliotheque: "Bibliothèque", decouvrir: "Découvrir", futur: "Futur",
  listes: "Listes", profil: "Profil", parametres: "Paramètres", aide: "Aide" };
/* Sur /parametres : la page commune ; les autres écrans sont sur « / ». */
const SUR_PARAMETRES = CT.pageInitiale === "parametres";
/* Chaque page s'inscrit ici : Pages.x = { afficher(sous, {change}) }. */
const Pages = {};

function lireHash(h = location.hash) {
  let brut = String(h || "").replace(/^#/, "");
  try { brut = decodeURIComponent(brut); } catch (_) { /* adresse abîmée (« % » seul) : lue telle quelle */ }
  const [page, ...reste] = brut.split("/");
  return { page: PAGES.includes(page) ? page : null, sous: reste.join("/") || null };
}

const Nav = {
  page: null,
  sous: null,
  _defil: {},

  aller(page, { sous = null, url = true } = {}) {
    if (!PAGES.includes(page)) page = "accueil";
    // Changer d'adresse : Paramètres vit sur /parametres, le reste sur « / ».
    if (page === "parametres" && !SUR_PARAMETRES) {
      location.href = "/parametres" + (sous ? "#" + encodeURIComponent(sous) : "");
      return;
    }
    if (page !== "parametres" && SUR_PARAMETRES) {
      location.href = `/#${page}${sous ? "/" + sous : ""}`;
      return;
    }
    const change = page !== this.page;
    if (change) deplierBarre();
    if (change && this.page) this._defil[this.page] = scrollY;
    if (change) {
      $$(".page").forEach((p) => p.classList.toggle("on", p.dataset.page === page));
      this.page = page;
      majNavActive();
      document.title = page === "accueil" ? "Ciné" : `${NOMS_PAGES[page]} · Ciné`;
    }
    this.sous = sous;
    if (url && !SUR_PARAMETRES) history.replaceState(history.state, "", `#${page}${sous ? "/" + sous : ""}`);
    const mod = Pages[page];
    if (mod && mod.afficher) {
      try { mod.afficher(sous, { change }); } catch (e) { console.error(e); }
    }
    if (change) scrollTo(0, this._defil[page] || 0);
    majNavActive();
  },

  /* Lien interne : referme d'abord fiche, feuilles et sous-pages ouvertes. */
  async lien(page, sous = null) {
    if (Couches.ouvertes) await Couches.fermerTout();
    this.aller(page, { sous });
  },

  /* Sous-page dans l'historique (#listes/12) : retour = page parente. */
  sousVue(sous, fermer) {
    const page = this.page;
    history.replaceState(history.state, "", `#${page}`);
    this.sous = sous;
    majNavActive();
    return Couches.ouvrir(() => {
      if (this.page === page && this.sous === sous) this.sous = null;
      fermer();
      majNavActive();
    }, { url: `#${page}/${sous}`, vue: true });
  },
};

/* Sur téléphone, les boutons d'une page (.barre-p) restent collés en haut, sous
   la barre commune ; ils se replient quand on descend et reviennent dès qu'on
   remonte, pour laisser la place aux affiches. */
const deplierBarre = () => document.documentElement.classList.remove("barre-repliee");
{
  let y0 = 0;
  addEventListener("scroll", () => {
    const y = scrollY, d = y - y0;
    if (Math.abs(d) < 6) return;
    y0 = y;
    const saisit = document.activeElement && document.activeElement.closest(".barre-p input");
    document.documentElement.classList.toggle("barre-repliee", d > 0 && y > 120 && !saisit);
  }, { passive: true });
  const mesurer = () => {
    const h = $(".top")?.getBoundingClientRect().height || 0;
    document.documentElement.style.setProperty("--haut", `${Math.round(h)}px`);
  };
  // Le hub dessine la barre après la page, et la remplace à chaque changement
  // (nombre de titres, « Mes listes ») : c'est toujours celle du moment qu'on mesure.
  const taille = window.ResizeObserver && new ResizeObserver(mesurer);
  let suivie = null;
  const suivre = () => {
    const barre = $(".top");
    if (barre === suivie) return;
    suivie = barre;
    if (taille) { taille.disconnect(); if (barre) taille.observe(barre); }
    mesurer();
  };
  mesurer();
  suivre();
  new MutationObserver(suivre).observe($(".main") || document.body, { childList: true });
  if (!taille) addEventListener("resize", plusTard(mesurer, 150));
}

/* Allume, dans la barre commune, le menu de la page ouverte ; sur une liste
   ouverte (#listes/12), c'est elle qui s'allume dans « Mes listes ». */
function majNavActive() {
  const p = Nav.page;
  const surListe = p === "listes" && Nav.sous;
  $$(".side-it[data-page], .tab[data-page]").forEach((a) => {
    const on = a.dataset.page === p && !(surListe && a.classList.contains("side-it"));
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  $$(".side-listes a.side-it").forEach((a) => {
    a.classList.toggle("on", !!surListe && a.getAttribute("href") === `/#listes/${Nav.sous}`);
  });
}

/* Liens #page, /#page et #page/sous : sans rechargement (sur « / »). */
document.addEventListener("click", (e) => {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const a = e.target.closest('a[href^="#"], a[href^="/#"]');
  // Sur /parametres, les ancres de la page commune (#tmdb…) sont les siennes,
  // et un lien /#page de la barre commune ramène simplement sur « / ».
  if (!a || (SUR_PARAMETRES && (a.closest("[data-commun-parametres]") || a.getAttribute("href").startsWith("/")))) return;
  const { page, sous } = lireHash(a.getAttribute("href").replace(/^\//, ""));
  if (!page) return;
  e.preventDefault();
  Nav.lien(page, sous);
});
/* Adresse modifiée à la main. */
addEventListener("hashchange", () => {
  if (SUR_PARAMETRES) return;
  const { page, sous } = lireHash();
  if (!page || (page === Nav.page && sous === Nav.sous)) return;
  Nav.lien(page, sous);
});

/* ------------------------------------- « Mes listes » dans la barre commune */
/* Le hub dessine le groupe (menu de gauche, et « Plus » sur téléphone) ; le
   « + » du titre porte data-nouvelle-liste, dont le clic est plus bas. */
const majMesListes = plusTard(async () => {
  if (!window.Commun || !Commun.groupe) return;
  try {
    const { listes } = await api("/api/lists");
    Commun.groupe("Mes listes",
      listes.map((l) => ({ nom: l.nom, adresse: `/#listes/${l.id}`, icone: "list", pastille: l.nb || 0 })),
      { bouton: { attribut: "data-nouvelle-liste", titre: "Nouvelle liste" }, vide: "Aucune liste" });
    majNavActive();
  } catch (_) { /* la barre garde l'ancienne version */ }
}, 400);
document.addEventListener("ct:listes", majMesListes);
// Un épisode de plus ne change ni les listes ni leurs nombres de titres.
document.addEventListener("ct:titre", (e) => { if (!e.detail?.titre || e.detail.classement) majMesListes(); });

/* ------------------------------------- palette « Chercher un titre » (N3) */
/* Ouverte par les boutons [data-palette] des pages (Accueil, Bibliothèque).
   Pas de Ctrl K : il est réservé au hub (choix de Noë, 15/12/2026). */
const sansAccents = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

const COMMANDES = [
  { t: "Nouvelle liste", s: "Créer une liste", i: "listplus", f: () => nouvelleListe() },
  { t: "Paramètres", s: "Tous les réglages", i: "gear", f: () => Nav.lien("parametres") },
  { t: "Apparence", s: "Couleur d'accent, thème clair ou sombre", i: "palette", mots: "couleur theme sombre clair", f: () => Nav.lien("parametres", "apparence") },
  { t: "Affichage", s: "Taille des affiches, page d'accueil", i: "grid", mots: "affiches accueil rangees", f: () => Nav.lien("parametres", "affichage") },
  { t: "Mes plateformes", s: "Tes abonnements de streaming", i: "tv", si: () => SUPER_ADMIN, f: () => Nav.lien("parametres", "plateformes") },
  { t: "Swipe dans ma bibliothèque", s: "Mes titres un par un, pour choisir quoi regarder", i: "swipe", mots: "tinder hasard soir que regarder à voir", f: () => ouvrirSwipe({ source: "bib" }) },
  { t: "Swipe", s: "Un titre à la fois : j'aime, je passe", i: "swipe", mots: "tinder hasard decouvrir trier", f: () => ouvrirSwipe() },
  { t: "Que regarder ?", s: "Au hasard dans « À voir plus tard »", i: "dice", mots: "hasard roulette", f: () => ouvrirRoulette("library") },
  { t: "Ajouter un titre absent de TMDB", s: "Ajout manuel", i: "edit", mots: "manuel", f: () => ajoutManuel() },
  { t: "Bibliothèque", i: "lib", f: () => Nav.lien("bibliotheque") },
  { t: "Découvrir", s: "Le catalogue, par genre", i: "compass", f: () => Nav.lien("decouvrir") },
  { t: "Futur", s: "Les sorties au cinéma", i: "bell", mots: "sorties cinema alertes", f: () => Nav.lien("futur") },
  { t: "Listes", i: "list", f: () => Nav.lien("listes") },
  { t: "Profil", s: "Statistiques et journal", i: "chart", mots: "stats statistiques journal historique", f: () => Nav.lien("profil") },
  { t: "Aide", s: "Questions fréquentes", i: "help", mots: "faq raccourcis", f: () => Nav.lien("aide") },
];

let palette = null;

function ouvrirPalette(texte = "") {
  if (palette) { palette.champ.focus(); return; }
  const voile = document.createElement("div");
  voile.className = "voile";
  const el = document.createElement("div");
  el.className = "palette";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  el.setAttribute("aria-label", "Rechercher");
  el.innerHTML = `<label class="champ">${ic("search", "s18")}
      <input type="search" placeholder="Un titre, une personne, un réglage…" autocomplete="off" enterkeyhint="search"
        aria-label="Rechercher" aria-controls="pal-res" aria-autocomplete="list">
      <button type="button" class="kbd" data-fermer>${pointeurFin() ? "Échap" : "Annuler"}</button></label>
    <div class="res-p" id="pal-res" role="listbox"></div>
    <div class="pal-pied"><span><span class="kbd">↑</span> <span class="kbd">↓</span> choisir</span><span><span class="kbd">Entrée</span> ouvrir</span><span><span class="kbd">Échap</span> fermer</span></div>`;
  document.body.append(voile, el);
  const champ = el.querySelector("input");
  const res = el.querySelector(".res-p");
  const avant = document.activeElement;
  let items = [], sel = 0, seq = 0, ctrl = null;
  let ferme = false;
  const retirer = () => {
    if (ferme) return;
    ferme = true;
    if (ctrl) ctrl.abort();
    voile.remove(); el.remove();
    palette = null;
    if (avant && avant.focus && document.contains(avant)) avant.focus({ preventScroll: true });
  };
  const couche = Couches.ouvrir(retirer, { el });
  const fermer = () => (ferme ? Promise.resolve() : Couches.fermer(couche));
  palette = { el, champ, fermer };
  voile.addEventListener("click", fermer);
  el.querySelector("[data-fermer]").addEventListener("click", fermer);

  const ligne = (it, i) => {
    const on = i === sel ? " on" : "";
    if (it.k === "cmd") {
      return `<button type="button" class="pal-it${on}" role="option" data-cle="c-${esc(it.c.t)}" data-i="${i}"><span class="ico">${ic(it.c.i, "s18")}</span>
        <span class="tx"><b>${esc(it.c.t)}</b>${it.c.s ? `<span>${esc(it.c.s)}</span>` : ""}</span></button>`;
    }
    if (it.k === "pers") {
      const p = it.p;
      return `<button type="button" class="pal-it${on}" role="option" data-cle="p-${Number(p.id) || 0}" data-i="${i}"><span class="mini rond">${p.photo ? `<img src="${posterSrc(p.photo)}" alt="" loading="lazy">` : ""}</span>
        <span class="tx"><b>${esc(p.nom)}</b><span>${esc([p.metier, (p.connu_pour || []).join(", ")].filter(Boolean).join(" · "))}</span></span></button>`;
    }
    const t = it.t;
    const etq = t.statut ? `<span class="etq ${t.rangement ? "" : t.statut}">${esc(etiquetteStatut(t))}</span>`
      : `<span class="etq" data-ajout="${i}" role="button" title="Ajouter à « À voir plus tard »">${ic("plus", "s16")}À voir</span>`;
    const lg = legendeCarte(t);
    return `<button type="button" class="pal-it${on}" role="option" data-cle="${cleDe(t)}" data-i="${i}"><span class="mini">${t.affiche ? `<img src="${posterSrc(t.affiche)}" alt="" loading="lazy">` : ""}</span>
      <span class="tx"><b>${esc(t.titre)}</b><span>${esc(lg.txt)}</span></span>${etq}</button>`;
  };
  const rendre = (groupes, attente = false) => {
    items = [];
    let html = "";
    for (const g of groupes) {
      if (!g.items.length) continue;
      html += `<div class="pal-g">${ic(g.i, "s16")}${esc(g.t)}</div>`;
      for (const it of g.items) { html += ligne(it, items.length); items.push(it); }
    }
    if (sel >= items.length) sel = 0;
    if (attente) html += `<div class="pal-g">${ic("sparkle", "s16")}Sur TMDB</div><div class="sk sk-l" aria-hidden="true"></div>`;
    majHtml(res, html || (champ.value.trim().length > 1 ? `<p class="muted petit" style="padding:12px 10px">Rien trouvé pour « ${esc(champ.value.trim())} ».</p>` : ""));
  };
  const majSel = () => {
    $$(".pal-it", res).forEach((b) => b.classList.toggle("on", Number(b.dataset.i) === sel));
    const b = res.querySelector(`.pal-it[data-i="${sel}"]`);
    if (b) b.scrollIntoView({ block: "nearest" });
  };

  /* Ta bibliothèque et les raccourcis répondent à chaque lettre ; TMDB est
     interrogé dès que la frappe s'arrête, et ses résultats s'ajoutent dessous. */
  let groupes = [], locaux = [], ext = Promise.resolve();
  const chercher = () => {
    const q = champ.value.trim();
    const nq = sansAccents(q);
    seq++;
    if (ctrl) ctrl.abort();
    const cmds = COMMANDES.filter((c) => (!c.si || c.si()) && (!nq || sansAccents(`${c.t} ${c.s || ""} ${c.mots || ""}`).includes(nq)))
      .slice(0, nq ? 4 : 6).map((c) => ({ k: "cmd", c }));
    const biblio = MaBiblio.titres || [];
    locaux = nq ? biblio.filter((t) => sansAccents(t.titre).includes(nq)).slice(0, 6)
      : biblio.filter((t) => t.statut === "en_cours" && !t.rangement).slice(0, 4);
    groupes = [
      { t: nq ? "Ta bibliothèque" : "En cours", i: "lib", items: locaux.map((t) => ({ k: "t", t })) },
      { t: "Raccourcis", i: "zap", items: cmds },
    ];
    sel = 0;
    const suite = q.length >= 2 && !!CT.tmdb;
    rendre(groupes, suite);
    if (suite) chercherBientot(); else ext = Promise.resolve();
  };
  const chercherBientot = plusTard(() => { ext = chercherTmdb(); }, 220);
  const chercherTmdb = async () => {
    const q = champ.value.trim();
    const my = seq;
    if (ferme || q.length < 2) return;
    ctrl = new AbortController();
    try {
      const [tm, pe] = await Promise.all([
        api(`/api/search?q=${encodeURIComponent(q)}`, { signal: ctrl.signal }),
        q.length >= 3 ? api(`/api/search/person?q=${encodeURIComponent(q)}`, { signal: ctrl.signal }).catch(() => ({ results: [] }))
          : Promise.resolve({ results: [] }),
      ]);
      if (my !== seq || ferme) return;
      const dejaLa = new Set(locaux.map(cleDe));
      const trouves = (tm.results || []).map(retenir).filter((t) => !dejaLa.has(cleDe(t))).slice(0, 8);
      groupes.push({ t: "Sur TMDB", i: "sparkle", items: trouves.map((t) => ({ k: "t", t })) });
      groupes.push({ t: "Personnes", i: "users", items: (pe.results || []).slice(0, 3).map((p) => ({ k: "pers", p })) });
      rendre(groupes);
    } catch (e) {
      if (e.name === "AbortError" || my !== seq || ferme) return;
      rendre(groupes);
      toastErr(e);
    }
  };
  if (!MaBiblio.titres) MaBiblio.charger().then(() => { if (!ferme) chercher(); }).catch(() => {});

  const attendreEtLancer = async () => {
    const my = seq;
    if (champ.value.trim().length < 2 || !CT.tmdb) return;
    await new Promise((r) => setTimeout(r, 230));   // la recherche part 220 ms après la frappe
    await ext;
    if (my === seq && !ferme && items.length) lancer(0);
  };
  const lancer = async (i, ajout = false) => {
    const it = items[i];
    if (!it) return;
    if (ajout && it.k === "t") {
      const b = res.querySelector(`[data-ajout="${i}"]`);
      if (await agir(it.t, "aVoir", b)) chercher();
      return;
    }
    await fermer();
    if (it.k === "cmd") it.c.f();
    else if (it.k === "pers") ouvrirPersonne(it.p.id);
    else ouvrirFiche(it.t);
  };
  res.addEventListener("click", (e) => {
    const plus = e.target.closest("[data-ajout]");
    const b = e.target.closest(".pal-it");
    if (b) lancer(Number(b.dataset.i), !!plus);
  });
  res.addEventListener("pointermove", (e) => {
    const b = e.target.closest(".pal-it");
    if (b && Number(b.dataset.i) !== sel) { sel = Number(b.dataset.i); majSel(); }
  });
  champ.addEventListener("input", chercher);
  champ.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!items.length) return;
      sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      majSel();
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (items.length) lancer(sel);
      else attendreEtLancer();                     // rien chez toi : le premier résultat de TMDB
    }
  });
  champ.value = texte;
  chercher();
  setTimeout(() => champ.focus(), 30);
}

document.addEventListener("click", (e) => {
  if (e.target.closest("[data-palette]")) { e.preventDefault(); ouvrirPalette(); }
  else if (e.target.closest("[data-nouvelle-liste]")) { e.preventDefault(); nouvelleListe(); }
});
