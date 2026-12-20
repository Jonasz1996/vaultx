export type OrgRole = "owner" | "admin" | "member";
export type TeamRole = "maintainer" | "member";

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface MembershipBrief {
  id: string;
  organization_id: string;
  organization_slug: string;
  organization_name: string;
  team_id: string | null;
  team_slug: string | null;
  team_name: string | null;
  role: string;
  source: "manual" | "idp";
}

export interface User {
  id: string;
  email: string | null;
  username: string | null;
  display_name: string | null;
  is_active: boolean;
  email_verified?: boolean;
  is_admin?: boolean;
  idp_groups?: string[];
  last_login_at?: string | null;
  created_at?: string;
  admin_granted?: boolean;
  has_password?: boolean;
  has_authentik?: boolean;
}

export interface UserDetail extends User {
  oidc_issuer: string | null;
  oidc_subject: string | null;
  admin_granted: boolean;
  has_password: boolean;
  has_authentik: boolean;
  password_changed_at: string | null;
  locked_until: string | null;
  memberships: MembershipBrief[];
  /** Gekoppelde Authentik-identiteiten naast de eigen (backlog 269). */
  linked_identities?: number;
}

export interface Me extends User {
  is_admin: boolean;
  has_password: boolean;
  has_authentik: boolean;
  memberships: MembershipBrief[];
  auth_method: string;
  /** Gekozen taal; null = de standaardtaal van de installatie. */
  locale: string | null;
  default_locale: string;
  /** Een tweede stap na het VaultX-wachtwoord (authenticator-app of beveiligingssleutel). */
  login_second_factor?: boolean;
}

export interface Session {
  id: string;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  auth_method: "oidc" | "password";
  current: boolean;
}

export interface Organization {
  id: string;
  slug: string;
  name: string;
  description: string | null;
  created_at: string;
  updated_at: string;
  member_count: number;
  team_count: number;
  my_role: OrgRole | null;
}

export interface Team {
  id: string;
  organization_id: string;
  slug: string;
  name: string;
  description: string | null;
  created_at: string;
  member_count: number;
}

export interface Member {
  id: string;
  organization_id: string;
  team_id: string | null;
  role: string;
  source: "manual" | "idp";
  created_at: string;
  user: User;
}

export interface AuditEntry {
  id: number;
  occurred_at: string;
  organization_id: string | null;
  actor_user_id: string | null;
  actor_type: string;
  actor_label: string | null;
  action: string;
  outcome: "success" | "failure" | "denied";
  target_type: string | null;
  target_id: string | null;
  ip_address: string | null;
  user_agent: string | null;
  request_id: string | null;
  details: Record<string, unknown>;
  prev_hash: string;
  hash: string;
}

export interface AuditPage {
  items: AuditEntry[];
  next_before_id: number | null;
}

export interface AuditVerify {
  organization_id: string | null;
  entries_checked: number;
  valid: boolean;
  broken_at_id: number | null;
  reason: string | null;
  head_hash: string | null;
}

export interface Dashboard {
  users_total: number;
  users_active: number;
  admins: number;
  organizations: number;
  teams: number;
  active_sessions: number;
  logins_24h: number;
  denied_24h: number;
  recent_events: AuditEntry[];
  warnings: DashboardWarning[];
}

export interface AccessDoor {
  kind: "forward_auth" | "oidc" | "ldap" | "access_list" | "open";
  label: string;
  authentik_slug: string | null;
  everyone: boolean;
  groups: string[];
  users: string[];
  policies: string[];
  mode: string;
  members: string[];
  uncertain: boolean;
  note: string | null;
}

export interface AppAccess {
  application_id: string;
  name: string;
  url: string | null;
  doors: AccessDoor[];
  access: "authentik" | "mixed" | "open" | "none";
  members: string[];
  uncertain: boolean;
}

export interface AccessOverview {
  authentik: boolean;
  error: string | null;
  users: string[];
  apps: AppAccess[];
}

// Backlog 200: actieve Authentik-gebruikers zonder tweede factor.
export interface AuthentikMfaUser {
  pk: number;
  username: string;
  name: string;
  is_superuser: boolean;
  last_login: string | null;
  recovery_only: boolean;
  unconfirmed: boolean;
  link: string | null;
}

/** Toegang > Herstellink (backlog 227): kan Authentik een herstellink maken? */
export interface AuthentikRecovery {
  authentik: boolean;
  error: string | null;
  /** Slug van de herstelflow van de brand die Authentik voor VaultX kiest; null = geen. */
  flow: string | null;
  domain: string | null;
}

