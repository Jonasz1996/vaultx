# Browser extension

**VaultX Invuller** is the browser extension of VaultX. It fills in your logins (username, password
and the verification code), offers to save new logins and is a full vault in its own window, in
English or Dutch. One extension for Chrome, Edge, Brave and other Chromium browsers, and for
Firefox.

The official Bitwarden browser extension works with VaultX too: choose *Self-hosted* and enter the
address of VaultX.

## Install

In VaultX, open **Browser extensions** in the menu. The page sees which browser you use, offers the
right download with its SHA-256, and shows which version is installed and which of your browsers
need an update.

**Chrome, Edge and other Chromium browsers**

1. Download the zip and unzip it to a fixed place: the browser loads the extension from there.
2. Open `chrome://extensions` (Edge: `edge://extensions`) and turn on **Developer mode**.
3. Click **Load unpacked** and choose the folder `vaultx-invuller`.
4. Pin VaultX Invuller to the toolbar and sign in with your vault.

To update, unzip the new zip over the same folder and click ↻ next to VaultX Invuller. The
extension tells you itself when VaultX offers a newer version.

**Firefox, LibreWolf and Zen** (Firefox 140 or newer)

- If an administrator uploaded a version signed by Mozilla: one click on **Install** on the
  Browser extensions page.
- Without a signed version: `about:debugging#/runtime/this-firefox` > **Load Temporary Add-on**
  (gone after a restart), or permanently in LibreWolf, Firefox Developer Edition, Nightly or ESR
  with `xpinstall.signatures.required` set to `false` in `about:config`.

## Set up

Click the VaultX icon and fill in the address of VaultX (`https://...`; the extension refuses
`http://` except for `localhost`), your e-mail and your master password. If your vault has two-step
login, it asks for the code from your authenticator app.

## What it does

- **Fills in**: on a new site the extension waits until you click the small VaultX icon in the
  login field, so nothing is in the page before you choose. Per site you can switch to filling in
  automatically.
- **Unlocks with Authentik**: when you are signed in to VaultX through Authentik (with MFA), the
  vault opens without your master password. After a browser restart it asks once for your master
  password or PIN.
- **Saves**: after you log in on a site it doesn't know, it asks *Save in VaultX?*.
- **Locks** after 1 hour without activity, and clears a copied password from the clipboard after
  30 seconds (both adjustable).
- Your vault stays encrypted in the extension, so it also unlocks when VaultX is unreachable.
- **Passkeys**: signs in with passkeys from your vault, and saves new ones when a site creates one.
- **Fingerprint, Windows Hello or Touch ID** can unlock the extension (*Settings > Security*).
- **Warns**: after filling in a weak, reused or leaked password (with a *Change password* button),
  and when you type a vault password on a different site (phishing).
- **Generates** passwords that follow the site's rules (`maxlength`, `pattern`, `passwordrules`).

An administrator can switch the extension off with the plugin *VaultX Invuller* (*Settings >
Plugins*). The in-depth guide (in Dutch) is `docs/invuller.md` in the repository.
