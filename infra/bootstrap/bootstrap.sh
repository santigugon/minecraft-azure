#!/usr/bin/env bash
# One-time (idempotent) bootstrap, run with the owner's `az login` credentials:
#   • resource groups (state + main) in the ONE allowed subscription
#   • Terraform state storage (Entra-only, versioned, soft-delete, delete lock)
#   • GitHub OIDC identities (no secrets): infra deployer + release publisher
#   • GitHub repo variables, environments and branch protection
set -euo pipefail

SUB="a3cc3906-f16d-4b9a-a2f1-e5d79ebca7a5"   # the only subscription this project may use
LOC="westus2"
RG_MAIN="rg-minecraft"
RG_STATE="rg-mc-tfstate"
REPO="${GITHUB_REPO:?set GITHUB_REPO=owner/name}"
HERE="$(cd "$(dirname "$0")" && pwd)"
# GitHub OIDC subjects for new repos use immutable IDs: repo:<owner>@<owner_id>/<repo>@<repo_id>
OIDC_SUBJECT_PREFIX="repo:$(gh api "repos/$REPO" --jq '.owner.login + "@" + (.owner.id|tostring) + "/" + .name + "@" + (.id|tostring)')"
INFRA="$(dirname "$HERE")"

az account show --subscription "$SUB" >/dev/null
TENANT=$(az account show --subscription "$SUB" --query tenantId -o tsv)
ME=$(az ad signed-in-user show --query id -o tsv)
echo "subscription $SUB, tenant $TENANT"

# ── resource groups ──
az group create --subscription "$SUB" -n "$RG_STATE" -l "$LOC" --tags project=minecraft purpose=tfstate -o none
az group create --subscription "$SUB" -n "$RG_MAIN" -l "$LOC" --tags project=minecraft -o none

# ── state storage ──
SA=$(az storage account list --subscription "$SUB" -g "$RG_STATE" --query "[0].name" -o tsv)
if [ -z "$SA" ]; then
  SA="stmctf$(openssl rand -hex 4)"
  az storage account create --subscription "$SUB" -g "$RG_STATE" -n "$SA" -l "$LOC" --sku Standard_LRS --kind StorageV2 \
    --min-tls-version TLS1_2 --allow-blob-public-access false --allow-shared-key-access false \
    --https-only true --tags project=minecraft purpose=tfstate -o none
fi
SA_ID=$(az storage account show --subscription "$SUB" -g "$RG_STATE" -n "$SA" --query id -o tsv)
az storage account blob-service-properties update --subscription "$SUB" -g "$RG_STATE" --account-name "$SA" \
  --enable-versioning true --enable-delete-retention true --delete-retention-days 30 \
  --enable-container-delete-retention true --container-delete-retention-days 30 -o none
az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
  --role "Storage Blob Data Contributor" --scope "$SA_ID" -o none 2>/dev/null || true
for i in $(seq 1 30); do
  az storage container create --account-name "$SA" -n tfstate --auth-mode login -o none 2>/dev/null && break
  sleep 10   # RBAC propagation
done
az lock create --subscription "$SUB" -n protect-tfstate -g "$RG_STATE" --lock-type CanNotDelete \
  --notes "Terraform state for the Minecraft server" -o none

cat > "$INFRA/backend.hcl" <<EOF
resource_group_name  = "$RG_STATE"
storage_account_name = "$SA"
container_name       = "tfstate"
key                  = "minecraft.tfstate"
use_azuread_auth     = true
subscription_id      = "$SUB"
tenant_id            = "$TENANT"
EOF

# ── GitHub OIDC identities ──
mkapp() { # name env -> prints "appId objectId(sp)"
  local name=$1 env=$2 app sp
  app=$(az ad app list --display-name "$name" --query "[0].appId" -o tsv)
  [ -n "$app" ] || app=$(az ad app create --display-name "$name" --query appId -o tsv)
  sp=$(az ad sp list --filter "appId eq '$app'" --query "[0].id" -o tsv)
  [ -n "$sp" ] || sp=$(az ad sp create --id "$app" --query id -o tsv)
  if ! az ad app federated-credential list --id "$app" --query "[?name=='gh-$env']" -o tsv | grep -q .; then
    az ad app federated-credential create --id "$app" --parameters "{
      \"name\": \"gh-$env\", \"issuer\": \"https://token.actions.githubusercontent.com\",
      \"subject\": \"$OIDC_SUBJECT_PREFIX:environment:$env\", \"audiences\": [\"api://AzureADTokenExchange\"]}" -o none
  fi
  echo "$app $sp"
}
read -r INFRA_APP INFRA_SP < <(mkapp "gh-minecraft-infra" infra)
read -r REL_APP REL_SP < <(mkapp "gh-minecraft-release" release)
RG_ID=$(az group show --subscription "$SUB" -n "$RG_MAIN" --query id -o tsv)
assign() { az role assignment create --assignee-object-id "$1" --assignee-principal-type ServicePrincipal --role "$2" --scope "$3" -o none; }
assign "$INFRA_SP" "Contributor" "$RG_ID"
assign "$INFRA_SP" "User Access Administrator" "$RG_ID"         # role assignments + locks inside the RG only
assign "$INFRA_SP" "Storage Blob Data Contributor" "$SA_ID"     # Terraform state
assign "$INFRA_SP" "Reader" "$SA_ID"
assign "$INFRA_SP" "Cost Management Contributor" "/subscriptions/$SUB"   # budget alerts only

# ── local tfvars for the owner's machine (git-ignored) ──
cat > "$INFRA/identities.auto.tfvars.json" <<EOF
{ "subscription_id": "$SUB",
  "release_publisher_principal_id": "$REL_SP",
  "infra_deployer_principal_id": "$INFRA_SP",
  "operator_principal_ids": ["$ME"] }
EOF

# ── GitHub: variables (not secrets — OIDC needs none), environments, protection ──
gh variable set AZURE_TENANT_ID -R "$REPO" -b "$TENANT"
gh variable set AZURE_SUBSCRIPTION_ID -R "$REPO" -b "$SUB"
gh variable set AZURE_CLIENT_ID_INFRA -R "$REPO" -b "$INFRA_APP"
gh variable set AZURE_CLIENT_ID_RELEASE -R "$REPO" -b "$REL_APP"
gh variable set INFRA_DEPLOYER_PRINCIPAL_ID -R "$REPO" -b "$INFRA_SP"
gh variable set RELEASE_PUBLISHER_PRINCIPAL_ID -R "$REPO" -b "$REL_SP"
gh variable set OPERATOR_PRINCIPAL_IDS -R "$REPO" -b "[\"$ME\"]"
echo "bootstrap done: state=$SA infra_app=$INFRA_APP release_app=$REL_APP"