export interface AuthentikRecoveryUser {
  pk: number;
  username: string;
  name: string;
  email: string;
  is_superuser: boolean;
  last_login: string | null;
  link: string | null;
}

/** De link staat enkel in dit antwoord; VaultX bewaart of logt hem nooit. */
export interface AuthentikRecoveryLink {
  username: string;
  link: string;
}

export interface AuthentikMfa {
  authentik: boolean;
  error: string | null;
  missing_rights: string[];
  checked: number;
  with_mfa: number;
  without: AuthentikMfaUser[];
  kinds: Record<string, number>;
  truncated: boolean;
}

// Backlog 278: actieve Authentik-gebruikers zonder aanmelding in 90 dagen (of nooit).
export interface AuthentikInactiveUser {
  pk: number;
  username: string;
  name: string;
  is_superuser: boolean;
  last_login: string | null;
  days: number | null;
  default_admin: boolean;
  vaultx: { id: string; label: string; active: boolean } | null;
  link: string | null;
}

export interface AuthentikInactive {
  authentik: boolean;
  error: string | null;
  missing_rights: string[];
  checked: number;
  days: number;
  inactive: AuthentikInactiveUser[];
  never: number;
  truncated: boolean;
}

// Backlog 228: vraagt de aanmeldflow per app in Authentik een tweede factor?
export type MfaVerdict = "none" | "optional" | "conditional" | "required" | "unknown";

export interface AuthentikFlowMfa {
  slug: string;
  name: string;
  verdict: MfaVerdict;
  classes: string[];
}

export interface AuthentikAppMfaApp {
  slug: string;
  name: string;
  kind: string;
  kind_label: string;
  flow: string | null;
  own_flow: boolean;
  verdict: MfaVerdict;
  every_visit: boolean;
  classes: string[];
  notes: string[];
  link: string | null;
}

export interface AuthentikAppMfa {
  authentik: boolean;
  error: string | null;
  missing_rights: string[];
  default_flow: (AuthentikFlowMfa & { fallback: boolean }) | null;
  weakest_flow: (AuthentikFlowMfa & { apps: string[] }) | null;
  apps: AuthentikAppMfaApp[];
  counts: Partial<Record<MfaVerdict, number>>;
}

// Backlog 212: sessies in Authentik op Toegang (instantiebeheerders).
export interface AuthentikSession {
  uuid: string;
  last_ip: string | null;
  place: string | null;
  network: string | null;
  browser: string | null;
  os: string | null;
  device: string | null;
  user_agent: string;
  last_used: string | null;
  expires: string | null;
}

export interface AuthentikSessionUser {
  pk: number;
  username: string;
  name: string;
  is_superuser: boolean;
  link: string | null;
  sessions: AuthentikSession[];
}

export interface AuthentikSessions {
  authentik: boolean;
  error: string | null;
  missing_rights: string[];
  users: AuthentikSessionUser[];
  total: number;
  truncated: boolean;
  hint: string | null;
}

export interface SessionsEnded {
  ended: number;
}

// Backlog 213: tokens in Authentik die nooit verlopen (Toegang, enkel lezen).
export interface AuthentikToken {
  identifier: string;
  description: string;
  intent: "api" | "app_password";
  kind: string;
  owner: { pk: number | null; username: string; name: string; is_active: boolean };
  own: boolean;
  never: boolean;
  expires: string | null;
  days_left: number | null;
  link: string | null;
}

export interface AuthentikTokens {
  authentik: boolean;
  error: string | null;
  missing_rights: string[];
  hint: string | null;
  items: AuthentikToken[];
  checked: number;
  never: number;
  far: number;
  far_days: number;
  truncated: boolean;
}

// Backlog 237: mislukte aanmeldingen per IP-adres en gebruikersnaam (reputatiescores in Authentik).
export interface AuthentikReputationScore {
  pk: string;
  identifier: string;
  ip: string;
  score: number;
  updated: string | null;
  place: string;
  network: string;
}

export interface AuthentikReputation {
  authentik: boolean;
  error: string | null;
  missing_rights: string[];
  items: AuthentikReputationScore[];
  ips: number;
  identifiers: number;
  truncated: boolean;
  link: string | null;
}

// Backlog 201: opruimlijst voor Authentik op SSO-migratie.
export interface CleanupReason {
  code: "host_weg" | "geen_aanmelding" | "zonder_app";
  message: string;
  since: string | null;
}

export interface CleanupItem {
  type: "application" | "provider";
  name: string;
  slug: string | null;
  provider_pk: number | null;
  method_label: string;
  reasons: CleanupReason[];
  link: string | null;
}

