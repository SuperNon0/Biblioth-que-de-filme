/* =========================================================================
   Ciné — sections propres au site dans la page Paramètres commune.

   /parametres est la page du kit de la Passerelle (<div data-commun-parametres>) :
   Apparence, Mon compte, Écran d'accueil, Mes données, Claude, BotPanel,
   Journal, Version… sont dessinés par l'interface commune. Ciné y ajoute ses
   sections, déclarées côté serveur (panel/passerelle.py) et dessinées ici avec
   Commun.section(id, dessiner) :
     tmdb, plateformes (admins), page-accueil, affichage, entretien,
     personnes (admins).
   Chaque explication est dans une bulle « ? » ; tout s'enregistre dès que ça
   change (« Enregistré »).
   ========================================================================= */
"use strict";

BULLES.region = { t: "Pays des plateformes", d: "Le code du pays en 2 lettres (FR, BE, CA…) : les plateformes de streaming et les dates de sortie suivent ce pays." };
BULLES.langue = { t: "Langue des fiches", d: "La langue des résumés, titres et fiches venus de TMDB, écrite comme fr-FR (français) ou en-US (anglais)." };
BULLES.fuseau = { t: "Fuseau horaire", d: "Sert à savoir quel jour on est : un épisode est « diffusé » et une alerte part à minuit dans ce fuseau (ex. Europe/Paris)." };
BULLES.cle_tmdb = { t: "Clé API TMDB", d: "Gratuite sur themoviedb.org (Paramètres → API, clé « API Key (v3 auth) »). Elle remplit les fiches, la recherche et les suggestions. Une fois enregistrée, elle n'est plus affichée ici." };

const q = (cle) => `<button type="button" class="q" data-q="${cle}" aria-label="Aide">?</button>`;
const qTxt = (t, d) => `<button type="button" class="q" data-t="${esc(t)}" data-d="${esc(d)}" aria-label="Aide">?</button>`;

/* Après un changement qui touche toute la bibliothèque (réparer, remise à zéro). */
function apresGrandChangement() {
  MaBiblio.perimer();
  Accueil._perime = true;
  Profil._perime = true;
  signaler("titre", { lot: true });
  signaler("listes", {});
}

