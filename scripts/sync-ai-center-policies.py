#!/usr/bin/env python3
"""Idempotently sync deploy/ai-center desired policies to a Coralogix team via `cx`."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
AI_DIR = ROOT / "deploy" / "ai-center"
DEFAULT_SECRET_ENV = ROOT / "deploy" / "k8s" / "ai-agent-sim" / "secret-generator.env"


def load_secret_env(path: Path) -> dict[str, str]:
	out: dict[str, str] = {}
	if not path.is_file():
		return out
	for line in path.read_text(encoding="utf-8").splitlines():
		line = line.strip()
		if not line or line.startswith("#") or "=" not in line:
			continue
		key, _, value = line.partition("=")
		out[key.strip()] = value.strip()
	return out


def cx_json(auth: list[str], args: list[str]) -> Any:
	proc = subprocess.run(
		["cx", *auth, *args, "-o", "json"],
		capture_output=True,
		text=True,
	)
	if proc.returncode != 0:
		raise RuntimeError((proc.stderr or proc.stdout or "").strip() or f"cx exit {proc.returncode}")
	raw = proc.stdout
	for i, ch in enumerate(raw):
		if ch in "[{":
			return json.loads(raw[i:])
	raise RuntimeError("no JSON in cx output")


def cx_write(auth: list[str], args: list[str], body: dict | None, *, dry_run: bool, yes: bool) -> None:
	cmd = ["cx", *auth, *args]
	tmp_path = None
	if body is not None:
		fd, tmp_path = tempfile.mkstemp(prefix="ai-center-", suffix=".json")
		os.close(fd)
		Path(tmp_path).write_text(json.dumps(body, indent=2), encoding="utf-8")
		# Normalize --from-file (drop placeholder "-" if present; always point at temp body).
		normalized: list[str] = []
		i = 0
		while i < len(args):
			if args[i] == "--from-file":
				i += 2 if i + 1 < len(args) else 1
				continue
			normalized.append(args[i])
			i += 1
		cmd = ["cx", *auth, *normalized, "--from-file", tmp_path]
	if yes:
		cmd.append("--yes")
	safe_cmd = []
	skip_next = False
	for part in cmd:
		if skip_next:
			safe_cmd.append("***")
			skip_next = False
			continue
		if part in {"--api-key", "-k"}:
			safe_cmd.append(part)
			skip_next = True
			continue
		safe_cmd.append(part)
	print("  $", " ".join(safe_cmd[:14]) + (" ..." if len(safe_cmd) > 14 else ""))
	if dry_run:
		if body is not None:
			print("    body:", json.dumps(body)[:240])
		if tmp_path:
			Path(tmp_path).unlink(missing_ok=True)
		return
	try:
		proc = subprocess.run(cmd, capture_output=True, text=True)
		if proc.returncode != 0:
			raise RuntimeError((proc.stderr or proc.stdout or "").strip() or f"cx write exit {proc.returncode}")
	finally:
		if tmp_path:
			Path(tmp_path).unlink(missing_ok=True)


def config_key(cfg: dict) -> str:
	return next(iter(cfg.keys())) if cfg else ""


def find_eval(existing: list[dict], target: str, cfg: dict) -> dict | None:
	key = config_key(cfg)
	for e in existing:
		if e.get("target") != target:
			continue
		if config_key(e.get("config") or {}) != key:
			continue
		return e
	return None


def prompt_api_key(label: str, region: str) -> str | None:
	if not sys.stdin.isatty():
		return None
	print(f"\nAI Center credentials missing for: {label} (region={region})", file=sys.stderr)
	print(
		"Need a Coralogix Personal/API key with AI Center access "
		"(not Send-Your-Data / RUM / Guardrails).",
		file=sys.stderr,
	)
	try:
		import getpass

		key = getpass.getpass("Paste API key (empty to skip this environment): ")
	except Exception:
		return None
	key = (key or "").strip()
	return key or None


def resolve_auth(env: dict[str, Any], secrets: dict[str, str]) -> list[str] | None:
	api_key_env = env.get("apiKeyEnv") or ""
	secret_file_key = env.get("apiKeySecretFileKey") or ""
	profile_env = env.get("profileEnv") or ""
	default_profile = env.get("defaultProfile") or ""
	region = env.get("region") or "us2"
	label = env.get("label") or env.get("id") or "unknown"

	key = os.environ.get(api_key_env, "").strip() if api_key_env else ""
	if not key and secret_file_key:
		key = (secrets.get(secret_file_key) or "").strip()
	if key and key != "REPLACE_ME":
		return ["--api-key", key, "--region", region]

	profile = os.environ.get(profile_env, "").strip() if profile_env else ""
	if not profile and default_profile:
		profile = default_profile
	if profile:
		return ["-p", profile]

	prompted = prompt_api_key(label, region)
	if prompted:
		return ["--api-key", prompted, "--region", region]
	return None


def as_list(payload: Any, *keys: str) -> list:
	if isinstance(payload, list):
		return payload
	if isinstance(payload, dict):
		for k in keys:
			v = payload.get(k)
			if isinstance(v, list):
				return v
	return []


def sync_environment(
	env: dict[str, Any],
	*,
	desired_evals: dict,
	desired_custom: dict,
	secrets: dict[str, str],
	dry_run: bool,
	yes: bool,
) -> None:
	label = env.get("label") or env["id"]
	application = env.get("application") or desired_evals.get("application") or "svelte-chatbot"
	subsystem = env.get("subsystem") or desired_evals.get("subsystem") or "chat-api"

	print(f"\n==> AI Center policy sync: {label} ({env['id']})")
	auth = resolve_auth(env, secrets)
	if auth is None:
		api_key_env = env.get("apiKeyEnv") or "CORALOGIX_AI_CENTER_API_KEY_*"
		profile_env = env.get("profileEnv") or "CX_PROFILE_*"
		secret_key = env.get("apiKeySecretFileKey") or "coralogix-ai-center-api-key-*"
		print(
			f"WARN: no credentials for {label} — skipping. "
			f"Set {api_key_env}, {profile_env}, or {secret_key} in secret-generator.env.",
			file=sys.stderr,
		)
		return

	try:
		cx_json(auth, ["ai-center", "applications", "list"])
	except Exception as exc:
		print(f"WARN: AI Center auth failed for {label} — skipping.\n  {exc}", file=sys.stderr)
		return

	existing = as_list(
		cx_json(
			auth,
			[
				"ai-center",
				"evaluations",
				"list",
				"--application",
				application,
				"--subsystem",
				subsystem,
			],
		)
	)

	created = updated = skipped = 0
	for want in desired_evals.get("evaluations") or []:
		target = want["target"]
		cfg = want["config"]
		enabled = want.get("isEnabled", True)
		body = {
			"application": application,
			"subsystem": subsystem,
			"target": target,
			"config": cfg,
			"isEnabled": enabled,
		}
		match = find_eval(existing, target, cfg)
		if match is None:
			print(f"  CREATE evaluation {config_key(cfg)}/{target}")
			cx_write(auth, ["ai-center", "evaluations", "create", "--from-file", "-"], body, dry_run=dry_run, yes=yes)
			created += 1
			continue
		if match.get("config") != cfg or bool(match.get("isEnabled", True)) != bool(enabled):
			print(f"  UPDATE evaluation {match['id']} {config_key(cfg)}/{target}")
			cx_write(
				auth,
				["ai-center", "evaluations", "update", match["id"], "--from-file", "-"],
				{"config": cfg, "isEnabled": enabled, "target": target},
				dry_run=dry_run,
				yes=yes,
			)
			updated += 1
		else:
			print(f"  OK evaluation {config_key(cfg)}/{target}")
			skipped += 1

	apps = as_list(cx_json(auth, ["ai-center", "applications", "list"]))
	app_id = next(
		(
			a.get("id")
			for a in apps
			if a.get("application") == application and a.get("subsystem") == subsystem
		),
		None,
	)
	if app_id is None and not dry_run:
		print(
			f"  WARN: AI application {application}/{subsystem} not listed yet "
			"(appears after GenAI traffic). Custom policies may need attach later."
		)

	all_customs = as_list(
		cx_json(auth, ["ai-center", "custom-evaluations", "list"]),
		"customEvaluations",
		"items",
	)

	for want in desired_custom.get("customEvaluations") or []:
		name = want["name"]
		existing_custom = next((c for c in all_customs if c.get("name") == name), None)
		body = {
			"name": want["name"],
			"description": want.get("description") or "",
			"instructions": want["instructions"],
			"violates": want.get("violates") or "",
			"safe": want.get("safe") or "",
			"examples": want.get("examples") or [],
			"shouldIncludeSystemPrompt": want.get("shouldIncludeSystemPrompt", False),
			"policyType": want.get("policyType") or "quality",
		}
		if existing_custom is None:
			print(f"  CREATE custom evaluation '{name}'")
			if app_id:
				body["applicationIds"] = [app_id]
			cx_write(
				auth,
				["ai-center", "custom-evaluations", "create", "--from-file", "-"],
				body,
				dry_run=dry_run,
				yes=yes,
			)
			created += 1
			if not dry_run:
				all_customs = as_list(
					cx_json(auth, ["ai-center", "custom-evaluations", "list"]),
					"customEvaluations",
					"items",
				)
				existing_custom = next((c for c in all_customs if c.get("name") == name), None)
		else:
			print(f"  OK custom evaluation '{name}' ({existing_custom.get('id')})")
			skipped += 1

		if existing_custom and app_id:
			linked = set(existing_custom.get("applicationIds") or [])
			if app_id not in linked:
				print(f"  ATTACH custom '{name}' → {application}/{subsystem}")
				if dry_run:
					print("    dry-run attach")
				else:
					cmd = [
						"cx",
						*auth,
						"ai-center",
						"custom-evaluations",
						"add",
						existing_custom["id"],
						app_id,
					]
					if yes:
						cmd.append("--yes")
					proc = subprocess.run(cmd, capture_output=True, text=True)
					if proc.returncode != 0:
						raise RuntimeError((proc.stderr or proc.stdout or "").strip())
				updated += 1
			else:
				print(f"  OK custom '{name}' already linked to app")

	print(f"  Summary: created={created} updated={updated} skipped={skipped} dry_run={dry_run}")


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--dry-run", action="store_true")
	parser.add_argument("--yes", action="store_true", help="Pass --yes to cx write commands")
	parser.add_argument(
		"--secret-env",
		default=str(DEFAULT_SECRET_ENV),
		help="Path to secret-generator.env (gitignored)",
	)
	parser.add_argument(
		"--only",
		action="append",
		default=[],
		help="Only sync this environment id (repeatable)",
	)
	args = parser.parse_args()

	if os.environ.get("SKIP_AI_CENTER_POLICY_SYNC", "").strip() == "1":
		print("==> SKIP_AI_CENTER_POLICY_SYNC=1 — not syncing AI Center policies.")
		return 0

	envs_doc = json.loads((AI_DIR / "environments.json").read_text(encoding="utf-8"))
	desired_evals = json.loads((AI_DIR / "desired-evaluations.json").read_text(encoding="utf-8"))
	desired_custom = json.loads((AI_DIR / "desired-custom-evaluations.json").read_text(encoding="utf-8"))
	secrets = load_secret_env(Path(args.secret_env))

	environments = envs_doc.get("environments") or []
	if args.only:
		wanted = set(args.only)
		environments = [e for e in environments if e.get("id") in wanted]

	for env in environments:
		sync_environment(
			env,
			desired_evals=desired_evals,
			desired_custom=desired_custom,
			secrets=secrets,
			dry_run=args.dry_run,
			yes=args.yes,
		)

	print("\n==> AI Center policy sync finished.")
	return 0


if __name__ == "__main__":
	try:
		raise SystemExit(main())
	except KeyboardInterrupt:
		raise SystemExit(130)
	except Exception as exc:
		print(f"ERROR: {exc}", file=sys.stderr)
		raise SystemExit(1)