export interface AuthentikCleanup {
  authentik: boolean;
  error: string | null;
  items: CleanupItem[];
  checked: { applications: number; with_events: number };
  days: number;
  retention_days: number | null;
  warnings: string[];
}

export interface ConfigExport {
  id: string;
  trigger: "nightly" | "manual";
  status: "running" | "ok" | "partial" | "failed";
  created_at: string;
  finished_at: string | null;
  summary: Record<string, unknown>;
  errors: string[];
}

export interface ConfigExportList {
  items: ConfigExport[];
  enabled: boolean;
  hour: number;
  keep: number;
}

export interface DashboardWarning {
  kind: string;
  organization_id: string | null;
  message: string;
  since: string | null;
  link: string | null;
}

// ---------------------------------------------------------------- NPM en catalogus

export type AuthMethod =
  | "forward_auth"
  | "oidc"
  | "saml"
  | "header"
  | "access_list"
  | "app"
  | "none"
  | "unknown";

export type AppStatus = "protected" | "restricted" | "unprotected" | "unknown" | "offline" | "removed";

export interface DetectionWarning {
  code: string;
  message: string;
}

export interface NpmConnection {
  id: string;
  organization_id: string;
  name: string;
  base_url: string;
  identity: string;
  verify_tls: boolean;
  enabled: boolean;
  npm_version: string | null;
  last_sync_at: string | null;
  last_sync_status: "ok" | "error" | null;
  last_sync_error: string | null;
  write_enabled: boolean;
  authentik_outpost_url: string | null;
  probe_host: string | null;
  probe_http_port: number;
  probe_https_port: number;
  authentik_outpost_pk: string | null;
  theme_css_template: string | null;
  created_at: string;
  updated_at: string;
  host_count: number;
}

export interface AuthentikOutpost {
  pk: string;
  name: string;
  managed: string | null;
  authentik_host: string | null;
  provider_count: number;
}

export interface AuthentikOutposts {
  configured: boolean;
  api_url: string;
  outposts: AuthentikOutpost[];
  error: string | null;
}

// Wie de Authentik-applicatie mag openen: "all", "organization" of "team:<slug>".
export type ProtectionAccess = string;

export interface AuthentikState {
  domain: string;
  external_host: string;
  access: string;
  outpost_pk: string;
  outpost_name: string | null;
  outpost_assigned: boolean;
  provider_pk: number | null;
  provider_name: string | null;
  provider_created: boolean;
  application_slug: string | null;
  application_name: string | null;
  application_created: boolean;
  groups: string[];
}

export interface AuthentikChange {
  plan?: { steps: string[]; groups: string[]; access: string };
  state?: AuthentikState;
  remove?: AuthentikState;
  undone?: boolean;
  undo_error?: string;
  removed?: boolean;
  cleanup_error?: string;
}

export interface SyncResult {
  connection_id: string;
  npm_version: string | null;
  hosts_total: number;
  hosts_new: number;
  hosts_updated: number;
  hosts_removed: number;
  applications_created: number;
  applications_updated: number;
}

export interface DiscoveredHost {
  id: string;
  connection_id: string;
  npm_id: number;
  domain_names: string[];
  forward_scheme: string;
  forward_host: string;
  forward_port: number;
  enabled: boolean;
  nginx_online: boolean;
  ssl: boolean;
  ssl_forced: boolean;
  access_list: string | null;
  forward_auth: boolean;
  detected_app_type: string | null;
  detected_auth: AuthMethod;
  labels: Record<string, string>;
  warnings: DetectionWarning[];
  ignored: boolean;
  vaultx_managed: boolean;
  vaultx_published: boolean;
  first_seen_at: string;
  last_seen_at: string;
  removed_at: string | null;
  application: { id: string; name: string } | null;
}

export type ProtectionAction = "protect" | "unprotect";

export interface ProtectionCheck {
  code: string;
  level: "block" | "warn" | "info";
  message: string;
}

export interface NpmLocation {
  path: string;
  forward_scheme: string;
  forward_host: string;
  forward_port: number;
  forward_path?: string | null;
  advanced_config?: string | null;
  [key: string]: unknown;
}

export interface HostConfig {
  advanced_config: string;
  locations: NpmLocation[];
}

// Backlog 247: de toegang van een beschermde host wijzigen (voorbeeld en uitkomst).
export interface ProtectionAccessView {
  domain: string;
  previous: string;
  previous_label: string;
  access: string;
  access_label: string;
  can_apply: boolean;
  checks: ProtectionCheck[];
  steps: string[];
  groups: string[];
  status: "applied" | "unchanged" | "rolled_back" | "rollback_failed" | "refused" | null;
  message: string | null;
}

