// Service worker de la app Pulso Hídrico.
// Regla: SIEMPRE primero la red, para que la app enseñe lo último publicado sin reinstalar.
// La copia guardada solo se usa si no hay conexión, y la página lo avisa (app.js).
const COPIA = 'pulso-hidrico-v1';
const BASE = ['./', 'app.js', 'manifest.webmanifest', 'iconos/icono-192.png',
  'mapa_tecnico.html', 'drenaje_edar.html', 'renovables.html',
  'data/sira.json', 'data/embalses.json', 'data/embalses_serie.json', 'data/sinac_calidad.json',
  'data/meteo_caudal_serie.json', 'data/eaa_EAA421_serie.json',
  'data/sentinel2.json', 'data/sentinel2_thumb.jpg'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(COPIA)
    .then(c => Promise.allSettled(BASE.map(u => c.add(new Request(u, { cache: 'no-cache' })))))
    .then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k.startsWith('pulso-hidrico-') && k !== COPIA).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || !url.href.startsWith(self.registration.scope)) return;
  e.respondWith(responder(e, url));
});

async function responder(e, url) {
  // Los datos se piden con ?marca-de-tiempo: se guarda una sola copia, sin parámetros.
  const clave = url.origin + url.pathname;
  const esDato = url.pathname.endsWith('.json');
  const copia = await caches.open(COPIA);
  const corte = new AbortController();
  const reloj = setTimeout(() => corte.abort(), 12000);   // cobertura muy mala: no esperar sin fin
  try {
    const r = await fetch(url.href, { cache: 'no-cache', signal: corte.signal });
    if (r.status >= 500) throw new Error(r.status);
    if (r.ok) {
      e.waitUntil(copia.put(clave, r.clone()).catch(() => {}));
      if (esDato) avisar(e, { tipo: 'en-linea' });
    }
    return r;
  } catch (err) {
    const g = await copia.match(clave);
    if (!g) return new Response('Sin conexión y sin copia guardada.', { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
    if (esDato) avisar(e, { tipo: 'copia', fecha: g.headers.get('date') });
    return g;
  } finally { clearTimeout(reloj); }
}

function avisar(e, msg) {
  if (e.clientId) e.waitUntil(self.clients.get(e.clientId).then(c => c && c.postMessage(msg)));
}
