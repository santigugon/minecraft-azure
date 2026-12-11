data "azurerm_client_config" "current" {}

data "azurerm_resource_group" "rg" {
  name = var.resource_group_name
}

resource "random_string" "suffix" {
  length  = 6
  lower   = true
  upper   = false
  numeric = true
  special = false
}

locals {
  s        = random_string.suffix.result
  rg       = data.azurerm_resource_group.rg.name
  location = var.location
  tags     = { project = "minecraft", managed_by = "terraform" }
  containers = {
    releases    = "releases"    # release bundles + pointers + custom artifacts (VM: read)
    clientpacks = "clientpacks" # .mrpack files (served via short-lived user-delegation SAS)
    backups     = "backups"     # world backups (VM: write-only, no delete)
    control     = "control"     # control-plane state, ledger, waiters (Function only)
    vmcontrol   = "vmcontrol"   # directives Function → VM (VM: read)
    vmreport    = "vmreport"    # heartbeat VM → Function (VM: write)
    deployments = "deployments" # Function code package
  }
}

# ───────────────────────────── storage ───────────────────────────────────────
resource "azurerm_storage_account" "main" {
  name                            = "stmc${local.s}"
  resource_group_name             = local.rg
  location                        = local.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  access_tier                     = "Hot"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  shared_access_key_enabled       = false # Entra ID only; no account keys anywhere
  allow_nested_items_to_be_public = false
  default_to_oauth_authentication = true
  tags                            = local.tags

  blob_properties {
    versioning_enabled = true
    delete_retention_policy {
      days = 14
    }
    container_delete_retention_policy {
      days = 14
    }
  }
}

resource "azurerm_storage_container" "c" {
  for_each              = local.containers
  name                  = each.value
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"
}

resource "azurerm_storage_queue" "jobs" {
  name               = "jobs"
  storage_account_id = azurerm_storage_account.main.id
}

resource "azurerm_storage_management_policy" "main" {
  storage_account_id = azurerm_storage_account.main.id

  rule {
    name    = "expire-interaction-markers"
    enabled = true
    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["control/interactions/", "control/waiters/"]
    }
    actions {
      base_blob {
        delete_after_days_since_modification_greater_than = 2
      }
      version {
        delete_after_days_since_creation = 1
      }
    }
  }
  rule {
    name    = "trim-old-versions"
    enabled = true
    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["control/", "vmcontrol/", "vmreport/"]
    }
    actions {
      version {
        delete_after_days_since_creation = 7
      }
    }
  }
  rule {
    name    = "backups-to-cool"
    enabled = true
    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["backups/world/"]
    }
    actions {
      base_blob {
        tier_to_cool_after_days_since_modification_greater_than = 30
      }
      version {
        delete_after_days_since_creation = 30
      }
    }
  }
}

resource "azurerm_management_lock" "storage" {
  name       = "protect-worlds-and-releases"
  scope      = azurerm_storage_account.main.id
  lock_level = "CanNotDelete"
  notes      = "Holds world backups and releases. Remove deliberately (see docs/OPERATIONS.md) before teardown."
}

# ───────────────────────────── identities ────────────────────────────────────
resource "azurerm_user_assigned_identity" "vm" {
  name                = "id-mc-vm"
  resource_group_name = local.rg
  location            = local.location
  tags                = local.tags
}

resource "azurerm_user_assigned_identity" "func" {
  name                = "id-mc-func"
  resource_group_name = local.rg
  location            = local.location
  tags                = local.tags
}

# ───────────────────────────── secrets ───────────────────────────────────────
# Only the Discord bot token lives here (used by CI to register commands).
# The value is written by bootstrap via the CLI, so it never enters Terraform state.
resource "azurerm_key_vault" "kv" {
  name                       = "kv-mc-${local.s}"
  resource_group_name        = local.rg
  location                   = local.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = false
  tags                       = local.tags
}

# ───────────────────────────── monitoring ────────────────────────────────────
resource "azurerm_log_analytics_workspace" "law" {
  name                = "log-mc-${local.s}"
  resource_group_name = local.rg
  location            = local.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.2
  tags                = local.tags
}

resource "azurerm_application_insights" "ai" {
  name                 = "appi-mc-${local.s}"
  resource_group_name  = local.rg
  location             = local.location
  workspace_id         = azurerm_log_analytics_workspace.law.id
  application_type     = "Node.JS"
  daily_data_cap_in_gb = 0.2
  tags                 = local.tags
}

# Cost alerts. Visual Studio credit subscriptions do not support Cost
# Management budgets or cost queries (verified: API returns "doesn't have valid
# WebDirect/AIRS offer type"). Instead the watchdog estimates month-to-date spend
# from the authoritative runtime ledger (VM hours x retail price + prorated fixed
# costs) and logs COST_ALERT at $100/$125/$140; this rule emails the
# subscription Owner(s). The subscription's own credit spending limit stays on.
resource "azurerm_monitor_action_group" "owner" {
  name                = "ag-mc-owner"
  resource_group_name = local.rg
  short_name          = "mc-owner"
  tags                = local.tags

  arm_role_receiver {
    name                    = "subscription-owner"
    role_id                 = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635" # Owner
    use_common_alert_schema = true
  }
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "cost" {
  name                 = "mc-estimated-cost-threshold"
  resource_group_name  = local.rg
  location             = local.location
  scopes               = [azurerm_application_insights.ai.id]
  description          = "Estimated month-to-date Minecraft spend crossed $100, $125 or $140 (estimate from the runtime ledger; not a spending cap)."
  severity             = 2
  evaluation_frequency = "PT1H"
  window_duration      = "PT1H"
  enabled              = true
  tags                 = local.tags

  criteria {
    query                   = <<-KQL
      traces
      | where message startswith "COST_ALERT"
      | project timestamp, message
    KQL
    time_aggregation_method = "Count"
    operator                = "GreaterThan"
    threshold               = 0
  }

  action {
    action_groups = [azurerm_monitor_action_group.owner.id]
  }
}