export interface ProtectionPlan {
  action: ProtectionAction;
  npm_id: number;
  domain: string;
  modified_on: string | null;
  can_apply: boolean;
  checks: ProtectionCheck[];
  steps: string[];
  before: HostConfig;
  after: HostConfig;
  probe_url: string | null;
  authentik: {
    external_host?: string | null;
    outpost?: string | null;
    groups?: string[];
    access_label?: string;
    remove?: AuthentikState;
  } | null;
}

export interface ProbeResult {
  url: string;
  status: number | null;
  location: string | null;
  error: string | null;
  summary: string;
}

export type NpmChangeStatus = "running" | "applied" | "rolled_back" | "rollback_failed" | "refused" | "interrupted";

export interface NpmChange {
  id: string;
  connection_id: string;
  host_id: string | null;
  npm_id: number;
  domain: string;
  object_type?: string;
  action: ProtectionAction | "publish" | "unpublish" | "create" | "update" | "delete" | "enable" | "disable" | "renew" | "upload";
  status: NpmChangeStatus;
  verified: boolean;
  actor_label: string | null;
  message: string | null;
  nginx_error: string | null;
  before: Partial<HostConfig>;
  // Bij NPM beheren: { object, changes, steps } in plaats van de config zelf.
  after: (Partial<HostConfig> & { object?: Partial<HostConfig> }) | null;
  probe_before: ProbeResult | null;
  probe_after: ProbeResult | null;
  authentik: AuthentikChange | null;
  created_at: string;
  finished_at: string | null;
}

export interface ApplicationHost {
  id: string;
  connection_id: string;
  connection_name: string;
  domain_names: string[];
  forward: string;
  enabled: boolean;
  nginx_online: boolean;
  ssl: boolean;
  forward_auth: boolean;
  warnings: DetectionWarning[];
  removed_at: string | null;
  check_at?: string | null;
  check_ok?: boolean | null;
  check_message?: string | null;
  check_failing_since?: string | null;
  npm_id?: number | null;
  vaultx_managed?: boolean;
  cert_name?: string | null;
  cert_expires_at?: string | null;
}

export interface Application {
  id: string;
  organization_id: string;
  name: string;
  app_type: string | null;
  url: string | null;
  description: string | null;
  auth_method: AuthMethod;
  status: AppStatus;
  tags: string[];
  source: "npm" | "manual";
  auto_update: boolean;
  hosts: ApplicationHost[];
  warning_count: number;
  auto_login: boolean;
  created_at: string;
  updated_at: string;
}

// Fase 5: automatische login via Authentik (de app wordt een OIDC-client van Authentik).
export interface AppLogin {
  id: string;
  application_id: string;
  app_url: string;
  redirect_uris: string[];
  access: string;
  groups: string[];
  provider_pk: number;
  provider_name: string;
  provider_created: boolean;
  application_slug: string | null;
  application_name: string | null;
  application_created: boolean;
  client_id: string;
  cleanup_error: string | null;
  created_at: string;
}

export interface AppLoginState {
  configured: boolean;
  authentik_url: string;
  suggested_app_url: string | null;
  login: AppLogin | null;
}

export interface AppLoginInput {
  redirect_uris: string[];
  access: string;
  app_url: string | null;
}

export interface AppLoginPlan {
  app_url: string | null;
  redirect_uris: string[];
  access: string;
  can_apply: boolean;
  checks: ProtectionCheck[];
  steps: string[];
  groups: string[];
}

export interface AppLoginConfig {
  client_id: string;
  client_secret: string;
  issuer: string;
  discovery_url: string;
  authorization_url: string;
  token_url: string;
  userinfo_url: string;
  end_session_url: string;
  scopes: string[];
  redirect_uris: string[];
  text: string;
}

export interface VaultDevice {
  id: string;
  name: string;
  type: number;
  type_name: string;
  created_at: string;
  last_seen_at: string;
  revoked_at: string | null;
  /** Versie die de app meldde (Bitwarden-Client-Version, VaultX Sync); null bij oudere clients. */
  client_version?: string | null;
  /** Welke client: "browser", "vaultx-sync", "vaultx-invuller", ... */
  client_name?: string | null;
  /** Bitwarden-app ouder dan de versie die VaultX test; tested_version zegt welke. */
  outdated?: boolean;
  tested_version?: string | null;
  /** Gsm-app aangemeld bij de pushrelay van Bitwarden (plugin push). */
  push?: boolean;
  /** Hoe de app de laatste keer aanmeldde: "wachtwoord", "api-sleutel" of "authentik"; null = vroeger. */
  login_via?: string | null;
}

