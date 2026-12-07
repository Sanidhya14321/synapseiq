#!/usr/bin/env bash
# Build and push the three service images for one immutable revision to any OCI registry
# (GHCR, Docker Hub, ECR, ACR, ...). Log in to the registry first (`docker login <registry>`).
#   REGISTRY=ghcr.io/<owner> REVISION=$(git rev-parse HEAD) automation/release.sh
set -euo pipefail
: "${REGISTRY:?Set the target registry, e.g. ghcr.io/<owner>}"
: "${REVISION:?Set the immutable git revision to publish}"
[[ "$REVISION" =~ ^[a-f0-9]{40}$ ]]
[[ "$(git rev-parse HEAD)" == "$REVISION" ]]
for image in backend curator chat; do
  dockerfile="$([[ $image == chat ]] && echo ui || echo "$image")/Dockerfile"
  docker build -f "$dockerfile" -t "$REGISTRY/synapseiq-$image:$REVISION" .
  docker push "$REGISTRY/synapseiq-$image:$REVISION"
done
