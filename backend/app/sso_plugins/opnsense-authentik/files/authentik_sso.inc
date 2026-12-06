<?php

/*
 * Shared helpers for the Authentik OIDC login (authorization code + PKCE, public client).
 * Installed as /usr/local/etc/inc/authentik_sso.inc
 */

require_once('config.inc');
require_once('auth.inc');

const AUTHENTIK_SSO_CONFIG = '/usr/local/etc/authentik-sso.json';

function authentik_sso_config()
{
    if (!is_readable(AUTHENTIK_SSO_CONFIG)) {
        return null;
    }
    $cfg = json_decode(file_get_contents(AUTHENTIK_SSO_CONFIG), true);
    if (!is_array($cfg) || empty($cfg['enabled']) || empty($cfg['issuer']) || empty($cfg['client_id'])) {
        return null;
    }
    $cfg['issuer'] = rtrim($cfg['issuer'], '/') . '/';
    $cfg['scope'] = $cfg['scope'] ?? 'openid profile email';
    $cfg['username_claim'] = $cfg['username_claim'] ?? 'preferred_username';
    $cfg['user_map'] = is_array($cfg['user_map'] ?? null) ? $cfg['user_map'] : [];
    $cfg['required_group'] = $cfg['required_group'] ?? '';
    /* optional fixed addresses, e.g. ["authentik.example.org:443:192.0.2.10"], so login does not depend on DNS */
    $cfg['resolve'] = is_array($cfg['resolve'] ?? null) ? $cfg['resolve'] : [];
    $GLOBALS['authentik_sso_resolve'] = $cfg['resolve'];
    return $cfg;
}

/* same cookie handling as session_auth() in authgui.inc */
function authentik_sso_session_start()
{
    global $config;
    if (session_status() == PHP_SESSION_NONE) {
        $p = session_get_cookie_params();
        session_set_cookie_params(
            $p["lifetime"],
            $p["path"],
            null,
            ($config['system']['webgui']['protocol'] == "https"),
            true
        );
        session_set_cookie_params(["SameSite" => "Lax"]);
        session_start();
    }
}

function authentik_sso_http($url, $post = null)
{
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_FOLLOWLOCATION => false,
        CURLOPT_CONNECTTIMEOUT => 5,
        CURLOPT_TIMEOUT => 10,
        CURLOPT_SSL_VERIFYPEER => true,
        CURLOPT_SSL_VERIFYHOST => 2,
        CURLOPT_HTTPHEADER => ['Accept: application/json'],
        CURLOPT_IPRESOLVE => CURL_IPRESOLVE_V4,   /* avoid slow AAAA/IPv6 attempts */
    ]);
    if (!empty($GLOBALS['authentik_sso_resolve'])) {
        curl_setopt($ch, CURLOPT_RESOLVE, $GLOBALS['authentik_sso_resolve']);
    }
    if ($post !== null) {
        curl_setopt($ch, CURLOPT_POST, true);
        curl_setopt($ch, CURLOPT_POSTFIELDS, http_build_query($post));
    }
    $body = curl_exec($ch);
    $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $err = curl_error($ch);
    curl_close($ch);
    if ($body === false) {
        throw new Exception("verbinding mislukt: {$err}");
    }
    $json = json_decode($body, true);
    if ($code < 200 || $code >= 300 || !is_array($json)) {
        throw new Exception("HTTP {$code} van " . parse_url($url, PHP_URL_HOST));
    }
    return $json;
}

function authentik_sso_discovery($cfg)
{
    /* cache discovery for an hour: saves a full HTTPS round trip on login and callback */
    $cache = '/tmp/authentik-sso-discovery.' . md5($cfg['issuer']) . '.json';
    if (is_readable($cache) && filemtime($cache) > time() - 3600) {
        $d = json_decode(file_get_contents($cache), true);
        if (is_array($d) && !empty($d['token_endpoint'])) {
            return $d;
        }
    }
    $d = authentik_sso_http($cfg['issuer'] . '.well-known/openid-configuration');
    foreach (['authorization_endpoint', 'token_endpoint', 'issuer'] as $k) {
        if (empty($d[$k])) {
            throw new Exception("discovery mist {$k}");
        }
    }
    if (rtrim($d['issuer'], '/') !== rtrim($cfg['issuer'], '/')) {
        throw new Exception('issuer in discovery komt niet overeen');
    }
    @file_put_contents($cache, json_encode($d), LOCK_EX);
    @chmod($cache, 0600);
    return $d;
}

function authentik_sso_b64url($bin)
{
    return rtrim(strtr(base64_encode($bin), '+/', '-_'), '=');
}

function authentik_sso_b64url_decode($s)
{
    $s = strtr($s, '-_', '+/');
    return base64_decode($s . str_repeat('=', (4 - strlen($s) % 4) % 4), true);
}

function authentik_sso_redirect_uri()
{
    $host = $_SERVER['HTTP_HOST'];
    return 'https://' . $host . '/authentik-sso/callback.php';
}

/* find an existing, enabled, non-expired local user; never creates one */
function authentik_sso_local_user($name)
{
    global $config;
    foreach (($config['system']['user'] ?? []) as $u) {
        if (!empty($u['name']) && $u['name'] === $name) {
            if (!empty($u['disabled'])) {
                return null;
            }
            if (!empty($u['expires']) && strtotime("-1 day") > strtotime(date("m/d/Y", strtotime($u['expires'])))) {
                return null;
            }
            return $u;
        }
    }
    return null;
}

function authentik_sso_fail($msg)
{
    auth_log(sprintf("Authentik SSO: login geweigerd (%s) from: %s", $msg, $_SERVER['REMOTE_ADDR']));
    http_response_code(403);
    header('Content-Type: text/html; charset=utf-8');
    echo '<!doctype html><meta charset="utf-8"><title>SSO</title>' .
        '<body style="font-family:sans-serif;max-width:40em;margin:3em auto">' .
        '<h3>Inloggen met Authentik is mislukt</h3><p>' . htmlspecialchars($msg) . '</p>' .
        '<p><a href="/">Terug naar de gewone login</a></p></body>';
    exit;
}