if (window.Commun) {
  /* ------------------------------------------------------------- TMDB */
  Commun.section("tmdb", (el, { valeurs, enregistrer }) => {
    const v = (cle, def) => (valeurs[cle] === undefined || valeurs[cle] === null || valeurs[cle] === "" ? def : valeurs[cle]);
    const cleOk = !!String(valeurs.tmdb_api_key || "").trim();
    el.innerHTML = `<form class="form" data-tmdb autocomplete="off">
        <div class="reg-sec"><label class="lbl" for="tm-cle">Clé API TMDB ${q("cle_tmdb")}</label>
          <input class="input" id="tm-cle" data-cle="tmdb_api_key" type="text" spellcheck="false"
            placeholder="${cleOk ? "Clé enregistrée : colle une autre clé pour la changer" : "Colle ta clé API (v3)"}"></div>
        <div class="reg-sec"><label class="lbl" for="tm-langue">Langue des fiches ${q("langue")}</label>
          <input class="input" id="tm-langue" data-cle="tmdb_language" value="${esc(v("tmdb_language", "fr-FR"))}"></div>
        <div class="reg-sec"><label class="lbl" for="tm-pays">Pays des sorties et des plateformes ${q("region")}</label>
          <input class="input" id="tm-pays" data-cle="tmdb_region" maxlength="2" value="${esc(v("tmdb_region", "FR"))}"></div>
        <div class="reg-sec"><label class="lbl" for="tm-fuseau">Fuseau horaire ${q("fuseau")}</label>
          <input class="input" id="tm-fuseau" data-cle="timezone" value="${esc(v("timezone", "Europe/Paris"))}"></div>
        <div class="reg-sec"><button type="button" class="btn pri" data-tester>${ic("check", "s18")}Tester la clé</button></div>
      </form>`;
    const form = el.querySelector("[data-tmdb]");
    const verifier = {
      tmdb_language: (x) => /^[a-z]{2}(-[A-Z]{2})?$/.test(x) || "La langue s'écrit comme fr-FR ou en-US.",
      tmdb_region: (x) => /^[A-Z]{2}$/.test(x) || "Le pays s'écrit en 2 lettres (ex. FR).",
      timezone: (x) => /^[A-Za-z_]+(\/[A-Za-z0-9_+-]+)*$/.test(x) || "Un fuseau s'écrit comme Europe/Paris.",
      tmdb_api_key: (x) => x.length >= 16 || "Cette clé semble trop courte.",
    };
    form.addEventListener("submit", (e) => e.preventDefault());
    form.addEventListener("change", async (e) => {
      const champ = e.target.closest("[data-cle]");
      if (!champ) return;
      const cle = champ.dataset.cle;
      let val = champ.value.trim();
      if (cle === "tmdb_region") val = val.toUpperCase();
      if (cle === "tmdb_api_key" && !val) return;   // vide : on garde la clé enregistrée
      const ok = verifier[cle](val);
      if (ok !== true) { toastErr(new Error(ok)); return; }
      try {
        await enregistrer({ [cle]: val });
        toast("Enregistré");
        if (cle === "tmdb_api_key") {
          champ.value = "";
          champ.placeholder = "Clé enregistrée : colle une autre clé pour la changer";
          CT.tmdb = true;
          $("#tmdb-bandeau")?.remove();
        } else champ.value = val;
      } catch (err) { toastErr(err); }
    });
    form.querySelector("[data-tester]").addEventListener("click", (e) => occupe(e.currentTarget, async () => {
      try {
        await api("/api/settings/tmdb-test", { method: "POST" });
        toast("La clé fonctionne");
      } catch (err) { toastErr(err); }
    }));
  });

  /* -------------------------------------------------------- plateformes */
  Commun.section("plateformes", async (el) => {
    el.innerHTML = `<label class="champ">${ic("search", "s18")}<input type="search" data-plats-q placeholder="Chercher une plateforme…" aria-label="Chercher une plateforme"></label>
      <div class="plats" data-plats>${squeletteLignes(5)}</div>`;
    const box = el.querySelector("[data-plats]");
    const champ = el.querySelector("[data-plats-q]");
    let toutes = [], mes = [];
    try {
      const [{ providers = [] }, reglages] = await Promise.all([api("/api/providers/all"), api("/api/settings")]);
      toutes = providers;
      mes = reglages.mes_plateformes || [];
    } catch (e) { box.innerHTML = erreurHtml(e); return; }
    const ensemble = () => new Set(mes.map((x) => canonPlatform(x).toLowerCase()));
    const rendre = () => {
      const qq = sansAccents(champ.value.trim());
      const m = ensemble();
      const liste = toutes.filter((p) => !qq || sansAccents(p.nom).includes(qq))
        .sort((a, b) => (m.has(b.nom.toLowerCase()) - m.has(a.nom.toLowerCase())));
      box.innerHTML = liste.length ? liste.map((p) => {
        const ty = platformType(p.nom);
        return `<label class="plat"><img src="${posterSrc(p.logo)}" alt="" loading="lazy">
          <span class="tx"><b>${esc(p.nom)}</b><span>${ty === "sub" ? "Abonnement" : ty === "buy" ? "Achat ou location" : "Streaming"}</span></span>
          <input type="checkbox" class="sw" data-plat="${esc(p.nom)}"${m.has(p.nom.toLowerCase()) ? " checked" : ""} aria-label="${esc(p.nom)}"></label>`;
      }).join("") : `<div class="vide">${ic("tv")}<b>Aucune plateforme ne correspond</b></div>`;
    };
    rendre();
    champ.addEventListener("input", plusTard(rendre, 120));
    box.addEventListener("change", async (e) => {
      const c = e.target.closest("[data-plat]");
      if (!c) return;
      const nom = c.dataset.plat;
      const apres = c.checked ? mes.concat([nom]) : mes.filter((x) => canonPlatform(x).toLowerCase() !== nom.toLowerCase());
      c.disabled = true;
      try {
        const r = await api("/api/settings", { method: "POST", body: { mes_plateformes: apres } });
        mes = r.mes_plateformes || apres;
        MES_PLATEFORMES = new Set(mes.map((x) => canonPlatform(x).toLowerCase()));
        toast(c.checked ? `${nom} ajouté à tes plateformes` : `${nom} retiré`);
      } catch (err) { c.checked = !c.checked; toastErr(err); }
      finally { c.disabled = false; }
    });
  });

  /* ---------------------------------------------------- page d'accueil */
  Commun.section("page-accueil", async (el) => {
    el.innerHTML = `<div class="reg-sec"><label class="reg-l"><span class="tx"><b>Carte « Reprendre » en tête ${qTxt("Carte « Reprendre »", "En haut de l'accueil, une grande carte pour reprendre la série en cours. Éteinte : les séries en cours forment une rangée comme les autres.")}</b></span>
        <input type="checkbox" class="sw" data-reprendre${PREFS.reprendre !== "rangee" ? " checked" : ""}></label></div>
      <div class="reg-sec"><div class="lbl-mono">Rangées ${qTxt("Rangées de l'accueil", "Allume ou éteins chaque rangée, et range-les avec les flèches. C'est propre à ton compte.")}</div>
        <div class="rg-ord" data-rangees>${squeletteLignes(4)}</div></div>
      <div class="reg-sec"><div class="lbl-mono">Ne plus me proposer ${qTxt("Ne plus me proposer", "Sur l'accueil et dans Découvrir : cacher tout ce qui est déjà dans ta bibliothèque, seulement ce que tu as vu, ou rien. Swipe ne montre jamais un titre que tu as déjà.")}</div>
        <div class="seg" data-masquer role="group">${MASQUER.map(([v, l]) => `<button type="button" data-v="${v}">${l}</button>`).join("")}</div>
        <button type="button" class="btn sm" data-ecartes>${ic("eyeoff", "s18")}Titres « Pas intéressé »</button></div>`;
    const seg = el.querySelector("[data-masquer]");
    const marquer = () => $$("[data-v]", seg).forEach((b) => { const on = b.dataset.v === PREFS.masquer; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
    marquer();
    seg.addEventListener("click", (e) => {
      const b = e.target.closest("[data-v]");
      if (b && b.dataset.v !== PREFS.masquer) enregistrerPrefs({ masquer: b.dataset.v }).then(marquer, marquer);
    });
    el.querySelector("[data-ecartes]").addEventListener("click", ouvrirEcartes);
    el.querySelector("[data-reprendre]").addEventListener("change", (e) =>
      enregistrerPrefs({ reprendre: e.target.checked ? "carte" : "rangee" }).catch(() => { e.target.checked = !e.target.checked; }));
    const box = el.querySelector("[data-rangees]");
    let noms = {};
    try {
      const { rangees } = await api("/api/prefs");
      noms = Object.fromEntries(rangees.map((r) => [r.id, r.nom]));
    } catch (e) { box.innerHTML = erreurHtml(e); return; }
    const rendre = () => {
      const r = PREFS.rangees || [];
      const f = document.activeElement && box.contains(document.activeElement) ? document.activeElement : null;
      const cible = f && f.closest(".rg") ? `.rg[data-i="${f.closest(".rg").dataset.i}"] ${f.hasAttribute("data-rg-on") ? "[data-rg-on]" : `[data-rg-dep="${f.dataset.rgDep}"]`}` : null;
      box.innerHTML = r.map((x, i) => `<div class="rg${x.on ? "" : " off"}" data-i="${i}">
          <input type="checkbox" class="sw" data-rg-on${x.on ? " checked" : ""} aria-label="Afficher « ${esc(noms[x.id] || x.id)} »">
          <span class="tx">${esc(noms[x.id] || x.id)}</span>
          <button type="button" class="fl" data-rg-dep="-1" aria-label="Monter"${i === 0 ? " disabled" : ""}>${ic("chevu", "s18")}</button>
          <button type="button" class="fl" data-rg-dep="1" aria-label="Descendre"${i === r.length - 1 ? " disabled" : ""}>${ic("chevd", "s18")}</button>
        </div>`).join("");
      if (cible) box.querySelector(cible)?.focus();
    };
    rendre();
    const sauver = plusTard(() => enregistrerPrefs({ rangees: PREFS.rangees }).catch(rendre), 450);
    box.addEventListener("click", (e) => {
      const fl = e.target.closest("[data-rg-dep]");
      if (!fl) return;
      const i = Number(fl.closest(".rg").dataset.i), j = i + Number(fl.dataset.rgDep);
      const r = PREFS.rangees.slice();
      if (j < 0 || j >= r.length) return;
      [r[i], r[j]] = [r[j], r[i]];
      PREFS.rangees = r;
      rendre();
      sauver();
    });
    box.addEventListener("change", (e) => {
      const sw = e.target.closest("[data-rg-on]");
      if (!sw) return;
      const i = Number(sw.closest(".rg").dataset.i);
      PREFS.rangees = PREFS.rangees.map((x, k) => (k === i ? { ...x, on: sw.checked } : x));
      sw.closest(".rg").classList.toggle("off", !sw.checked);
      sauver();
    });
  });

  /* --------------------------------------------------------- affichage */
  Commun.section("affichage", (el) => {
    const seg = (cle, choix) => `<div class="seg" data-pref="${cle}" role="group">${choix.map(([v, t]) =>
      `<button type="button" data-v="${v}" class="${PREFS[cle] === v ? "on" : ""}" aria-pressed="${PREFS[cle] === v}">${t}</button>`).join("")}</div>`;
    el.innerHTML = `<div class="reg-sec"><div class="lbl-mono">Taille des affiches ${qTxt("Taille des affiches", "Sur téléphone : 4, 3 ou 2 affiches par ligne. Sur grand écran, autant qu'il en tient.")}</div>
        ${seg("affiche", [["s", "Petites"], ["m", "Moyennes"], ["l", "Grandes"]])}</div>
      <div class="reg-sec"><label class="reg-l"><span class="tx"><b>Titres sous les affiches ${qTxt("Titres sous les affiches", "Le titre et l'année sous chaque affiche. Éteint : seulement les affiches.")}</b></span>
        <input type="checkbox" class="sw" data-legendes${PREFS.legendes ? " checked" : ""}></label></div>
      <div class="reg-sec"><div class="lbl-mono">Bibliothèque ${qTxt("Affichage de la bibliothèque", "En grille d'affiches, en liste avec plus de détails, ou en rangées par statut (en cours, à voir, vus).")}</div>
        ${seg("vue_biblio", [["grille", "Grille"], ["liste", "Liste"], ["rangees", "Rangées"]])}</div>`;
    el.addEventListener("click", (e) => {
      const b = e.target.closest("[data-pref] [data-v]");
      if (!b) return;
      const s = b.closest("[data-pref]"), cle = s.dataset.pref;
      if (PREFS[cle] === b.dataset.v) return;
      const marquer = () => $$("[data-v]", s).forEach((x) => { const on = x.dataset.v === PREFS[cle]; x.classList.toggle("on", on); x.setAttribute("aria-pressed", on); });
      if (cle === "vue_biblio" && typeof Biblio !== "undefined") Biblio.vue = b.dataset.v;
      enregistrerPrefs({ [cle]: b.dataset.v }).then(marquer, marquer);
    });
    el.querySelector("[data-legendes]").addEventListener("change", (e) =>
      enregistrerPrefs({ legendes: e.target.checked }).catch(() => { e.target.checked = !e.target.checked; }));
  });

  /* --------------------------------------------------------- entretien */
  Commun.section("entretien", (el) => {
    el.innerHTML = `<div class="reg-sec"><div class="lbl-mono">Réparer les données ${qTxt("Réparer les données", "Cherche les films « vus » sans visionnage et les compteurs d'épisodes faux, puis les corrige. Rien n'est supprimé.")}</div>
        <button type="button" class="btn pri" data-reparer>${ic("wrench", "s18")}Réparer les données</button></div>
      <div class="reg-sec"><div class="lbl-mono">Tout remettre à zéro ${qTxt("Tout remettre à zéro", "Efface ta bibliothèque : titres, épisodes vus, listes, alertes et journal, les personnes suivies et les titres « Pas intéressé ». Les listes « À voir » et « Favoris » restent, vides. Une sauvegarde de la base est faite d'abord sur le serveur.")}</div>
        <button type="button" class="btn dn" data-zero>${ic("trash", "s18")}Tout remettre à zéro</button></div>`;
    el.querySelector("[data-reparer]").addEventListener("click", (e) => occupe(e.currentTarget, async () => {
      try {
        const { fixes = {} } = await api("/api/repair", { method: "POST", body: { simulation: true } });
        const f = fixes.films_vu_sans_visionnage || 0, ep = fixes.episodes_incoherents || 0;
        if (!f && !ep) { toast("Tout est en ordre : rien à corriger."); return; }
        const ok = await confirmer("Corriger ces incohérences ?", { ok: "Corriger",
          detail: `${pluriel(f, "film « vu » sans visionnage", "films « vus » sans visionnage")}, ${pluriel(ep, "épisode au compteur faux", "épisodes au compteur faux")}. Rien n'est supprimé.` });
        if (!ok) return;
        const r = await api("/api/repair", { method: "POST", body: {} });
        const fx = r.fixes || {};
        toast(`Corrigé : ${pluriel((fx.films_vu_sans_visionnage || 0) + (fx.episodes_incoherents || 0), "élément")}`);
        apresGrandChangement();
      } catch (err) { toastErr(err); }
    }));
    el.querySelector("[data-zero]").addEventListener("click", async (e) => {
      const b = e.currentTarget;
      const ok = await Encre.confirmer("Effacer toute ta bibliothèque ?", { ok: "Tout effacer", danger: true,
        titre: "Tout remettre à zéro",
        detail: "Titres, épisodes vus, listes, alertes, journal, personnes suivies et titres « Pas intéressé » de ton compte. Une sauvegarde de la base est faite d'abord sur le serveur ; sans elle, rien n'est effacé." });
      if (!ok) return;
      await occupe(b, async () => {
        try {
          await api("/api/reset", { method: "POST" });
          toast("Bibliothèque remise à zéro");
          apresGrandChangement();
        } catch (err) { toastErr(err); }
      });
    });
  });

  /* --------------------------------------------------------- personnes */
  Commun.section("personnes", async (el) => {
    el.innerHTML = `<div class="liste-r" data-personnes>${squeletteLignes(3)}</div>`;
    const box = el.querySelector("[data-personnes]");
    let d;
    try { d = await api("/api/comptes"); } catch (e) { box.innerHTML = erreurHtml(e); return; }
    const comptes = d.comptes || [];
    if (!comptes.length) { box.outerHTML = `<div class="vide">${ic("users")}<b>Personne pour l'instant</b></div>`; return; }
    box.innerHTML = comptes.map((c) => {
      const nom = c.nom || c.email;
      const sous = [c.nom ? c.email : "", pluriel(c.titres || 0, "titre"), c.admin ? "admin" : "",
        c.passerelle || !d.passerelle_connue ? "" : "n'a plus accès"].filter(Boolean).join(" · ");
      const peut = !c.moi && !c.admin && d.en_tant_que !== c.id;
      return `<div class="li"><span class="li-ic${c.moi ? " acc" : ""}">${ic(c.admin ? "shield" : "user")}</span>
        <span class="tx">${esc(nom)}${c.moi ? " (toi)" : ""}<small>${esc(sous)}</small></span>
        ${peut ? `<button type="button" class="ib" data-plus-compte="${c.id}" aria-label="Plus d'actions pour ${esc(nom)}">${ic("dots")}</button>` : ""}</div>`;
    }).join("");
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-plus-compte]");
      if (!b) return;
      const c = comptes.find((x) => String(x.id) === b.dataset.plusCompte);
      Encre.menu(b, [{ icone: "eye", texte: "Voir en tant que", action: () => voirEnTantQue(c) }], { titre: c.nom || c.email });
    });
  });
}

/* « Voir en tant que » : Ciné s'affiche comme cette personne le voit. */
async function voirEnTantQue(c) {
  try {
    await api(`/api/comptes/${c.id}/impersonate`, { method: "POST" });
    location.href = "/";
  } catch (err) { toastErr(err); }
}

/* Paramètres n'a rien à dessiner côté Ciné : la page commune s'en charge. */
Pages.parametres = { afficher() {} };
