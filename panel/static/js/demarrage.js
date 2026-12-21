/* =========================================================================
   Ciné — démarrage, chargé en dernier : historique (bouton retour),
   préférences d'affichage, première page d'après l'adresse, données de fond.
   Couleur, thème, service worker et page Paramètres : interface commune
   (/commun/v1/commun.js), qui démarre juste après.
   ========================================================================= */
"use strict";

Couches.init();
if ("scrollRestoration" in history) history.scrollRestoration = "manual";
appliquerPrefs();

if (SUR_PARAMETRES) {
  Nav.aller("parametres", { url: false });
} else {
  const { page, sous } = lireHash();
  Nav.aller(page || "accueil", { sous });
}

chargerMesPlateformes();
majMesListes();
// Ma bibliothèque (nombre de titres de la barre, palette « Chercher un titre ») : quand le navigateur souffle.
(window.requestIdleCallback || ((f) => setTimeout(f, 1200)))(() => MaBiblio.charger().catch(() => {}));

// « Voir en tant que » : revenir à son propre compte.
$("#imp-stop")?.addEventListener("click", (e) => occupe(e.currentTarget, async () => {
  try {
    await api("/api/impersonate/stop", { method: "POST" });
    location.reload();
  } catch (err) { toastErr(err); }
}));
