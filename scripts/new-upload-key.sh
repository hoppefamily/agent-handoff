#!/usr/bin/env bash
# Issues a new upload key and revokes every earlier one.
#
# The key is a SAS bound to a stored access policy, so deleting the policy
# revokes it. It may create files in $web and do nothing else: not read, list,
# overwrite or delete.
set -euo pipefail

umask 077

config_dir="$HOME/.config/agent-handoff"
group="${HANDOFF_RESOURCE_GROUP:-agent-handoff}"
account="$(az storage account list -g "$group" --query "[?starts_with(name, 'handoff')].name" -o tsv)"
if [ -z "$account" ]; then
  echo "No storage account in resource group $group; run 'make setup' first." >&2
  exit 1
fi
web_url="$(az storage account show -n "$account" -g "$group" --query primaryEndpoints.web -o tsv)"

# az reads both from the environment; as arguments they would show up in ps.
AZURE_STORAGE_KEY="$(az storage account keys list --account-name "$account" --query '[0].value' -o tsv)"
export AZURE_STORAGE_KEY AZURE_STORAGE_ACCOUNT="$account"

# A policy name is never reused: that would bring its revoked keys back.
old_policies="$(az storage container policy list -c '$web' --query 'keys(@)' -o tsv)"
for old in $old_policies; do
  az storage container policy delete -c '$web' -n "$old" -o none
done

policy="upload-$(date -u +%Y%m%d%H%M%S)"
expiry="$(python3 -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) + timedelta(days=365)).strftime("%Y-%m-%dT%H:%MZ"))')"
az storage container policy create -c '$web' -n "$policy" --permissions c --expiry "$expiry" -o none
sas="$(az storage container generate-sas -n '$web' --policy-name "$policy" --https-only -o tsv)"

# %24 is the $ of $web, which a shell would otherwise expand.
mkdir -p "$config_dir"
SAS="$sas" jq -n --arg account "$account" --arg web "$web_url" \
  '{upload_url: "https://\($account).blob.core.windows.net/%24web?\(env.SAS)", web_url: $web}' \
  > "$config_dir/config.json.new"
mv "$config_dir/config.json.new" "$config_dir/config.json"

echo "Upload key valid until $expiry, written to $config_dir/config.json"
echo "Azure can take up to 30 seconds to accept it."
