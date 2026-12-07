// Offscreen-document (enkel Chromium): de service worker heeft geen klembord. Hier schrijft de
// extensie wat ze kopieert vanuit de achtergrond (sneltoets, contextmenu) en maakt ze het
// klembord weer leeg na de tijd uit Instellingen.
(function () {
  "use strict";
  const ext = globalThis.browser ?? globalThis.chrome;
  ext.runtime.onMessage.addListener((msg, sender, reply) => {
    if (msg?.type !== "vx-offscreen-clipboard" || sender.id !== ext.runtime.id) return false;
    // Via het copy-event: zo kan ook een lege tekst (klembord leegmaken).
    const text = String(msg.text || "");
    const onCopy = (e) => {
      e.clipboardData.setData("text/plain", text);
      e.preventDefault();
    };
    document.addEventListener("copy", onCopy, { once: true });
    const area = document.getElementById("clip");
    area.value = " ";
    area.select();
    const ok = document.execCommand("copy");
    document.removeEventListener("copy", onCopy);
    area.value = "";
    reply({ ok });
    return false;
  });
})();
