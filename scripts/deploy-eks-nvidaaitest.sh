#!/usr/bin/env bash
# Deploy single-US2 svelte RUM stack to NvidaAITest (overlay: deploy/k8s/nvidaaitest).
# Prerequisites: aws ecr login; kubectl context NvidaAITest (or any context on that cluster).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

REGISTRY="${REGISTRY:-827602716714.dkr.ecr.us-west-2.amazonaws.com}"
NAMESPACE="${NAMESPACE:-ai-agent-sim}"
PLATFORM="${PLATFORM:-linux/amd64}"
OVERLAY="${OVERLAY:-deploy/k8s/nvidaaitest}"

if [[ -z "${BUILDX_BUILDER:-}" ]]; then
	if docker buildx inspect desktop-linux &>/dev/null; then
		BUILDX_BUILDER=desktop-linux
	else
		BUILDX_BUILDER=default
	fi
fi

usage() {
	echo "Usage: ${0##*/} [all|backend|frontend|harness|apply]"
	echo "  default: all — apply overlay, build+push images, rollout US2 chat + harness."
	echo "  apply — manifests/secret only (no image build)."
	exit "${1:-0}"
}

case "${1:-all}" in
-h | --help | help) usage ;;
esac
TARGET="${1:-all}"

echo "==> kubectl apply -k ${OVERLAY}"
kubectl apply -k "$OVERLAY"

# Ensure leftover dual-stack Team B is gone (kustomize delete only affects this apply set;
# prune is not used, so remove explicitly if still present from earlier dual deploy).
kubectl -n "$NAMESPACE" delete deploy,svc \
	chat-backend-team-b chat-frontend-team-b \
	--ignore-not-found >/dev/null 2>&1 || true
kubectl -n "$NAMESPACE" delete daemonset,sa,configmap,clusterrole,clusterrolebinding \
	-l app=otel-ebpf-profiler --ignore-not-found >/dev/null 2>&1 || true

# Never publish onlineboutique-dev.net permanent DNS from this cluster — raw NLB only.
kubectl -n "$NAMESPACE" set env cronjob/frontend-public-url-logger \
	PUBLIC_URL_TEAM_A- PUBLIC_URL_TEAM_B- 2>/dev/null || true

echo "==> Rollout otel-collector-chatbot"
kubectl rollout restart deployment/otel-collector-chatbot -n "$NAMESPACE"
kubectl rollout status deployment/otel-collector-chatbot -n "$NAMESPACE" --timeout=300s

if [[ "$TARGET" == "apply" ]]; then
	kubectl rollout restart deployment/rum-harness-dual -n "$NAMESPACE" || true
	kubectl create job --from=cronjob/frontend-public-url-logger "frontend-public-url-logger-manual-$(date +%s)" -n "$NAMESPACE" 2>/dev/null || true
	echo "==> apply-only done"
	exit 0
fi

want() {
	case "$TARGET" in
	all) return 0 ;;
	backend | frontend | harness) [[ "$TARGET" == "$1" ]] ;;
	*) echo "Unknown target: $TARGET" >&2; usage 2 ;;
	esac
}

build_push() {
	local name="$1" file="$2"
	echo "==> Build & push ${REGISTRY}/${name}:latest ($PLATFORM) [buildx builder=${BUILDX_BUILDER}]"
	docker buildx build --builder "${BUILDX_BUILDER}" --platform "$PLATFORM" \
		-t "${REGISTRY}/${name}:latest" \
		-f "$file" \
		. \
		--push
}

if want backend; then
	build_push svelte-chatbot-backend deploy/docker/Dockerfile.backend
fi
if want frontend; then
	build_push svelte-chatbot-frontend deploy/docker/Dockerfile.frontend
fi
if want harness; then
	build_push svelte-chatbot-rum-harness deploy/docker/Dockerfile.harness
fi

DEPS=()
if [[ "$TARGET" == "all" ]]; then
	DEPS=(chat-backend-team-a chat-frontend-team-a rum-harness-dual)
elif [[ "$TARGET" == "backend" ]]; then
	DEPS=(chat-backend-team-a)
elif [[ "$TARGET" == "frontend" ]]; then
	DEPS=(chat-frontend-team-a)
else
	DEPS=(rum-harness-dual)
fi

echo "==> Rollout restart (${DEPS[*]}) in ns/${NAMESPACE}"
for d in "${DEPS[@]}"; do
	kubectl rollout restart "deployment/$d" -n "$NAMESPACE"
done
for d in "${DEPS[@]}"; do
	kubectl rollout status "deployment/$d" -n "$NAMESPACE" --timeout=240s
done

# Kick URL logger once so Coralogix gets the US2-only line immediately.
kubectl create job --from=cronjob/frontend-public-url-logger \
	"frontend-public-url-logger-manual-$(date +%s)" -n "$NAMESPACE" 2>/dev/null || true

HA="$(kubectl get svc chat-frontend-team-a -n "$NAMESPACE" -o jsonpath='{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)"
echo ""
echo "==> NvidaAITest US2 frontend: ${HA:+http://${HA}/}${HA:-'(NLB pending)'}"
