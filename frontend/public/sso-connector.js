// Terugkeerpagina voor de Bitwarden-extensie bij *Eenmalige aanmelding* via Authentik (plugin
// bitwarden-sso, backlog 178). Doet wat sso-connector.html van de Bitwarden-webkluis doet: de
// extensie zet ":clientId=browser" in haar state; deze pagina geeft code en state met
// window.postMessage aan het inhoudsscript van de extensie, dat het tabblad daarna sluit en
// de aanmelding afmaakt (met haar eigen PKCE-verifier: de code alleen is niets waard).
(function () {
  "use strict";

  var params = new URLSearchParams(window.location.search);
  var code = params.get("code");
  var state = params.get("state");
  var text = document.getElementById("sso-text");
  var msg = document.getElementById("msg");

  function show(message, kind) {
    msg.textContent = message;
    msg.className = kind === "error" ? "error-box" : "info-box";
    msg.hidden = false;
  }

  window.addEventListener("load", function () {
    if (!code || !state) {
      text.textContent = "Deze pagina hoort bij het aanmelden van de Bitwarden-extensie via Authentik.";
      show("Er kwam geen aanmeldcode mee. Start de aanmelding opnieuw vanuit de extensie.", "error");
      return;
    }
    if (state.indexOf(":clientId=browser") === -1) {
      text.textContent = "Deze pagina hoort bij het aanmelden van de Bitwarden-extensie via Authentik.";
      show("Deze aanmelding komt niet van de extensie. Start ze opnieuw vanuit je Bitwarden-app.", "error");
      return;
    }
    // Enkel naar dit eigen adres: het inhoudsscript van de extensie luistert op deze pagina.
    window.postMessage({ command: "authResult", code: code, state: state, lastpass: false }, window.location.origin);
    text.textContent = "Aangemeld bij Authentik.";
    show(
      "De Bitwarden-extensie maakt de aanmelding af en sluit dit tabblad. Gebeurt dat niet, sluit het dan zelf en open de extensie.",
      "info",
    );
  });
})();
