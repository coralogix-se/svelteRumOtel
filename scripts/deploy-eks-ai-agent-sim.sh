#!/usr/bin/env bash
# Build (linux/amd64), push to ECR, and rollout workloads in ai-agent-sim.
# Prerequisites: aws ecr get-login-password | docker login ... ; kubectl configured.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

REGISTRY="${REGISTRY:-827602716714.dkr.ecr.us-west-2.amazonaws.com}"
NAMESPACE="${NAMESPACE:-ai-agent-sim}"
PLATFORM="${PLATFORM:-linux/amd64}"
# Prefer Docker Desktop's `desktop-linux` (docker driver) so host `docker login` applies; avoid a selected
# `docker-container` builder (e.g. img-builder) that cannot see host ECR creds. Override: BUILDX_BUILDER=...
if [[ -z "${BUILDX_BUILDER:-}" ]]; then
	if docker buildx inspect desktop-linux &>/dev/null; then
		BUILDX_BUILDER=desktop-linux
	else
		BUILDX_BUILDER=default
	fi
fi

# Manifests + Secret (from secret-generator.env via kustomize); restart collector so new OTLP keys load.
echo "==> kubectl apply -k deploy/k8s/ai-agent-sim/"
kubectl apply -k deploy/k8s/ai-agent-sim/

# Permanent HTTPS chat URLs (CloudFront on onlineboutique-dev.net) — ONLY the default
# coralogixDemo cluster. Other contexts (NvidaAITest, etc.) keep raw NLB http:// URLs.
# Force on/off: USE_PERMANENT_CHAT_DNS=1|0
apply_permanent_chat_dns_urls() {
	local ctx use_dns
	ctx="$(kubectl config current-context 2>/dev/null || true)"
	use_dns="${USE_PERMANENT_CHAT_DNS:-}"
	if [[ -z "$use_dns" ]]; then
		if [[ "$ctx" == *coralogixDemo* ]]; then
			use_dns=1
		else
			use_dns=0
		fi
	fi
	if [[ "$use_dns" == "1" ]]; then
		echo "==> Permanent chat DNS URLs enabled (context=${ctx})"
		kubectl -n "$NAMESPACE" set env cronjob/frontend-public-url-logger \
			PUBLIC_URL_TEAM_A=https://us2.onlineboutique-dev.net/ \
			PUBLIC_URL_TEAM_B=https://eu1.onlineboutique-dev.net/
	else
		echo "==> Permanent chat DNS URLs skipped (context=${ctx}); logger uses LoadBalancer http:// URLs"
		kubectl -n "$NAMESPACE" set env cronjob/frontend-public-url-logger \
			PUBLIC_URL_TEAM_A- PUBLIC_URL_TEAM_B- 2>/dev/null || true
	fi
}
apply_permanent_chat_dns_urls

echo "==> Rollout otel-collector-chatbot (Secret / ConfigMap)"
kubectl rollout restart deployment/otel-collector-chatbot -n "$NAMESPACE"
kubectl rollout status deployment/otel-collector-chatbot -n "$NAMESPACE" --timeout=300s

usage() {
	echo "Usage: ${0##*/} [all|backend|frontend|harness]"
	echo "  default: all — build+push backend, frontend, harness; rollout every app deployment."
	echo "  ENV: REGISTRY NAMESPACE PLATFORM BUILDX_BUILDER (auto: desktop-linux if present, else default)"
	echo "       SKIP_EKS_PUBLIC_URL_LOG=1 — skip NLB hostname poll and .logs/eks-frontend-public-urls.log append"
	echo "       SKIP_AI_CENTER_POLICY_SYNC=1 — skip AI Center evaluation/policy sync"
	echo "       USE_PERMANENT_CHAT_DNS=1|0 — force permanent us2/eu1.onlineboutique-dev.net logger URLs"
	echo "         (default: on only when kubectl context contains coralogixDemo)"
	echo "       CORALOGIX_AI_CENTER_API_KEY_TEAM_A / _TEAM_B — Personal API keys for policy sync"
	echo "       CX_PROFILE_TEAM_A / CX_PROFILE_TEAM_B — alternate cx profile names for policy sync"
	exit "${1:-0}"
}