export interface VaultStatus {
  enrolled: boolean;
  email: string | null;
  blocked_reason: string | null;
  server_url: string;
  kdf: number | null;
  kdf_iterations: number | null;
  kdf_memory: number | null;
  kdf_parallelism: number | null;
  kdf_salt: string | null;
  enrolled_at: string | null;
  revision_date: string | null;
  item_count: number;
  trash_count: number;
  folder_count: number;
  note_count: number;
  two_factor_enabled: boolean;
  two_factor_enabled_at: string | null;
  authenticator_enabled: boolean;
  security_keys: SecurityKey[];
  /** False als VaultX geen domeinnaam heeft (enkel een IP-adres). */
  security_keys_available: boolean;
  security_keys_rp_id: string | null;
  /** Passkeys die de kluis ontgrendelen (plugin kluis-passkey, backlog 264); leeg als de plugin uit staat. */
  unlock_passkeys?: SecurityKey[];
  devices: VaultDevice[];
}

/** Beveiligingssleutel of passkey (WebAuthn) als tweede stap. */
export interface SecurityKey {
  id: string;
  name: string;
  created_at: string;
  last_used_at: string | null;
  backed_up: boolean;
}

export interface LoginKeyStatus {
  available: boolean;
  rp_id: string | null;
  has_password: boolean;
  keys: SecurityKey[];
  /** Authenticator-app (TOTP) gekoppeld als tweede stap; werkt ook op het LAN-IP. */
  totp?: boolean;
}

/** Opties voor navigator.credentials.create/get, met base64url-velden. */
export type WebAuthnOptions = Record<string, unknown>;

// ---------------------------------------------------------------- notities (fase 7)

/** Zoals de server een notitie bewaart: `content` is versleuteld. */
export interface EncryptedNote {
  id: string;
  content: string;
  revision: number;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
}

export interface EncryptedNoteFile {
  id: string;
  name: string;
  size: number;
  created_at: string;
}

export interface EncryptedNoteFiles {
  files: EncryptedNoteFile[];
  used_bytes: number;
  quota_bytes: number;
  max_file_bytes: number;
}

export interface EncryptedNoteVersion {
  revision: number;
  content: string;
  saved_at: string;
}

// ---------------------------------------------------------------- app publiceren (fase 6)

export interface NpmCertificate {
  id: number;
  nice_name: string | null;
  provider: string | null;
  domain_names: string[];
  expires_on: string | null;
}

export interface PublishRequest {
  name: string;
  domain: string;
  forward_scheme: "http" | "https";
  forward_host: string;
  forward_port: number;
  certificate_id: number;
  letsencrypt?: boolean;
  ssl_forced: boolean;
  websockets: boolean;
  block_exploits: boolean;
  security_headers: boolean;
  theme_css_url: string | null;
  description: string | null;
  protect: boolean;
  access: string;
}

export interface PublishPlan {
  domain: string;
  can_apply: boolean;
  checks: ProtectionCheck[];
  steps: string[];
  host: Partial<HostConfig> & Record<string, unknown>;
  certificate: NpmCertificate | null;
  probe_url: string | null;
  authentik: { groups?: string[]; access_label?: string; outpost?: string | null } | null;
}

export interface UnpublishPlan {
  domain: string;
  npm_id: number;
  can_apply: boolean;
  checks: ProtectionCheck[];
  steps: string[];
  before: Partial<HostConfig> & Record<string, unknown>;
  authentik: { remove?: AuthentikState } | null;
}

// Links (fase 10)

export interface LinkCollection {
  id: string;
  parent_id: string | null;
  name: string;
  description: string;
  color: string;
  created_at: string;
  updated_at: string;
  link_count: number;
  /** Plugin links-bladwijzerbalk: de collectie van de bladwijzerbalk, en de plaats in haar map. */
  browser_bar?: boolean;
  position?: number | null;
}

/** RSS- of Atom-feed die nieuwe items als link in een collectie zet (backlog 193, plugin links-rss). */
export interface LinkFeed {
  id: string;
  collection_id: string;
  url: string;
  name: string;
  last_checked_at: string | null;
  last_ok_at: string | null;
  last_error: string | null;
  fail_count: number;
  last_added: number;
  added_total: number;
  created_at: string;
  next_check_at: string | null;
}

export interface LinkFeedCreated {
  feed: LinkFeed;
  added: number;
}

export interface LinkTag {
  id: string;
  name: string;
  link_count: number;
}

export type LinkArchiveKind = "screenshot" | "pdf" | "readable" | "page" | "preview";

export interface LinkArchive {
  kind: LinkArchiveKind;
  media_type: string;
  size: number;
  created_at: string;
}

