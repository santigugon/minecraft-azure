# Least-privilege access. Every assignment is scoped as narrowly as Azure allows.

# ── custom roles ──
resource "azurerm_role_definition" "vm_operator" {
  name        = "Minecraft VM Operator (${local.s})"
  scope       = data.azurerm_resource_group.rg.id
  description = "Read, start and deallocate the Minecraft VM. Nothing else."
  permissions {
    actions = [
      "Microsoft.Compute/virtualMachines/read",
      "Microsoft.Compute/virtualMachines/instanceView/read",
      "Microsoft.Compute/virtualMachines/start/action",
      "Microsoft.Compute/virtualMachines/deallocate/action",
    ]
  }
  assignable_scopes = [data.azurerm_resource_group.rg.id]
}

resource "azurerm_role_definition" "vm_self_deallocate" {
  name        = "Minecraft VM Self-Deallocate (${local.s})"
  scope       = data.azurerm_resource_group.rg.id
  description = "Lets the game VM deallocate itself after a clean shutdown."
  permissions {
    actions = [
      "Microsoft.Compute/virtualMachines/read",
      "Microsoft.Compute/virtualMachines/deallocate/action",
    ]
  }
  assignable_scopes = [data.azurerm_resource_group.rg.id]
}

resource "azurerm_role_definition" "backup_writer" {
  name        = "Minecraft Backup Writer (${local.s})"
  scope       = data.azurerm_resource_group.rg.id
  description = "Create/read backups but never delete them (mods run code on the VM)."
  permissions {
    data_actions = [
      "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read",
      "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write",
      "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/add/action",
    ]
  }
  assignable_scopes = [data.azurerm_resource_group.rg.id]
}

locals {
  container_scope = { for k, c in azurerm_storage_container.c : k => "${azurerm_storage_account.main.id}/blobServices/default/containers/${c.name}" }
}

# ── game VM identity ──
resource "azurerm_role_assignment" "vm_releases_read" {
  scope                = local.container_scope["releases"]
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = azurerm_user_assigned_identity.vm.principal_id
  principal_type       = "ServicePrincipal"
}
resource "azurerm_role_assignment" "vm_vmcontrol_read" {
  scope                = local.container_scope["vmcontrol"]
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = azurerm_user_assigned_identity.vm.principal_id
  principal_type       = "ServicePrincipal"
}
resource "azurerm_role_assignment" "vm_vmreport_write" {
  scope                = local.container_scope["vmreport"]
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.vm.principal_id
  principal_type       = "ServicePrincipal"
}
resource "azurerm_role_assignment" "vm_backups_write" {
  scope              = local.container_scope["backups"]
  role_definition_id = azurerm_role_definition.backup_writer.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.vm.principal_id
  principal_type     = "ServicePrincipal"
}
resource "azurerm_role_assignment" "vm_self_deallocate" {
  scope              = azurerm_linux_virtual_machine.game.id
  role_definition_id = azurerm_role_definition.vm_self_deallocate.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.vm.principal_id
  principal_type     = "ServicePrincipal"
}

# ── Function identity ──
# Blob Data Owner is required by the Functions host (AzureWebJobsStorage) and
# for user-delegation SAS on client packs; queue role for the jobs queue.
resource "azurerm_role_assignment" "func_blob_owner" {
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Blob Data Owner"
  principal_id         = azurerm_user_assigned_identity.func.principal_id
  principal_type       = "ServicePrincipal"
}
resource "azurerm_role_assignment" "func_queue" {
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Queue Data Contributor"
  principal_id         = azurerm_user_assigned_identity.func.principal_id
  principal_type       = "ServicePrincipal"
}
resource "azurerm_role_assignment" "func_vm_operator" {
  scope              = azurerm_linux_virtual_machine.game.id
  role_definition_id = azurerm_role_definition.vm_operator.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.func.principal_id
  principal_type     = "ServicePrincipal"
}
resource "azurerm_role_assignment" "func_ai_publish" {
  scope                = azurerm_application_insights.ai.id
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = azurerm_user_assigned_identity.func.principal_id
  principal_type       = "ServicePrincipal"
}

# ── GitHub release publisher (content pipeline): only releases + client packs ──
resource "azurerm_role_assignment" "publisher_releases" {
  for_each             = toset(["releases", "clientpacks"])
  scope                = local.container_scope[each.key]
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = var.release_publisher_principal_id
  principal_type       = "ServicePrincipal"
}

# ── GitHub infra deployer: deploy function code + read the bot token for command registration ──
resource "azurerm_role_assignment" "deployer_kv" {
  scope                = azurerm_key_vault.kv.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = var.infra_deployer_principal_id
  principal_type       = "ServicePrincipal"
}
resource "azurerm_role_assignment" "deployer_deployments" {
  scope                = local.container_scope["deployments"]
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = var.infra_deployer_principal_id
  principal_type       = "ServicePrincipal"
}

# ── human operators (owner): maintenance read access + secret management ──
resource "azurerm_role_assignment" "operator_kv" {
  for_each             = toset(var.operator_principal_ids)
  scope                = azurerm_key_vault.kv.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = each.value
}
resource "azurerm_role_assignment" "operator_blob" {
  for_each             = toset(var.operator_principal_ids)
  scope                = azurerm_storage_account.main.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = each.value
}
