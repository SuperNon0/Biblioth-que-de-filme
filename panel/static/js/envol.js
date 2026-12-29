/* =========================================================================
   Ciné — l'affiche devient la fiche : celle qu'on a touchée vole jusqu'à sa
   place dans la fiche, et y retourne quand on revient.
   Le mouvement est celui du hub (Anim.deployer) : ici, on lui dit seulement
   d'où part l'affiche et où elle se pose. Sans lui, avec « Moins
   d'animations », ou quand l'affiche n'est plus à l'écran, la fiche s'ouvre et
   se ferme comme avant.
   ========================================================================= */
"use strict";

const SEL_CARTE = ".po, .lt, .ag-it, .ord, .res, .e";
const SEL_AFFICHE = ".po-img, .mini, .aff";
const rayonDe = (el) => parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0;
/* Une affiche chargée et bien visible, ou null. */
function afficheVisible(boite) {
  const img = boite && boite.querySelector("img");
  if (!img || !img.complete || !img.naturalWidth) return null;
  const r = boite.getBoundingClientRect();
  return r.width > 8 && r.bottom > 24 && r.top < innerHeight - 24 && r.right > 12 && r.left < innerWidth - 12 ? boite : null;
}

/* fiche : l'élément .fiche ; depuis : la carte (ou la ligne) touchée ; t : son
   titre. Rend { arriver, repartir } ; repartir() dit si l'affiche s'envole. */
function envolAffiche(fiche, depuis, t) {
  let vol = null;                 // l'affiche en l'air : { el, o }

  /* La carte touchée ; redessinée entre-temps, celle du même titre si une seule est à l'écran. */
  function depart() {
    if (depuis && depuis.isConnected) {
      const c = depuis.closest(SEL_CARTE) || depuis;
      return afficheVisible(c.matches(SEL_AFFICHE) ? c : c.querySelector(SEL_AFFICHE));
    }
    if (!depuis) return null;
    const memes = $$(`[data-k="${cleDe(t)}"]`).filter((c) => !fiche.contains(c)).map((c) => afficheVisible(c.querySelector(SEL_AFFICHE))).filter(Boolean);
    return memes.length === 1 ? memes[0] : null;
  }

  function poser(v) {
    if (vol !== v) return;
    vol = null;
    if (v.el.anFin) v.el.anFin();         // rend l'affiche de départ à la page
    v.el.remove();
    fiche.classList.remove("envol");
  }

  function lancer(de) {
    const place = $(".fi-head .aff", fiche);
    if (!place || !place.querySelector("img")) return null;
    const r = place.getBoundingClientRect();
    if (r.bottom < 40 || r.top > innerHeight) return null;          // la fiche a défilé : sa place n'est plus à l'écran
    const el = document.createElement("div"), img = de.querySelector("img").cloneNode();
    img.removeAttribute("loading");
    img.decoding = "sync";
    el.className = "fi-vol";
    el.setAttribute("aria-hidden", "true");
    Object.assign(el.style, { left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px`, borderRadius: `${rayonDe(place)}px` });
    el.append(img);
    document.body.append(el);
    fiche.classList.add("envol");
    return { el, o: Anim.deployer(el, de, { rayon: rayonDe(de), rayonFin: rayonDe(place) }) };
  }

  const possible = () => window.Anim && Anim.deployer && !mouvementReduit();
  return {
    arriver() {
      const de = possible() && depart();
      if (!de) return;
      fiche.classList.add("depuis");      // la fiche apparaît sur place : c'est l'affiche qui bouge
      const v = vol = lancer(de);
      if (v) Promise.all(v.el.getAnimations().map((a) => a.finished)).then(() => poser(v), () => poser(v));
    },
    repartir() {
      let v = vol;                        // refermée en plein vol : elle fait demi-tour
      if (!v) {
        const de = possible() && depart();
        v = vol = de ? lancer(de) : null;
      }
      if (!v) return false;
      v.o.fermer().then(() => poser(v));
      return true;
    },
  };
}