/** Backlog 260 (plugin links-samenwerken): een collectie die met jou gedeeld is. */
export interface CollabCollection {
  id: string;
  /** Leeg als de bovenliggende collectie niet gedeeld is (dan staat deze bovenaan). */
  parent_id: string | null;
  name: string;
  description: string;
  color: string;
  role: "view" | "edit";
  owner: string;
  /** Verplaatsen kan enkel tussen collecties van dezelfde eigenaar. */
  owner_id: string;
  link_count: number;
  /** Je eigen lidmaatschap (om jezelf weg te halen); leeg via een team of een bovenliggende collectie. */
  member_id: string | null;
}

/** Een link in een gedeelde collectie: zonder wat van de eigenaar zelf is (vastgezet, leeslijst, ...). */
export interface CollabLink {
  id: string;
  url: string;
  name: string;
  description: string;
  collection_id: string | null;
  tags: string[];
  archives: LinkArchive[];
  created_at: string;
  updated_at: string;
}

export interface CollabLinkPage {
  items: CollabLink[];
  total: number;
  offset: number;
  role: "view" | "edit";
}

export interface LinkMember {
  id: string;
  kind: "user" | "team";
  user_id: string | null;
  team_id: string | null;
  label: string;
  detail: string;
  role: "view" | "edit";
  created_at: string;
}

export interface LinkMemberCandidate {
  kind: "user" | "team";
  id: string;
  label: string;
  detail: string;
}

export interface LinkHighlightMatch {
  id: string;
  color: LinkHighlightColor;
  in_note: boolean;
  parts: LinkSnippetPart[];
}

export interface LinkItem {
  id: string;
  url: string;
  name: string;
  description: string;
  collection_id: string | null;
  pinned: boolean;
  source: string;
  tags: string[];
  archives: LinkArchive[];
  created_at: string;
  updated_at: string;
  imported_at: string | null;
  /** Plugin links-archief (backlog 205): de leesbare kopie wacht nog, of bewaren lukte niet. */
  archive_status?: "wachtrij" | "mislukt" | null;
  /** De fout van de laatste poging (ook bij "wachtrij": dan volgt nog een poging). */
  archive_error?: string | null;
  /** Backlog 206: bij een zoekterm het stukje tekst van de pagina rond de treffers. */
  snippet?: LinkSnippetPart[] | null;
  /** Plugin links-controle (backlog 215): de link is kapot, met de reden en sinds wanneer. */
  check_status?: "kapot" | null;
  check_reason?: string | null;
  check_since?: string | null;
  /** Plugin links-markeringen (backlog 240): hoeveel markeringen in de leesbare kopie. */
  highlight_count?: number;
  // Backlog 244: bij een zoekterm die in een markering staat, die markering.
  highlight_match?: LinkHighlightMatch | null;
  /** Plugin links-leeslijst (backlog 258): wanneer op Later lezen gezet (leeg = niet op de leeslijst). */
  read_later_at?: string | null;
  /** Wanneer gelezen (leeg = nog niet). */
  read_at?: string | null;
}

/** Backlog 258: hoeveel links op de leeslijst staan en hoeveel je al las. */
export interface LinkReadingSummary {
  later: number;
  read: number;
}

/** Backlog 240 (plugin links-markeringen): de kleuren van de markeerstift. */
export type LinkHighlightColor = "geel" | "groen" | "blauw" | "roze";

/** Een markering in de leesbare kopie van een link, met wat ervoor en erna staat om ze terug te vinden. */
export interface LinkHighlight {
  id: string;
  link_id: string;
  color: LinkHighlightColor;
  text: string;
  prefix: string;
  suffix: string;
  start: number;
  note: string;
  created_at: string;
  updated_at: string;
}

/** Een markering in het overzicht (Links > Markeringen), met de link erbij. */
export interface LinkHighlightFound extends LinkHighlight {
  link_name: string;
  link_url: string;
  /** Heeft de link nog een leesbare kopie? Anders enkel in de lijst te lezen. */
  link_has_copy: boolean;
}

export interface LinkHighlightPage {
  items: LinkHighlightFound[];
  total: number;
  limit: number;
  offset: number;
}

/** Backlog 215: hoeveel van mijn links kapot zijn (plugin links-controle). */
export interface LinkCheckSummary {
  kapot: number;
  onbereikbaar: number;
  overgeslagen: number;
  nagekeken: number;
  links: number;
}

/** Een geheime link naar een collectie (backlog 226, plugin links-delen). De link zelf zie je één keer. */
export interface LinkShare {
  id: string;
  collection_id: string;
  collection_name: string;
  label: string;
  include_subcollections: boolean;
  created_at: string;
  expires_at: string;
  expired: boolean;
  open_count: number;
  last_opened_at: string | null;
}

