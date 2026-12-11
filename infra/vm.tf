# ───────────────────────────── network ───────────────────────────────────────
resource "azurerm_virtual_network" "vnet" {
  name                = "vnet-mc"
  resource_group_name = local.rg
  location            = local.location
  address_space       = ["10.42.0.0/24"]
  tags                = local.tags
}

resource "azurerm_subnet" "game" {
  name                            = "snet-game"
  resource_group_name             = local.rg
  virtual_network_name            = azurerm_virtual_network.vnet.name
  address_prefixes                = ["10.42.0.0/27"]
  default_outbound_access_enabled = false # outbound goes through the VM's own public IP
}

resource "azurerm_network_security_group" "game" {
  name                = "nsg-mc-game"
  resource_group_name = local.rg
  location            = local.location
  tags                = local.tags

  # The ONLY inbound rule: the Minecraft game port. No SSH, no RCON.
  security_rule {
    name                       = "allow-minecraft"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "25565"
    source_address_prefix      = "Internet"
    destination_address_prefix = "*"
  }
  security_rule {
    name                       = "deny-all-other-internet-inbound"
    priority                   = 4000
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "Internet"
    destination_address_prefix = "*"
  }
}

resource "azurerm_subnet_network_security_group_association" "game" {
  subnet_id                 = azurerm_subnet.game.id
  network_security_group_id = azurerm_network_security_group.game.id
}

resource "azurerm_public_ip" "game" {
  name                = "pip-mc-game"
  resource_group_name = local.rg
  location            = local.location
  allocation_method   = "Static"
  sku                 = "Standard"
  zones               = [var.zone]
  domain_name_label   = "mc-${local.s}"
  tags                = local.tags
}

resource "azurerm_network_interface" "game" {
  name                           = "nic-mc-game"
  resource_group_name            = local.rg
  location                       = local.location
  accelerated_networking_enabled = true
  tags                           = local.tags

  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.game.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.game.id
  }
}

# ───────────────────────────── disks ─────────────────────────────────────────
# Persistent world disk: Premium SSD v2 (3000 IOPS / 125 MB/s baseline included).
resource "azurerm_managed_disk" "world" {
  name                 = "disk-mc-world"
  resource_group_name  = local.rg
  location             = local.location
  zone                 = var.zone
  storage_account_type = "PremiumV2_LRS"
  create_option        = "Empty"
  disk_size_gb         = var.data_disk_gb
  disk_iops_read_write = 3000
  disk_mbps_read_write = 125
  tags                 = merge(local.tags, { role = "world-data" })

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_management_lock" "world_disk" {
  name       = "protect-world-disk"
  scope      = azurerm_managed_disk.world.id
  lock_level = "CanNotDelete"
  notes      = "The Minecraft world lives here. See docs/OPERATIONS.md before removing."
}

# ───────────────────────────── VM ────────────────────────────────────────────
resource "azurerm_linux_virtual_machine" "game" {
  name                            = "vm-mc-game"
  resource_group_name             = local.rg
  location                        = local.location
  zone                            = var.zone
  size                            = var.vm_size
  admin_username                  = "mcadmin"
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.game.id]
  disk_controller_type            = "NVMe"
  secure_boot_enabled             = true
  vtpm_enabled                    = true
  provision_vm_agent              = true
  patch_mode                      = "ImageDefault"
  tags                            = local.tags

  # Key exists only because Azure requires one; the private half was discarded
  # and port 22 is closed. Administration uses Azure Run Command.
  admin_ssh_key {
    username   = "mcadmin"
    public_key = file("${path.module}/vm/admin_ssh.pub")
  }

  os_disk {
    name                 = "disk-mc-os"
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = 32
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.vm.id]
  }

  boot_diagnostics {}

  custom_data = base64encode(templatefile("${path.module}/vm/cloud-init.yaml.tftpl", {
    storage_account       = azurerm_storage_account.main.name
    vm_identity_client_id = azurerm_user_assigned_identity.vm.client_id
    loader_b64            = filebase64("${path.module}/vm/loader.py")
    data_disk_gb          = var.data_disk_gb
  }))

  lifecycle {
    # cloud-init only runs on first boot; later logic ships in releases.
    # Changing these must never replace the VM.
    ignore_changes = [custom_data, source_image_reference, admin_ssh_key]
  }
}

resource "azurerm_virtual_machine_data_disk_attachment" "world" {
  managed_disk_id    = azurerm_managed_disk.world.id
  virtual_machine_id = azurerm_linux_virtual_machine.game.id
  lun                = 0
  caching            = "None" # required for Premium SSD v2
}
