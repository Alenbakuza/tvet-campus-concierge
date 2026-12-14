#!/bin/sh
# Prints fresh secrets for Campus Concierge in KEY=value form, ready to paste into Coolify.
set -eu
for k in DATA_KEY_B64 BLIND_INDEX_KEY_B64 AUDIT_HMAC_KEY_B64 OTP_PEPPER_B64; do echo "$k=$(openssl rand -base64 32)"; done
for k in WHATSAPP_APP_SECRET WHATSAPP_VERIFY_TOKEN SMS_WEBHOOK_SECRET; do echo "$k=$(openssl rand -hex 24)"; done
echo "SITE_PASSWORD=$(openssl rand -base64 12 | tr -d '/+=')"
