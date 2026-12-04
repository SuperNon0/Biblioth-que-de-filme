/* Service worker de cinéthèque (PWA).
   RÉSEAU D'ABORD : chaque page et chaque fichier viennent du serveur ; la copie
   locale ne sert que hors ligne. Ainsi une mise à jour se voit tout de suite,
   jamais un vieux JS. Les appels /api/ et /media/, les adresses de la
   passerelle (/outpost.goauthentik.io/) et les icônes ne sont jamais mis en
   cache. Le nom de la copie suit la version du site et l'empreinte du contenu
   des fichiers (posé par le serveur) : chaque mise à jour efface l'ancienne. */
const CACHE = "cinetheque-__VERSION__";

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin ||
      url.pathname.startsWith("/api/") || url.pathname.startsWith("/media/") ||
      url.pathname.startsWith("/outpost.goauthentik.io/") || url.pathname.startsWith("/mcp") ||
      url.pathname.startsWith("/apple-touch-icon") || url.pathname.startsWith("/icones/")) {
    return;
  }
  e.respondWith((async () => {
    try {
      const resp = await fetch(e.request);
      // Jamais d'erreur ni de redirection (page de connexion de la passerelle) en cache.
      if (resp && resp.ok && resp.type === "basic" && !resp.redirected) {
        const copie = resp.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copie)).catch(() => {});
      }
      return resp;
    } catch (err) {
      // Hors ligne : la dernière copie, ou la page d'accueil pour une navigation.
      const cache = await caches.open(CACHE);
      const copie = await cache.match(e.request) ||
        (e.request.mode === "navigate" ? await cache.match("/") : undefined);
      if (copie) return copie;
      throw err;
    }
  })());
});
