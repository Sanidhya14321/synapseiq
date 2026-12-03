#!/usr/bin/env bash
set -euo pipefail
: "${ACR_NAME:?Set an authorized target ACR resource name}"
: "${REVISION:?Set the immutable git revision to publish}"
[[ "$ACR_NAME" =~ ^[a-zA-Z0-9]{5,50}$ && "$REVISION" =~ ^[a-f0-9]{40}$ ]]
[[ "$(git rev-parse HEAD)" == "$REVISION" ]]
registry="$(az acr show --name "$ACR_NAME" --query loginServer --output tsv)"
az acr login --name "$ACR_NAME"
docker build -f backend/Dockerfile -t "$registry/synapseiq-backend:$REVISION" .
docker build -f curator/Dockerfile -t "$registry/synapseiq-curator:$REVISION" .
docker build -f ui/Dockerfile -t "$registry/synapseiq-chat:$REVISION" .
docker build -f functions/Dockerfile -t "$registry/synapseiq-functions:$REVISION" functions
for image in backend curator chat functions; do
  docker push "$registry/synapseiq-$image:$REVISION"
done
