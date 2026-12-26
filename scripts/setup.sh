#!/usr/bin/env bash
# Creates the storage for handoff pages in the subscription that
# `az account show` reports, and the first upload key.
#
# Safe to run again: it finds what exists and only sets the settings anew.
set -euo pipefail

cd "$(dirname "$0")/.."

export HANDOFF_RESOURCE_GROUP="${HANDOFF_RESOURCE_GROUP:-agent-handoff}"
location="${HANDOFF_LOCATION:-germanywestcentral}"

if [ "$(az group exists -n "$HANDOFF_RESOURCE_GROUP")" = false ]; then
  echo "Creating resource group $HANDOFF_RESOURCE_GROUP in $location"
  az group create -n "$HANDOFF_RESOURCE_GROUP" -l "$location" -o none
fi

account="$(az storage account list -g "$HANDOFF_RESOURCE_GROUP" \
  --query "[?starts_with(name, 'handoff')].name" -o tsv)"
if [ -z "$account" ]; then
  # Account names are unique across all of Azure.
  account="handoff$(openssl rand -hex 4)"
  echo "Creating storage account $account"
  # Azure accepts an expiry per file only with a hierarchical namespace (--hns),
  # and that can only be chosen now. The static website has its own public
  # endpoint and does not need public blob access.
  az storage account create -n "$account" -g "$HANDOFF_RESOURCE_GROUP" -l "$location" \
    --kind StorageV2 --sku Standard_LRS --hns true --min-tls-version TLS1_2 \
    --https-only true --allow-blob-public-access false -o none
fi

# az reads both from the environment; as arguments they would show up in ps.
AZURE_STORAGE_KEY="$(az storage account keys list --account-name "$account" --query '[0].value' -o tsv)"
export AZURE_STORAGE_KEY AZURE_STORAGE_ACCOUNT="$account"

echo "Setting up the website and the clean-up rule"
az storage blob service-properties update --static-website true --404-document 404.html -o none
az storage blob upload -c '$web' -n 404.html -f storage/404.html --overwrite --no-progress \
  --content-type 'text/html; charset=utf-8' --content-cache-control no-store -o none
# The safety net for a file uploaded without an expiry. Rules count in days,
# so this is as long as the longest --ttl the program accepts (7d). Re-running
# setup writes the current rule onto an account that already exists.
az storage account management-policy create --account-name "$account" \
  -g "$HANDOFF_RESOURCE_GROUP" --policy @storage/lifecycle.json -o none

# A new key would revoke the one that agents already use.
if [ "$(az storage container policy list -c '$web' --query 'length(keys(@))' -o tsv)" = 0 ]; then
  scripts/new-upload-key.sh
else
  echo "Keeping the existing upload key; 'make key' replaces it."
fi
