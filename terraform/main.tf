terraform {
  required_version = ">= 1.9"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }
}

provider "azurerm" {
  features {}
}

variable "location" {
  description = "Azure region."
  type        = string
  default     = "germanywestcentral"
}

variable "resource_group_name" {
  description = "Resource group that Terraform creates for the handoff storage."
  type        = string
  default     = "agent-handoff"
}

# Storage account names are unique across all of Azure.
resource "random_string" "suffix" {
  length  = 8
  upper   = false
  special = false
}

resource "azurerm_resource_group" "handoff" {
  name     = var.resource_group_name
  location = var.location
}

# An account of its own: everything in it is public to whoever has the address.
resource "azurerm_storage_account" "handoff" {
  name                     = "handoff${random_string.suffix.result}"
  resource_group_name      = azurerm_resource_group.handoff.name
  location                 = azurerm_resource_group.handoff.location
  account_kind             = "StorageV2"
  account_tier             = "Standard"
  account_replication_type = "LRS"
  min_tls_version          = "TLS1_2"

  # Azure accepts an expiry per file only with a hierarchical namespace, and
  # that can only be chosen when the account is created.
  is_hns_enabled = true

  # The static website has its own public endpoint and does not need this.
  allow_nested_items_to_be_public = false
}

resource "azurerm_storage_account_static_website" "handoff" {
  storage_account_id = azurerm_storage_account.handoff.id
  error_404_document = "404.html"
}

resource "azurerm_storage_blob" "not_found" {
  name                 = "404.html"
  storage_container_id = "${azurerm_storage_account.handoff.id}/blobServices/default/containers/$web"
  type                 = "Block"
  content_type         = "text/html; charset=utf-8"
  cache_control        = "no-store"
  source               = "${path.module}/404.html"
  content_md5          = filemd5("${path.module}/404.html")

  depends_on = [azurerm_storage_account_static_website.handoff]
}

# The safety net for a file uploaded without an expiry. Rules count in days.
resource "azurerm_storage_management_policy" "handoff" {
  storage_account_id = azurerm_storage_account.handoff.id

  rule {
    name    = "delete-handoffs-after-one-day"
    enabled = true

    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["$web/h/"]
    }

    actions {
      base_blob {
        delete_after_days_since_creation_greater_than = 1
      }
    }
  }
}

output "storage_account_name" {
  value = azurerm_storage_account.handoff.name
}

output "web_url" {
  value = azurerm_storage_account.handoff.primary_web_endpoint
}
