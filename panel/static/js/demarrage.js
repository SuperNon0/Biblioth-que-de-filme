/* =========================================================================
   cinéthèque — démarrage, chargé en dernier : historique (bouton retour),
   préférences, première page d'après l'adresse, données de fond et
   service worker (hors ligne). Une erreur au démarrage n'aboutit jamais à un
   écran vide : bandeau « Connexion à rafraîchir » avec un bouton « Recharger ».
   ========================================================================= */
"use strict";

try {
  Couches.init();
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  appliquerPrefs();

  {
    const { page, sous } = lireHash();
    Nav.aller(page || "accueil", { sous });
  }

  chargerMesPlateformes();
  afficherVersion();
  majSideListes();
  // Ma bibliothèque (compteur du menu, recherche Ctrl K) : quand le navigateur souffle.
  (window.requestIdleCallback || ((f) => setTimeout(f, 1200)))(() => MaBiblio.charger().catch(() => {}));

  // « Voir en tant que » : revenir à son propre compte.
  $("#imp-stop")?.addEventListener("click", (e) => occupe(e.currentTarget, async () => {
    try {
      await api("/api/impersonate/stop", { method: "POST" });
      await purgeShell();
      location.reload();
    } catch (err) { toastErr(err); }
  }));
  window.CT_DEMARRE = true;
} catch (err) {
  console.error(err);
  bandeauReconnexion();
}

/* ------------------------------------------------- connexion et retour */
/* Page vide : aucune page affichée, ou la page affichée n'a aucun contenu. */
function pageVide() {
  if (!window.CT_DEMARRE) return true;
  const p = document.querySelector(".page.on");
  return !p || !p.textContent.trim();
}

let derniereVerif = 0;
/* Retour dans l'appli (iPhone : après la connexion dans la feuille Safari, ou
   page reprise en mémoire) : si la page est vide ou si la connexion n'est plus
   bonne, on recharge la page entière. */
async function verifierAuRetour(force = false) {
  if (pageVide()) { reloadForLogin(); return; }
  if (!force && Date.now() - derniereVerif < 15000) return;
  derniereVerif = Date.now();
  if ((await sessionValide()) === false) reloadForLogin();
}

addEventListener("pageshow", (e) => { if (e.persisted) verifierAuRetour(true); });
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") verifierAuRetour();
});

/* Démarrage réussi et connexion confirmée : le garde-fou de rechargement est
   remis à zéro, et le service worker garde la page pour le mode hors ligne. */
async function apresDemarrage() {
  if (!window.CT_DEMARRE || (await sessionValide()) !== true) return;
  try { sessionStorage.removeItem("ct-reload"); } catch (_) { /* privé */ }
  if (!("serviceWorker" in navigator)) return;
  try {
    await navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" });
    const sw = await navigator.serviceWorker.ready;
    sw.active?.postMessage({ type: "garder-page" });
  } catch (_) { /* service worker indisponible : pas de mode hors ligne */ }
}
if (document.readyState === "complete") apresDemarrage();
else addEventListener("load", apresDemarrage);