case "${1:-all}" in
-h | --help | help) usage ;;
esac

TARGET="${1:-all}"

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

if [[ "$TARGET" == "all" ]]; then
	DEPS=(
		chat-backend-team-a
		chat-backend-team-b
		chat-frontend-team-a
		chat-frontend-team-b
		rum-harness-dual
	)
elif [[ "$TARGET" == "backend" ]]; then
	DEPS=(chat-backend-team-a chat-backend-team-b)
elif [[ "$TARGET" == "frontend" ]]; then
	DEPS=(chat-frontend-team-a chat-frontend-team-b)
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

# After frontend Services (type LoadBalancer) reconcile, write public http:// URLs for operators.
# Skip in CI or non-AWS: SKIP_EKS_PUBLIC_URL_LOG=1
log_frontend_public_urls() {
	local log_dir="$ROOT/.logs"
	local log_file="$log_dir/eks-frontend-public-urls.log"
	mkdir -p "$log_dir"
	local ts
	ts="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

	get_lb_host() {
		local svc="$1"
		local h
		h="$(kubectl get svc "$svc" -n "$NAMESPACE" -o jsonpath='{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)"
		if [[ -z "$h" ]]; then
			h="$(kubectl get svc "$svc" -n "$NAMESPACE" -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)"
		fi
		echo "$h"
	}

	local ha="" hb=""
	local i
	echo ""
	echo "==> Resolving AWS LoadBalancer hostnames for frontend Services (up to ~5m both; set SKIP_EKS_PUBLIC_URL_LOG=1 to skip)"
	for ((i = 1; i <= 60; i++)); do
		[[ -z "$ha" ]] && ha="$(get_lb_host chat-frontend-team-a)"
		[[ -z "$hb" ]] && hb="$(get_lb_host chat-frontend-team-b)"
		if [[ -n "$ha" && -n "$hb" ]]; then
			break
		fi
		sleep 5
	done

	local url_a url_b
	if [[ -n "$ha" ]]; then
		url_a="http://${ha}/"
	else
		url_a="(pending — kubectl get svc chat-frontend-team-a -n ${NAMESPACE} -w)"
	fi
	if [[ -n "$hb" ]]; then
		url_b="http://${hb}/"
	else
		url_b="(pending — kubectl get svc chat-frontend-team-b -n ${NAMESPACE} -w)"
	fi

	{
		echo "----- ${ts} (namespace=${NAMESPACE}) -----"
		echo "Team A (US2 stack / RUM + OTLP via collector :34317): ${url_a}"
		echo "Team B (EU1 stack / :34327): ${url_b}"
		echo ""
	} >>"$log_file"

	echo "Public frontend URLs (also appended to ${log_file}):"
	echo "  Team A: ${url_a}"
	echo "  Team B: ${url_b}"
}

if [[ "${SKIP_EKS_PUBLIC_URL_LOG:-}" != "1" ]]; then
	log_frontend_public_urls
else
	echo "==> SKIP_EKS_PUBLIC_URL_LOG=1 — not polling LoadBalancer hostnames."
fi

if [[ "${SKIP_AI_CENTER_POLICY_SYNC:-}" != "1" ]]; then
	echo "==> Sync AI Center evaluations / custom policies"
	# --yes: deploy scripts are non-interactive; credentials come from env / secret-generator.env / prompt.
	bash "$ROOT/scripts/sync-ai-center-policies.sh" --yes || {
		echo "WARN: AI Center policy sync failed (workloads still deployed). Re-run: npm run deploy:eks:policies" >&2
	}
else
	echo "==> SKIP_AI_CENTER_POLICY_SYNC=1 — not syncing AI Center policies."
fi

echo "==> Done."
