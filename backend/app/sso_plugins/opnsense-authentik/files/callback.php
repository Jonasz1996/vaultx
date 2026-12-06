<?php

require_once('authentik_sso.inc');

header('Cache-Control: no-store');
header('X-Frame-Options: DENY');

$cfg = authentik_sso_config();
if ($cfg === null) {
    authentik_sso_fail('SSO is niet ingeschakeld');
}

authentik_sso_session_start();
$pending = $_SESSION['authentik_sso'] ?? null;
unset($_SESSION['authentik_sso']);   /* single use */

if (!empty($_GET['error'])) {
    authentik_sso_fail('Authentik meldt: ' . substr((string)$_GET['error'], 0, 100) .
        (!empty($_GET['error_description']) ? ' (' . substr((string)$_GET['error_description'], 0, 200) . ')' : ''));
}
if (!is_array($pending) || empty($_GET['state']) || empty($_GET['code'])) {
    authentik_sso_fail('geen lopende login (open de loginpagina opnieuw)');
}
if (!hash_equals($pending['state'], (string)$_GET['state'])) {
    authentik_sso_fail('ongeldige state');
}
if (time() - $pending['created'] > 600) {
    authentik_sso_fail('login duurde te lang, probeer opnieuw');
}

try {
    $disc = authentik_sso_discovery($cfg);
    /* public client + PKCE: no client secret stored on the firewall */
    $tok = authentik_sso_http($disc['token_endpoint'], [
        'grant_type' => 'authorization_code',
        'code' => (string)$_GET['code'],
        'redirect_uri' => $pending['redirect_uri'],
        'client_id' => $cfg['client_id'],
        'code_verifier' => $pending['verifier'],
    ]);
} catch (Exception $e) {
    authentik_sso_fail('token-aanvraag mislukt: ' . $e->getMessage());
}

/*
 * The ID token comes straight from the token endpoint over verified TLS, so per
 * OIDC Core 3.1.3.7 (6) TLS validation stands in for the signature check.
 * All claims are still validated.
 */
$parts = explode('.', $tok['id_token'] ?? '');
if (count($parts) !== 3) {
    authentik_sso_fail('geen geldig id_token');
}
$claims = json_decode(authentik_sso_b64url_decode($parts[1]) ?: '', true);
if (!is_array($claims)) {
    authentik_sso_fail('id_token onleesbaar');
}
$aud = is_array($claims['aud'] ?? null) ? $claims['aud'] : [($claims['aud'] ?? '')];
$now = time();
if (rtrim($claims['iss'] ?? '', '/') !== rtrim($disc['issuer'], '/')) {
    authentik_sso_fail('verkeerde issuer');
}
if (!in_array($cfg['client_id'], $aud, true)) {
    authentik_sso_fail('verkeerde audience');
}
if (count($aud) > 1 && ($claims['azp'] ?? '') !== $cfg['client_id']) {
    authentik_sso_fail('verkeerde azp');
}
if (empty($claims['exp']) || $claims['exp'] < $now - 60) {
    authentik_sso_fail('id_token verlopen');
}
if (!empty($claims['iat']) && $claims['iat'] > $now + 120) {
    authentik_sso_fail('id_token uit de toekomst (klok?)');
}
if (empty($claims['nonce']) || !hash_equals($pending['nonce'], (string)$claims['nonce'])) {
    authentik_sso_fail('ongeldige nonce');
}

/* group check (Authentik puts group names in the "groups" claim of the profile scope) */
if (!empty($cfg['required_group'])) {
    $groups = is_array($claims['groups'] ?? null) ? $claims['groups'] : [];
    if (!in_array($cfg['required_group'], $groups, true)) {
        authentik_sso_fail('geen lid van groep ' . $cfg['required_group']);
    }
}

/* explicit link only: Authentik identity -> existing local user, never auto-create */
$ident = (string)($claims[$cfg['username_claim']] ?? '');
$sub = (string)($claims['sub'] ?? '');
$local = null;
if ($sub !== '' && isset($cfg['user_map'][$sub])) {
    $local = $cfg['user_map'][$sub];
} elseif ($ident !== '' && isset($cfg['user_map'][$ident])) {
    $local = $cfg['user_map'][$ident];
}
if ($local === null) {
    authentik_sso_fail("Authentik-gebruiker '{$ident}' is niet gekoppeld aan een lokale gebruiker");
}
if (authentik_sso_local_user($local) === null) {
    authentik_sso_fail("lokale gebruiker '{$local}' bestaat niet of is uitgeschakeld");
}

/* same session fields as a normal login in authgui.inc */
session_regenerate_id(true);
$_SESSION['Username'] = $local;
$_SESSION['last_access'] = time();
$_SESSION['protocol'] = $config['system']['webgui']['protocol'];
auth_log(sprintf("Successful login for user '%s' via Authentik SSO (%s) from: %s", $local, $ident, $_SERVER['REMOTE_ADDR']), LOG_NOTICE);
session_write_close();

$acl = new OPNsense\Core\ACL();
header('Location: /' . ltrim($acl->getLandingPage($local), '/'));
exit;
