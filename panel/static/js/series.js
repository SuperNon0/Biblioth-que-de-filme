/* =========================================================================
   Ciné — suivre une série : la mettre de côté ou l'abandonner, « J'en ai vu
   plusieurs » (combien, et quand), cocher un épisode en le glissant, et une
   idée quand elle est finie (« Tu as fini Suits. Et maintenant ? »).
   Le rangement ne touche à rien de ce qui est vu : une série de côté quitte
   « Reprendre » pour « À reprendre un jour ». Le serveur y met aussi, tout
   seul, une série sans épisode vu depuis deux mois ; un épisode de plus la
   ramène.
   ========================================================================= */
"use strict";

/* --------------------------------------------- de côté, abandonnée, reprise */
/* Ce qu'on peut faire d'une série en cours : [état, icône, texte]. */
function choixRangement(t) {
  if (t.type !== "serie" || !t.lid || t.statut !== "en_cours") return [];
  if (t.rangement === "abandon") return [["actif", "play", "Reprendre cette série"]];
  if (t.rangement) return [["actif", "play", "Remettre dans « Reprendre »"], ["abandon", "x", "Abandonner cette série"]];
  return [["cote", "pause", "Mettre de côté"], ["abandon", "x", "Abandonner cette série"]];
}
const MSG_RANGEMENT = {
  cote: "Mise de côté : elle t'attend dans « À reprendre un jour »",
  abandon: "Série abandonnée. Tes épisodes vus restent comptés",
  actif: "De retour dans « Reprendre »",
};
async function rangerSerie(t, etat) {
  const r = await api(`/api/library/${t.lid}?etat=fiche`, { method: "PATCH", body: { rangement: etat } });
  return finirAction(t, r, MSG_RANGEMENT[etat]);
}

/* ---------------------------------------- « J'en ai vu plusieurs » */
/* Combien d'épisodes, et quand : la suite se coche en une fois, à la bonne date.
   L'aperçu (« S3 · É4 → É8 ») vient des mêmes règles que le serveur. */
