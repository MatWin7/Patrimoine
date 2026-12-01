// Verrouillage après inactivité (D-161). Chargé avant profiles.js : il relève les gestes
// (souris, clavier, toucher, défilement) dès l'ouverture de la page. Quand un profil est ouvert,
// profiles.js lance la surveillance : sans geste pendant le délai de Réglages, la page ferme la
// session et revient sur « Qui consulte ? ». Le serveur applique le même délai de son côté
// (session oubliée), au cas où la page ne tournerait plus (onglet gelé, ordinateur en veille).
//
// Les appels que la page lance seule (état du serveur chaque minute, cours actualisés) portent
// « X-Idle: 1 » quand personne n'y a touché depuis une minute et demie : ils ne repoussent plus
// le délai, ce qui gardait la session ouverte sans fin. Seule l'heure du dernier geste est
// partagée entre les onglets (localStorage), jamais un montant : un onglet oublié ne ferme pas
// la session d'un onglet où l'on travaille.
(() => {
  const KEY = "patrimoine.dernier-geste";
  const IDLE_AFTER = 90 * 1000; // l'état du serveur part chaque minute : marge pour son retard
  const TICK = 10 * 1000;
  const SHARE_EVERY = 5 * 1000;
  let last = Date.now();
  let shared = 0;
  let limit = 0; // en millisecondes ; 0 : rien à surveiller (pas de profil ouvert)
  let onLock = null;
  let timer = null;

  // Heure du dernier geste, dans cet onglet ou un autre. Une valeur dans le futur (horloge
  // changée, valeur trafiquée) est ignorée : elle empêcherait le verrouillage.
  function lastGesture() {
    try {
      const other = Number(localStorage.getItem(KEY));
      if (other > last && other <= Date.now()) last = other;
    } catch {
      // stockage refusé (navigation privée) : chaque onglet compte pour lui seul
    }
    return last;
  }

  function gesture() {
    const now = Date.now();
    last = now;
    if (now - shared < SHARE_EVERY) return;
    shared = now;
    try {
      localStorage.setItem(KEY, String(now));
    } catch {
      // idem
    }
  }

  // Pas de « scroll » : il part aussi quand la page défile seule (scrollIntoView, tableau qui
  // change de hauteur à l'actualisation des cours) et garderait la session ouverte sans fin.
  // La molette, le clavier et le toucher couvrent le défilement fait à la main.
  for (const type of ["pointerdown", "keydown", "wheel", "touchstart"]) {
    addEventListener(type, gesture, { capture: true, passive: true });
  }
  // Un « mouvement » sans déplacement (contenu redessiné sous une souris immobile) ne compte pas.
  let pointer = "";
  addEventListener("pointermove", (e) => {
    const at = `${e.screenX},${e.screenY}`;
    if (at === pointer) return;
    pointer = at;
    gesture();
  }, { capture: true, passive: true });

  function check() {
    if (!limit || !onLock) return;
    if (Date.now() - lastGesture() < limit) return;
    const minutes = Math.round(limit / 60000);
    stop();
    onLock(minutes);
  }

  function stop() {
    clearInterval(timer);
    timer = null;
    limit = 0;
  }

  window.patrimoineInactivite = {
    // Pour l'en-tête des appels : personne n'a touché à la page depuis une minute et demie.
    idle: () => Date.now() - lastGesture() > IDLE_AFTER,
    start(minutes, lock) {
      onLock = lock;
      this.setLimit(minutes);
      if (timer) return;
      // Les minuteurs s'arrêtent pendant la veille de l'ordinateur et ralentissent dans un onglet
      // caché : on compare des heures, et on vérifie aussi dès que la page revient au premier plan.
      timer = setInterval(check, TICK);
      document.addEventListener("visibilitychange", check);
      addEventListener("focus", check);
      addEventListener("pageshow", check);
    },
    // Délai changé dans Réglages : pris en compte sans recharger.
    setLimit(minutes) {
      const value = Number(minutes);
      if (Number.isFinite(value) && value > 0) limit = value * 60 * 1000;
    },
  };
})();