export interface LinkShareCreated {
  share: LinkShare;
  url: string;
}

/** Wat wie de link heeft, te zien krijgt (zonder login). */
export interface SharedLink {
  name: string;
  url: string;
  description: string;
  tags: string[];
  /** Pad van de subcollectie onder de gedeelde collectie; leeg = de collectie zelf. */
  collection: string;
  created_at: string;
}

export interface SharedCollection {
  name: string;
  description: string;
  color: string;
  expires_at: string;
  total: number;
  truncated: boolean;
  links: SharedLink[];
}

/** Een stuk van de tekst rond een treffer; `hit` = het gezochte woord (backlog 206). */
export interface LinkSnippetPart {
  text: string;
  hit: boolean;
}

/** GET/PUT /api/v1/links/archief/instellingen (backlog 205). */
export type LinkArchiveAuto = "uit" | "zelf" | "alles";

export interface LinkArchiveSettings {
  auto: LinkArchiveAuto;
  wachtrij: number;
  mislukt: number;
}

export interface LinkPage {
  items: LinkItem[];
  total: number;
  limit: number;
  offset: number;
}

/** Backlog 248 (plugin links-dubbels): links die op hetzelfde adres uitkomen; `keep` = het voorstel. */
export interface LinkDuplicateGroup {
  key: string;
  keep: string;
  links: LinkItem[];
}

export interface LinkDuplicates {
  groups: LinkDuplicateGroup[];
  total_groups: number;
  total_links: number;
  truncated: boolean;
}

export interface LinkMergeResult {
  kept: LinkItem | null;
  groups: number;
  removed: number;
  tags_added: number;
  highlights_moved: number;
  archives_moved: number;
  remaining: number;
}

/** GET /api/v1/links/quick: wat de snelkiezer (Ctrl+O) van een link nodig heeft (backlog 170). */
export interface QuickLink {
  id: string;
  name: string;
  url: string;
  tags: string[];
  collection_id: string | null;
  pinned: boolean;
  /** Backlog 253: een bewaard bestand (geen adres) opent als dit archief. */
  file?: "pdf" | "screenshot" | null;
}

export interface QuickLinks {
  items: QuickLink[];
  /** Meer links dan de server meegeeft: enkel de nieuwste staan erin. */
  truncated: boolean;
}

export interface LinkImportResult {
  collections_created: number;
  links_created: number;
  links_updated: number;
  tags_created: number;
  archives_added: number;
  highlights_added?: number;
  skipped: number;
  warnings: string[];
}

// SSO-migratie per app (huidige en aanbevolen loginmethode, break-glass, status).
export type SsoMethod = "oidc" | "ldap" | "forward_auth" | "keep_local";
export type SsoCurrent = "local" | "oidc" | "ldap" | "forward_auth";
export type SsoStatus = "local" | "sso_active" | "local_disabled";

export interface SsoBreakglass {
  username: string | null;
  suggested_username: string;
  hint: string;
  cipher_id: string | null;
  owner_id: string | null;
  present: boolean;
  set_at: string | null;
  tested_at: string | null;
}

export interface SsoMigration {
  application_id: string;
  organization_id: string;
  name: string;
  url: string | null;
  kind: string | null;
  kind_label: string | null;
  capabilities: string[];
  current_method: SsoCurrent;
  current_label: string;
  current_detail: string;
  recommended_method: SsoMethod;
  recommended_reason: string;
  target_method: SsoMethod;
  target_overridden: boolean;
  status: SsoStatus;
  last: boolean;
  /** Geen van de proxy hosts staat nog in NPM (bv. Plex die weg is). */
  stale: boolean;
  stale_since: string | null;
  /** Forward-auth staat er al, maar het doel is native OIDC of LDAP: nog om te zetten. */
  upgrade_pending: boolean;
  /** Hosts met forward-auth terwijl de app zelf via Authentik aanmeldt (dubbele login). */
  double_login?: string[];
  /** Andere nodes van hetzelfde Proxmox-cluster: één realm en één break-glass voor allemaal. */
  cluster: { application_id: string; name: string; url: string | null }[];
  cluster_of: string | null;
  hosts: string[];
  auto_login: boolean;
  suggested_redirect_uris: string[];
  app_steps: string[];
  disable_local: string;
  warnings: string[];
  breakglass: SsoBreakglass;
  can_migrate: boolean;
  blockers: ProtectionCheck[];
  applied_method: string | null;
  applied_at: string | null;
  status_changed_at: string | null;
  notes: string | null;
}