const HIER = () => { const d = new Date(); d.setDate(d.getDate() - 1); return isoLocal(d); };
function plageEpisodes(eps) {
  const a = eps[0], b = eps[eps.length - 1];
  if (!a) return "";
  if (a === b) return codeEp(a.saison, a.numero);
  return a.saison === b.saison ? `${codeEp(a.saison, a.numero)} → É${b.numero}` : `${codeEp(a.saison, a.numero)} → ${codeEp(b.saison, b.numero)}`;
}
function ouvrirPlusieurs(t) {
  const P = { eps: null, n: 3, quand: "soir", jour: HIER() };
  const f = feuille({
    titre: "J'en ai vu plusieurs", classe: "plusieurs",
    html: `<p class="muted petit plu-t">${esc(t.titre)}</p>
      <div class="plu-n"><button type="button" class="ib" data-plu="-1" aria-label="Un de moins">${ic("minus")}</button>
        <span class="plu-c"><b aria-live="polite"></b><span></span></span>
        <button type="button" class="ib" data-plu="1" aria-label="Un de plus">${ic("plus")}</button></div>
      <p class="plu-a"></p>
      <div class="seg" role="group" aria-label="Quand"><button type="button" data-quand="soir">Ce soir</button><button type="button" data-quand="hier">Hier soir</button><button type="button" data-quand="jour">Un autre jour</button></div>
      <div class="plu-j" hidden><label class="lbl" for="plu-jour">Quel jour ?</label><input class="input" id="plu-jour" type="date" max="${isoLocal()}" value="${P.jour}"></div>
      <button type="button" class="btn pri w q-grand" data-plu-ok disabled></button>`,
  });
  const champ = $("#plu-jour", f.el), ok = $("[data-plu-ok]", f.el);
  const jour = () => (P.quand === "soir" ? isoLocal() : P.quand === "hier" ? HIER() : P.jour);
  const rendre = () => {
    const max = P.eps ? P.eps.length : 0;
    if (P.eps) P.n = Math.max(1, Math.min(P.n, max));
    $(".plu-c b", f.el).textContent = P.eps ? P.n : "…";
    $(".plu-c span", f.el).textContent = P.n > 1 ? "épisodes" : "épisode";
    $('[data-plu="-1"]', f.el).disabled = !P.eps || P.n <= 1;
    $('[data-plu="1"]', f.el).disabled = !P.eps || P.n >= max;
    $$("[data-quand]", f.el).forEach((b) => {
      const on = b.dataset.quand === P.quand;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
    $(".plu-j", f.el).hidden = P.quand !== "jour";
    if (!P.eps) return;
    const eps = P.eps.slice(0, P.n);
    const duree = eps.reduce((a, e) => a + (e.duree || DUREE_EP_DEFAUT), 0);
    $(".plu-a", f.el).innerHTML = `<b>${esc(plageEpisodes(eps))}</b> · environ ${fmtDuree(duree)}<br>${esc(fmtJour(jour()))}`;
    ok.disabled = !P.jour && P.quand === "jour";
    ok.innerHTML = `${ic("checks", "s18")}Marquer ${pluriel(P.n, "épisode vu", "épisodes vus")}`;
  };
  rendre();
  (async () => {
    try {
      const F = normFiche(await api(`/api/title/${t.lid}?leger=1`));
      if (f.ferme) return;
      const eps = F.saisons.flatMap((s) => s.episodes || []).filter(estDiffuse);
      const restent = eps.filter((e) => !e.vu);
      const maxi = Math.max(0, ...eps.map((e) => e.nb_vues || 0));
      const moins = eps.filter((e) => (e.nb_vues || 0) < maxi);
      P.eps = restent.length ? restent : moins.length ? moins : eps;      // rien de neuf : on la revoit
      if (!P.eps.length) { f.corps.innerHTML = videHtml("tv", "Aucun épisode à marquer", "Aucun épisode diffusé n'est connu pour cette série."); return; }
      rendre();
    } catch (e) { if (!f.ferme) f.corps.innerHTML = erreurHtml(e); }
  })();
  champ.addEventListener("input", () => { P.jour = champ.value; rendre(); });
  f.el.addEventListener("click", (e) => {
    const pas = e.target.closest("[data-plu]");
    if (pas) { P.n += Number(pas.dataset.plu); vibrer(5); rendre(); return; }
    const q = e.target.closest("[data-quand]");
    if (q) { P.quand = q.dataset.quand; rendre(); if (P.quand === "jour") champ.focus(); return; }
    if (!e.target.closest("[data-plu-ok]")) return;
    occupe(ok, async () => {
      try {
        const avant = t.statut, j = jour();
        const r = await api(`/api/title/${t.lid}/suite?etat=fiche`, { method: "POST", body: { nombre: P.n, date: j } });
        const [s, n] = r.premier, [s2, n2] = r.dernier;
        await f.fermer();
        const quand = P.quand === "soir" ? "ce soir" : P.quand === "hier" ? "hier soir" : `le ${fmtDate(j)}`;
        await finirAction(t, r, `${pluriel(r.touches, "épisode vu", "épisodes vus")} ${quand} : ${plageEpisodes([{ saison: s, numero: n }, { saison: s2, numero: n2 }].slice(0, r.touches > 1 ? 2 : 1))}`, { avant });
        vibrer(12);
      } catch (err) { toastErr(err); }
    });
  });
  return f;
}

/* ----------------------------------- « Tu as fini Suits. Et maintenant ? » */
/* Après le dernier épisode : trois séries qui lui ressemblent, d'abord celles de
   « À voir plus tard ». Rien pour une série qui continue (un épisode est annoncé) :
   elle reviendra dans « Reprendre ».
   Vraiment terminée (TMDB : plus de tournage), elle se fête : confettis du hub et
   temps passé avec elle. Sinon, on est seulement à jour. */
/* fait = { dit, message, jeton } : le message de l'action et son « Annuler »
   passent dans la feuille, sinon ils couvriraient les affiches. */
async function proposerSuite(t, avant, fait = {}) {
  if (t.type !== "serie" || !t.lid || t.statut !== "vu" || avant === "vu" || t.a_venir || t.prochaine_diffusion) return;
  let r;
  try { r = await api(`/api/title/${t.lid}/et-maintenant`); }
  catch (_) { return; }                 // une idée en plus, pas une action : pas d'erreur à montrer
  const { results = [], finie = false, temps = {} } = r;
  if (!results.length && !finie) return;
  // Le menu d'où vient l'action finit de se fermer ; un autre ouvert entre-temps passe avant.
  for (let i = 0; i < 6 && $(".feuille:not(.sort), .pop"); i++) await new Promise((r) => setTimeout(r, 150));
  if ($(".feuille:not(.sort), .pop") || t.statut !== "vu") return;
  if (fait.dit) fait.dit.fermer();
  const semblables = !results.length ? "" : `<p class="muted petit plu-t">${finie ? "" : `Tu es à jour dans « ${esc(t.titre)} ». `}${results.length > 1 ? "Ces séries lui ressemblent." : "Cette série lui ressemble."}</p>
      <div class="grille ens-g">${htmlCartes(results)}</div>`;
  const f = feuille({
    titre: finie ? `Tu as fini «&nbsp;${esc(t.titre)}&nbsp;»` : "Et maintenant ?", classe: "ensuite",
    html: `${finie ? `<div class="fin-s"><b data-nombre>${esc(temps.texte || "")}</b><span>avec eux, en ${pluriel(temps.episodes || 0, "épisode")}</span></div>
        ${results.length ? `<h3 class="fi-h3">Et maintenant ?</h3>` : ""}` : ""}
      ${semblables}
      ${fait.jeton ? `<div class="ens-d"><span class="muted petit">${esc(fait.message)}</span><button type="button" class="btn sm" data-defaire>${ic("undo", "s16")}Annuler</button></div>` : ""}`,
  });
  // La feuille est montée : les confettis partent de son titre.
  if (finie) setTimeout(() => { if (!f.ferme) animer("confettis", innerWidth / 2, f.el.getBoundingClientRect().top + 40); }, 260);
  f.el.addEventListener("click", (e) => {
    const d = e.target.closest("[data-defaire]");
    if (d) {
      occupe(d, async () => {
        try { await defaire(fait.jeton, t); await f.fermer(); toast("Annulé"); }
        catch (err) { toastErr(err); }
      });
      return;
    }
    const po = e.target.closest(".po[data-k]");
    const s = po && !e.target.closest("[data-more]") && TITRES.get(po.dataset.k);
    if (!s) return;
    e.preventDefault();
    f.fermer().then(() => ouvrirFiche(s));
  });
}

/* ------------------------------------------------ cocher en glissant */
/* Glisser un épisode vers la droite fait comme sa case ; vers la gauche, son
   menu s'ouvre. Le défilement reste au navigateur (touch-action: pan-y), et le
   bord gauche de l'écran au geste « retour » du téléphone. */
function glisserEpisodes(racine, { cocher, menu }) {
  const DEBUT = 12, SEUIL = 64, MAX = 96;
  let g = null;
  const remettre = (el) => {
    el.classList.remove("glisse", "pret");
    el.style.removeProperty("--dx");
    delete el.dataset.sens;
    delete el.dataset.mot;
  };
  racine.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "mouse" || e.button !== 0 || g) return;
    const el = e.target.closest(".ep[data-s]:not(.futur)");
    if (!el || e.clientX < 24 || e.target.closest("[data-ck], [data-ep-menu]")) return;
    g = { el, id: e.pointerId, x0: e.clientX, y0: e.clientY, dx: 0, parti: false };
  });
  racine.addEventListener("pointermove", (e) => {
    if (!g || e.pointerId !== g.id) return;
    const dx = e.clientX - g.x0, dy = e.clientY - g.y0;
    if (!g.parti) {
      if (Math.abs(dy) > DEBUT && Math.abs(dy) > Math.abs(dx)) { g = null; return; }
      if (Math.abs(dx) < DEBUT || Math.abs(dx) < Math.abs(dy) * 1.4) return;
      g.parti = true;
      g.el.classList.add("glisse");
      try { racine.setPointerCapture(g.id); } catch (_) { /* pointeur déjà levé */ }
    }
    const pret = Math.abs(dx) >= SEUIL;
    if (pret && !g.el.classList.contains("pret")) vibrer(8);
    g.dx = dx;
    g.el.classList.toggle("pret", pret);
    g.el.dataset.sens = dx > 0 ? "d" : "g";
    g.el.dataset.mot = dx < 0 ? "Menu" : $('[data-ck][aria-pressed="true"]', g.el) ? "Un de moins" : "Vu";
    g.el.style.setProperty("--dx", `${Math.max(-MAX, Math.min(MAX, dx * 0.85)).toFixed(1)}px`);
  });
  const fin = (e) => {
    if (!g || e.pointerId !== g.id) return;
    const { el, dx, parti } = g;
    g = null;
    if (!parti) return;
    remettre(el);
    // Le doigt levé ne doit pas aussi déplier l'épisode.
    const avaler = (ev) => { ev.preventDefault(); ev.stopPropagation(); };
    racine.addEventListener("click", avaler, { capture: true, once: true });
    setTimeout(() => racine.removeEventListener("click", avaler, true), 60);
    if (e.type === "pointercancel" || Math.abs(dx) < SEUIL) return;
    if (dx > 0) cocher(el); else menu(el);
  };
  racine.addEventListener("pointerup", fin);
  racine.addEventListener("pointercancel", fin);
}
