#!/bin/sh
# Resolve the current python:3.12-slim digest and pin it in the Dockerfile.
# Re-run only when you deliberately want a newer base image.
set -eu

IMAGE="python:3.12-slim"

docker pull --quiet "$IMAGE" >/dev/null
DIGEST_REF=$(docker inspect --format '{{index .RepoDigests 0}}' "$IMAGE")
DIGEST=${DIGEST_REF#*@}

case "$DIGEST" in
  sha256:*) ;;
  *) echo "could not resolve a digest for $IMAGE (got: $DIGEST_REF)" >&2; exit 1 ;;
esac

sed -i.bak -E "s#^ARG PYTHON_IMAGE=python:3\.12-slim@sha256:[A-Za-z0-9_]+#ARG PYTHON_IMAGE=${IMAGE}@${DIGEST}#" Dockerfile
rm -f Dockerfile.bak

grep -q "${DIGEST}" Dockerfile || { echo "Dockerfile was not updated" >&2; exit 1; }
echo "Pinned ${IMAGE}@${DIGEST}"
