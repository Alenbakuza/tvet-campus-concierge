#!/bin/sh
# Optional site-wide password for pilot deployments (runs when the nginx container starts).
#   SITE_PASSWORD set   -> pages ask for a password (user SITE_USER, default "college"); a good password
#                          also sets a cookie, and /api/ calls are refused without that cookie.
#                          (The apps send their own "Authorization: Bearer" header to /api/, so /api/ cannot
#                          use the browser's password prompt; the cookie stands in for it.)
#   SITE_PASSWORD empty -> no gate. Each app's own sign-in still applies.
#   SITE_HTTP_ONLY=true -> leave the cookie's Secure flag off, only for a site served over plain http.
# /healthz always answers without a password so the container health check works.
set -eu
PAGES=/etc/nginx/site-gate.conf
API=/etc/nginx/site-gate-api.conf
if [ -n "${SITE_PASSWORD:-}" ]; then
  user="${SITE_USER:-college}"
  printf '%s:%s\n' "$user" "$(mkpasswd -m sha512 "$SITE_PASSWORD")" > /etc/nginx/site-gate.htpasswd
  chown root:nginx /etc/nginx/site-gate.htpasswd 2>/dev/null || true
  chmod 640 /etc/nginx/site-gate.htpasswd
  secure="; Secure"; [ "${SITE_HTTP_ONLY:-false}" = true ] && secure=""
  token=$(printf 'site-gate:%s:%s' "$user" "$SITE_PASSWORD" | sha256sum | cut -c1-48)
  cat > "$PAGES" <<CONF
auth_basic "${SITE_REALM:-College pilot}";
auth_basic_user_file /etc/nginx/site-gate.htpasswd;
add_header Set-Cookie "site_gate=$token; Path=/; Max-Age=2592000; HttpOnly$secure; SameSite=Lax" always;
CONF
  cat > "$API" <<CONF
auth_basic off;
if (\$cookie_site_gate != "$token") { return 401; }
CONF
  echo "site-gate: password required (user $user)"
else
  : > "$PAGES"; : > "$API"
  echo "site-gate: off (SITE_PASSWORD is empty)"
fi
