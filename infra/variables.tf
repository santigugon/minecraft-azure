variable "subscription_id" {
  description = "The ONLY subscription this project may deploy to."
  type        = string
  validation {
    condition     = var.subscription_id == "a3cc3906-f16d-4b9a-a2f1-e5d79ebca7a5"
    error_message = "This project may only be deployed to subscription a3cc3906-f16d-4b9a-a2f1-e5d79ebca7a5."
  }
}

variable "location" {
  type    = string
  default = "westus2"
}

variable "resource_group_name" {
  description = "Created by bootstrap (so CI roles can be scoped to it)."
  type        = string
  default     = "rg-minecraft"
}

variable "vm_size" {
  type    = string
  default = "Standard_F8as_v7"
}

variable "zone" {
  description = "Availability zone (Premium SSD v2 requires a zonal VM)."
  type        = string
  default     = "1"
}

variable "data_disk_gb" {
  type    = number
  default = 64
}

variable "discord_app_id" { type = string }
variable "discord_public_key" { type = string }
variable "discord_guild_id" { type = string }
variable "discord_owner_ids" { type = string }
variable "discord_play_role_ids" {
  type    = string
  default = ""
}

variable "release_publisher_principal_id" {
  description = "Object ID of the GitHub release-publisher service principal (from bootstrap)."
  type        = string
}

variable "infra_deployer_principal_id" {
  description = "Object ID of the GitHub infra-deployer service principal (from bootstrap)."
  type        = string
}

variable "operator_principal_ids" {
  description = "Humans who may read backups/state for maintenance (e.g. the owner)."
  type        = list(string)
  default     = []
}

variable "function_always_ready" {
  description = "Always-ready HTTP instances (0 or 1) to meet Discord's 3-second deadline."
  type        = number
  default     = 1
}

variable "cost_model" {
  description = "Retail prices used for the spend estimate (checked 2026-12-10, West US 2)."
  type = object({
    vm_hourly_usd     = number
    fixed_monthly_usd = number
    alert_levels_usd  = list(number)
    since             = string
  })
  default = { vm_hourly_usd = 0.546, fixed_monthly_usd = 20, alert_levels_usd = [100, 125, 140], since = "2026-12-11T04:20:00Z" }
}

variable "ceilings" {
  description = "Hard runtime ceilings enforced by the control plane (config can only lower them)."
  type = object({
    daily_hours        = number
    session_hours      = number
    monthly_hours      = number
    hard_monthly_hours = number
  })
  default = { daily_hours = 6, session_hours = 6, monthly_hours = 180, hard_monthly_hours = 190 }
}
