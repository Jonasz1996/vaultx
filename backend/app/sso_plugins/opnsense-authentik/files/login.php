<?php

require_once('authentik_sso.inc');

header('Cache-Control: no-store');
header('X-Frame-Options: DENY');

$cfg = authentik_sso_config();
if ($cfg === null) {
    authentik_sso_fail('SSO is niet ingeschakeld');
}
try {
    $disc = authentik_sso_discovery($cfg);
} catch (Exception $e) {
    authentik_sso_fail('Authentik niet bereikbaar: ' . $e->getMessage());
}

authentik_sso_session_start();
if (!empty($_SESSION['Username'])) {
    header('Location: /');
    exit;
}
$state = authentik_sso_b64url(random_bytes(32));
$nonce = authentik_sso_b64url(random_bytes(32));
$verifier = authentik_sso_b64url(random_bytes(48));
$_SESSION['authentik_sso'] = [
    'state' => $state,
    'nonce' => $nonce,
    'verifier' => $verifier,
    'redirect_uri' => authentik_sso_redirect_uri(),
    'created' => time(),
];
session_write_close();

$params = [
    'response_type' => 'code',
    'client_id' => $cfg['client_id'],
    'redirect_uri' => authentik_sso_redirect_uri(),
    'scope' => $cfg['scope'],
    'state' => $state,
    'nonce' => $nonce,
    'code_challenge' => authentik_sso_b64url(hash('sha256', $verifier, true)),
    'code_challenge_method' => 'S256',
];
header('Location: ' . $disc['authorization_endpoint'] . '?' . http_build_query($params));
exit;
