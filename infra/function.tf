resource "azurerm_service_plan" "flex" {
  name                = "asp-mc-flex"
  resource_group_name = local.rg
  location            = local.location
  os_type             = "Linux"
  sku_name            = "FC1"
  tags                = local.tags
}

resource "azurerm_function_app_flex_consumption" "control" {
  name                = "func-mc-${local.s}"
  resource_group_name = local.rg
  location            = local.location
  service_plan_id     = azurerm_service_plan.flex.id
  https_only          = true
  tags                = local.tags

  storage_container_type            = "blobContainer"
  storage_container_endpoint        = "${azurerm_storage_account.main.primary_blob_endpoint}${azurerm_storage_container.c["deployments"].name}"
  storage_authentication_type       = "UserAssignedIdentity"
  storage_user_assigned_identity_id = azurerm_user_assigned_identity.func.id

  runtime_name           = "node"
  runtime_version        = "24"
  instance_memory_in_mb  = 512
  maximum_instance_count = 10

  dynamic "always_ready" {
    for_each = var.function_always_ready > 0 ? [1] : []
    content {
      name           = "http"
      instance_count = var.function_always_ready
    }
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.func.id]
  }

  site_config {
    application_insights_connection_string = azurerm_application_insights.ai.connection_string
    minimum_tls_version                    = "1.2"
  }

  app_settings = {
    AzureWebJobsStorage__accountName = azurerm_storage_account.main.name
    AzureWebJobsStorage__credential  = "managedidentity"
    AzureWebJobsStorage__clientId    = azurerm_user_assigned_identity.func.client_id
    AZURE_CLIENT_ID                  = azurerm_user_assigned_identity.func.client_id

    DISCORD_APP_ID        = var.discord_app_id
    DISCORD_PUBLIC_KEY    = var.discord_public_key
    DISCORD_GUILD_ID      = var.discord_guild_id
    DISCORD_OWNER_IDS     = var.discord_owner_ids
    DISCORD_PLAY_ROLE_IDS = var.discord_play_role_ids

    MC_STORAGE_ACCOUNT    = azurerm_storage_account.main.name
    MC_IDENTITY_CLIENT_ID = azurerm_user_assigned_identity.func.client_id
    MC_VM_RESOURCE_ID     = azurerm_linux_virtual_machine.game.id
    MC_ADDRESS            = azurerm_public_ip.game.fqdn

    MC_CEIL_DAILY_HOURS      = tostring(var.ceilings.daily_hours)
    MC_CEIL_SESSION_HOURS    = tostring(var.ceilings.session_hours)
    MC_CEIL_MONTHLY_HOURS    = tostring(var.ceilings.monthly_hours)
    MC_HARD_MONTHLY_HOURS    = tostring(var.ceilings.hard_monthly_hours)
    MC_START_TIMEOUT_MINUTES = "25"
    MC_VM_HOURLY_USD         = tostring(var.cost_model.vm_hourly_usd)
    MC_FIXED_MONTHLY_USD     = tostring(var.cost_model.fixed_monthly_usd)
    MC_COST_ALERT_LEVELS     = join(",", [for l in var.cost_model.alert_levels_usd : tostring(l)])
    MC_COST_SINCE            = var.cost_model.since
  }
}