export interface SsoOverview {
  authentik_configured: boolean;
  authentik_url: string;
  counts: Record<SsoStatus, number>;
  stale: number;
  items: SsoMigration[];
}

export interface SsoRequest {
  redirect_uris: string[];
  access: string;
  app_url: string | null;
  expected_modified_on: string | null;
}

export interface SsoPlan {
  method: SsoMethod;
  can_apply: boolean;
  checks: ProtectionCheck[];
  steps: string[];
  app_steps: string[];
  groups: string[];
  redirect_uris: string[];
  app_url: string | null;
  host: { connection_id: string; host_id: string; domain: string } | null;
  modified_on: string | null;
}

export interface SsoApplyResult {
  method: SsoMethod;
  provider: string | null;
  application: string | null;
  change_id: string | null;
  change_status: string | null;
  message: string | null;
  migration: SsoMigration;
}

// SSO stap 2: LDAP-outpost van Authentik.
export interface LdapSetup {
  id: string;
  base_dn: string;
  ldap_url: string | null;
  verify_tls: boolean;
  access: string;
  groups: string[];
  provider_name: string | null;
  application_slug: string | null;
  outpost_pk: string | null;
  outpost_name: string | null;
  service_connection: string | null;
  bind_username: string | null;
  bind_dn: string | null;
  last_test_at: string | null;
  last_test_ok: boolean | null;
  last_test_message: string | null;
  last_check_at: string | null;
  last_check_ok: boolean | null;
  last_check_message: string | null;
  failing_since: string | null;
  cleanup_error: string | null;
  created_at: string;
}

export interface LdapState {
  configured: boolean;
  authentik_url: string;
  suggested_base_dn: string;
  setup: LdapSetup | null;
  service_connections: { pk: string; name: string; component: string | null }[];
  error: string | null;
}

export interface LdapInput {
  base_dn: string;
  access: string;
  ldap_url: string | null;
  verify_tls: boolean;
  service_connection: string | null;
}

export interface LdapPlan {
  base_dn: string;
  access: string;
  can_apply: boolean;
  checks: ProtectionCheck[];
  steps: string[];
  groups: string[];
  provider_name: string;
  outpost_name: string;
  bind_username: string;
}

export interface LdapTestResult {
  ok: boolean;
  message: string;
  users: number;
  groups: number;
  sample_users: string[];
  sample_groups: string[];
  user_ok: boolean | null;
  user_message: string | null;
}

export interface LdapDeployment {
  service_connection: string | null;
  health: { hostname: string | null; version: string | null; last_seen: string | null }[];
  compose: string | null;
}

export interface LdapConfig {
  ldap_url: string | null;
  base_dn: string;
  bind_dn: string | null;
  bind_password: string;
  users_dn: string;
  groups_dn: string;
  text: string;
}

export interface LdapMfa {
  flow_pk: string | null;
  flow_slug: string | null;
  mode: "none" | "optional" | "required";
  device_classes: string[];
  mfa_support: boolean;
  code: boolean;
  push: boolean;
  managed: boolean;
  leftover: boolean;
  messages: string[];
  plan: string[];
}

/** /extensies/versie.json: wat de webinterface van VaultX Invuller meebouwde (extension/build.mjs). */
export interface InvullerPackages {
  name: string;
  version: string;
  firefox_id: string;
  firefox_min_version: string;
  // store: zip met manifest.json bovenaan voor de Chrome Web Store en Edge Add-ons (vanaf 0.9.7).
  files: { chromium: string; firefox: string; store?: string };
  sha256: { chromium: string; firefox: string; store?: string };
  size: { chromium: number; firefox: number; store?: number };
}

export interface SignedXpi {
  version: string;
  sha256: string;
  size: number;
  uploaded_at: string | null;
  // gecko.update_url in de ondertekende XPI: daar kijkt Firefox zelf of er een nieuwere versie is.
  update_url: string | null;
}

export interface BrowserExtensionsOut {
  firefox_id: string;
  firefox_signed: SignedXpi | null;
  // Het updatekanaal van deze VaultX voor Firefox (updates.json), om mee te ondertekenen.
  updates_url: string;
}

// Notities publiceren (backlog 263, plugin notities-publiceren): de link zie je enkel in NotePublicationCreated.
export interface NotePublication {
  id: string;
  note_id: string;
  title: string;
  size: number;
  created_at: string;
  updated_at: string;
  expires_at: string;
  expired: boolean;
  open_count: number;
  last_opened_at: string | null;
}

export interface NotePublicationCreated {
  publication: NotePublication;
  url: string;
}

export interface PublishedNotePage {
  title: string;
  html: string;
  updated_at: string;
  expires_at: string;
}
