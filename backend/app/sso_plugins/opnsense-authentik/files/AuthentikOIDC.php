<?php

/*
 * Authentik OIDC login button for the OPNsense web GUI (community edition).
 * Uses the core SSO hook (ISSOContainer, listed on the login page by authgui.inc).
 * The local login form stays untouched: this only adds a link.
 */

namespace OPNsense\Auth\SSOProviders;

class AuthentikOIDC implements ISSOContainer
{
    const CONFIG = '/usr/local/etc/authentik-sso.json';

    public function listProviders(): \Generator
    {
        if (!is_readable(self::CONFIG)) {
            return;
        }
        $cfg = json_decode(file_get_contents(self::CONFIG), true);
        if (!is_array($cfg) || empty($cfg['enabled']) || empty($cfg['issuer']) || empty($cfg['client_id'])) {
            return;
        }
        $label = !empty($cfg['button_label']) ? $cfg['button_label'] : 'Inloggen met Authentik';
        $label = htmlspecialchars($label, ENT_QUOTES);
        yield new Provider([
            'id' => 'authentik-oidc',
            'appcode' => 'authentik',
            'name' => 'Authentik',
            'service' => 'WebGui',
            'login_uri' => '/authentik-sso/login.php',
            'html_content' =>
                '<a class="btn btn-default btn-block" style="margin-top:10px" ' .
                'href="/authentik-sso/login.php">' . $label . '</a>',
        ]);
    }
}
