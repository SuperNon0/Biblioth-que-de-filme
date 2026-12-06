/* Service worker de cinéthèque (PWA).

   PAGES (navigations) : le service worker ne s'en mêle PAS tant que le
   téléphone est en ligne. Le navigateur charge la page lui-même, comme sans
   service worker : la redirection vers la connexion de la passerelle
   (auth.super-nono.cc) puis le retour par /outpost.goauthentik.io/callback se
   passent normalement. Avant la v30.1, le service worker répondait lui-même
   aux navigations (respondWith(fetch(…))) : après une connexion expirée,
   l'appli de l'écran d'accueil de l'iPhone restait sur une page blanche.
   Hors ligne seulement, il sert la dernière page gardée.

   La copie de la page pour le hors-ligne est faite à part, à la demande de la
   page une fois qu'elle a démarré connectée (message « garder-page »), et
   seulement si la réponse est une vraie page du site : 200, même adresse, sans
   redirection, HTML non vide.

   FICHIERS (CSS, JS, polices) : réseau d'abord, copie locale hors ligne. Jamais
   d'erreur, de redirection, de réponse opaque ou vide en cache.

   Jamais interceptés : autres adresses que le site, /outpost.goauthentik.io/,
   /api/, /media/, /mcp, /acces, /sw.js, /sante, /logout, les icônes.
   Le nom de la copie suit la version du site et l'empreinte du contenu des
   fichiers (posé par le serveur) : chaque mise à jour efface l'ancienne. */
const CACHE = "cinetheque-__VERSION__";
const REVISION = "30.1-reconnexion";  // change le fichier même si l'empreinte ne bouge pas

const IGNORES = ["/outpost.goauthentik.io/", "/api/", "/media/", "/mcp", "/acces",
  "/sw.js", "/sante", "/logout", "/apple-touch-icon", "/icones/", "/favicon",
  "/manifest.webmanifest", "/.well-known/", "/oauth"];

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (e) => {
  // Toutes les anciennes copies sont effacées : une page blanche ou une page de
  // connexion gardée par une version précédente disparaît avec elles.
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => caches.open(CACHE))
      .then((c) => c.delete("/"))  // la page sera regardée à nouveau au démarrage
      .catch(() => {})
      .then(() => self.clients.claim())
  );
});

/* Une réponse digne d'être gardée : vraie réponse du site, ni erreur, ni
   redirection, ni réponse opaque, ni vide. */
function gardable(resp) {
  return !!resp && resp.ok && resp.status === 200 && resp.type === "basic" &&
    !resp.redirected && resp.url && new URL(resp.url).origin === self.location.origin &&
    resp.headers.get("content-length") !== "0";
}

async function garderPage() {
  try {
    const resp = await fetch("/", { credentials: "same-origin", redirect: "manual",
      cache: "no-store", headers: { Accept: "text/html" } });
    if (!gardable(resp)) return;
    if (!(resp.headers.get("content-type") || "").includes("text/html")) return;
    const texte = await resp.clone().text();
    // Seulement la page de l'appli (pas la page « Connexion requise » ni un écran d'accès).
    if (texte.length < 1000 || !texte.includes('id="ct-config"')) return;
    const cache = await caches.open(CACHE);
    await cache.put("/", new Response(texte, {
      status: 200, headers: { "Content-Type": "text/html; charset=utf-8" } }));
  } catch (_) { /* hors ligne ou refus : on garde l'ancienne copie */ }
}

self.addEventListener("message", (e) => {
  if (e.data && e.data.type === "garder-page") e.waitUntil(garderPage());
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin ||
      IGNORES.some((p) => url.pathname.startsWith(p))) {
    return;
  }

  if (req.mode === "navigate") {
    // En ligne : le navigateur s'en occupe, sans nous (pas de respondWith).
    if (self.navigator.onLine !== false) return;
    // Hors ligne : la dernière page gardée ; sinon, l'erreur normale du navigateur.
    e.respondWith(caches.open(CACHE)
      .then((c) => c.match("/"))
      .then((copie) => copie || fetch(req)));
    return;
  }

  e.respondWith((async () => {
    let resp;
    try {
      resp = await fetch(req);
    } catch (err) {
      // Hors ligne : la dernière copie de ce fichier.
      const copie = await caches.match(req, { cacheName: CACHE });
      if (copie) return copie;
      throw err;
    }
    if (gardable(resp)) {
      const copie = resp.clone();
      caches.open(CACHE).then((c) => c.put(req, copie)).catch(() => {});
    }
    return resp;
  })());
});
