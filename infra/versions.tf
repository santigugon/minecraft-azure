terraform {
  required_version = ">= 1.9.0, < 2.0.0"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 5.16" }
    random  = { source = "hashicorp/random", version = "~> 3.7" }
  }
  # Remote state in Azure Blob Storage (Entra auth, blob-lease locking).
  # Values come from backend.hcl, created by bootstrap/bootstrap.sh.
  backend "azurerm" {}
}

provider "azurerm" {
  features {
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
    virtual_machine {
      # Never delete the world disk together with the VM (also enforced by
      # attach-time deleteOption=Detach, a management lock and prevent_destroy).
      detach_implicit_data_disk_on_deletion = true
      delete_os_disk_on_deletion            = true
      skip_shutdown_and_force_delete        = false
    }
    key_vault {
      purge_soft_delete_on_destroy = false
    }
  }
  subscription_id                 = var.subscription_id
  storage_use_azuread             = true
  resource_provider_registrations = "none"
}
