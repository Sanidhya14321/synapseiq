#!/usr/bin/env bash
set -euo pipefail
action="${1:-compile}"
case "$action" in
  compile)
    for template in infra/*.bicep; do az bicep build --file "$template" --stdout >/dev/null; done
    ;;
  what-if|apply)
    : "${AZURE_SUBSCRIPTION_ID:?An authorized Azure subscription ID is required}"
    : "${AZURE_RESOURCE_GROUP:?An authorized target resource group is required}"
    : "${SYNAPSEIQ_ARM_PARAMETERS:?Set the path to the reviewed Azure parameter file}"
    test -r "$SYNAPSEIQ_ARM_PARAMETERS"
    if [[ "$action" == apply ]]; then
      : "${SYNAPSEIQ_APPLY_RESOURCE_GROUP:?Name the authorized target again for deployment}"
      [[ "$AZURE_RESOURCE_GROUP" == "$SYNAPSEIQ_APPLY_RESOURCE_GROUP" ]]
      mkdir -p .synapseiq
      az deployment group create --subscription "$AZURE_SUBSCRIPTION_ID" --resource-group "$AZURE_RESOURCE_GROUP" --name synapseiq \
        --template-file infra/main.bicep --parameters "@$SYNAPSEIQ_ARM_PARAMETERS" \
        --query properties.outputs -o json > .synapseiq/azure-outputs.json
      printf '%s\n' 'Deployment outputs saved in .synapseiq/azure-outputs.json'
    else
      az deployment group what-if --subscription "$AZURE_SUBSCRIPTION_ID" --resource-group "$AZURE_RESOURCE_GROUP" \
        --template-file infra/main.bicep --parameters "@$SYNAPSEIQ_ARM_PARAMETERS"
    fi
    ;;
  *)
    printf '%s\n' 'Usage: bash automation/deploy.sh [compile|what-if|apply]' >&2
    exit 2
    ;;
esac
