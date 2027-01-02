// Pulso Hídrico como app instalable: registro, botón de instalar, aviso sin conexión,
// refresco al volver a la app y botón Atrás de Android.
(() => {
  const enApp = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
  const $ = id => document.getElementById(id);

  // ---- Aviso «sin conexión» ----
  const copias = [];
  function sinConexion(fecha) {
    if (fecha) copias.push(+new Date(fecha));
    const v = copias.filter(Boolean), b = $('app-sin-conexion');
    const cuando = v.length ? new Date(Math.min(...v)).toLocaleString('es-ES', { timeZone: 'Europe/Madrid', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : null;
    b.textContent = 'Sin conexión. Ves la última copia guardada' + (cuando ? ', descargada el ' + cuando : '') + '. No es la situación actual.';
    b.hidden = false;
  }
  function conConexion() { copias.length = 0; $('app-sin-conexion').hidden = true; }

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.addEventListener('message', e => {
      if (e.data.tipo === 'copia') sinConexion(e.data.fecha);
      if (e.data.tipo === 'en-linea') conConexion();
    });
    navigator.serviceWorker.startMessages();
    navigator.serviceWorker.register('sw.js', { updateViaCache: 'none' }).catch(() => {});
  }
  addEventListener('offline', () => sinConexion());

  // ---- Botón «Instalar» (Chrome y Edge lo ofrecen cuando se cumplen los requisitos) ----
  let peticion = null;
  addEventListener('beforeinstallprompt', e => { e.preventDefault(); peticion = e; $('app-instalar').hidden = false; });
  addEventListener('appinstalled', () => { $('app-instalar').hidden = true; });
  $('app-instalar-si').addEventListener('click', async () => {
    if (!peticion) return;
    peticion.prompt(); await peticion.userChoice;
    peticion = null; $('app-instalar').hidden = true;
  });
  $('app-instalar-no').addEventListener('click', () => { $('app-instalar').hidden = true; });

  // ---- Secciones: acceso directo, Atrás y refresco ----
  const boton = id => [...document.querySelectorAll('.nav-item')].find(b => (b.getAttribute('onclick') || '').includes("'" + id + "'"));
  const actual = () => document.querySelector('.section.active').id.slice(4);
  const abrir = id => { if ($('sec-' + id) && boton(id)) original(id, boton(id)); };
  const pintar = window.showSection;
  const original = (id, btn) => {
    pintar(id, btn);
    if (!matchMedia('(max-width: 600px)').matches) return;
    scrollTo(0, 0);
    if (btn) btn.scrollIntoView({ inline: 'center', block: 'nearest' });
  };
  window.showSection = original;

  const pedida = new URLSearchParams(location.search).get('s') || sessionStorage.getItem('app-seccion');
  sessionStorage.removeItem('app-seccion');
  if (pedida) abrir(pedida);
  if (!enApp) return;

  // Atrás vuelve a la sección anterior en vez de cerrar la app.
  history.replaceState({ s: actual() }, '');
  window.showSection = (id, btn) => {
    if (id !== actual()) history.pushState({ s: id }, '');
    original(id, btn);
  };
  addEventListener('popstate', e => { if (e.state && e.state.s) abrir(e.state.s); });

  // Android deja la app congelada en segundo plano: tras 10 minutos fuera, se recarga con lo último.
  let oculta = 0;
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { oculta = Date.now(); return; }
    if (oculta && Date.now() - oculta > 600000) {
      sessionStorage.setItem('app-seccion', actual());
      history.replaceState(history.state, '', './?app=1');
      location.reload();
    }
  });
})();
