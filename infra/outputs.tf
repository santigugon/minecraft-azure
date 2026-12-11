output "minecraft_address" { value = azurerm_public_ip.game.fqdn }
output "minecraft_ip" { value = azurerm_public_ip.game.ip_address }
output "storage_account" { value = azurerm_storage_account.main.name }
output "function_app_name" { value = azurerm_function_app_flex_consumption.control.name }
output "interactions_url" {
  value = "https://${azurerm_function_app_flex_consumption.control.default_hostname}/api/discord/interactions"
}
output "key_vault_name" { value = azurerm_key_vault.kv.name }
output "vm_id" { value = azurerm_linux_virtual_machine.game.id }
output "vm_name" { value = azurerm_linux_virtual_machine.game.name }
