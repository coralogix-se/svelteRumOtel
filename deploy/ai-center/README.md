# AI Center policy desired state
#
# `desired-evaluations.json` and `desired-custom-evaluations.json` were exported from the
# live **onlineboutique-dev** (default `cx` profile) `svelte-chatbot` / `chat-api` app.
# Custom evaluations are intentionally empty for this app (team-level customs like
# "Financial Advice" stay in Coralogix but are not attached here).
#
# Deploy sync: `npm run deploy:eks:policies` or automatically from `npm run deploy:eks`
# (unless `SKIP_AI_CENTER_POLICY_SYNC=1`).
#
# Credentials (Personal / AI Center API keys — **not** Send-Your-Data / RUM / Guardrails keys):
#
# 1. Env vars: `CORALOGIX_AI_CENTER_API_KEY_TEAM_A`, `CORALOGIX_AI_CENTER_API_KEY_TEAM_B`
# 2. Or profile: `CX_PROFILE_TEAM_A` / `CX_PROFILE_TEAM_B` (existing `cx` profiles)
# 3. Or keys in gitignored `deploy/k8s/ai-agent-sim/secret-generator.env`
# 4. Or interactive prompt when deploying from a TTY
#
# See `scripts/sync-ai-center-policies.sh`.
