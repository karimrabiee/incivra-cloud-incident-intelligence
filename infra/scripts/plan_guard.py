#!/usr/bin/env python3
"""Read a Terraform plan (JSON) and say what a human must look at before approving it.

    terraform show -json tfplan > plan.json
    python3 infra/scripts/plan_guard.py plan.json --strict      # production
    python3 infra/scripts/plan_guard.py plan.json               # dev: problems are warnings

It prints a Markdown report (the pipeline adds it to the run summary, which is what the
reviewer reads before approving) and exits 1 when the plan breaks a hard rule and --strict is set.

Three kinds of finding, from most to least serious:

  BLOCKED    a rule below is broken. Production refuses to continue.
  ATTENTION  security-relevant resources change (firewall, IAM, keys, database, listeners).
             Never blocks, but the reviewer must read these lines.
  CHANGES    everything else, grouped by action.

To allow something this guard blocks, change the rule in this file in a reviewed pull request.
Standard library only, so it runs anywhere Python runs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# --- Rules ------------------------------------------------------------------------------

# Only these may be deleted or replaced by a normal deployment. A new task definition revision
# is created for every release; terraform_data holds the migration step.
MAY_BE_REPLACED = {"aws_ecs_task_definition", "terraform_data"}

# Changes to these are always listed first for the reviewer.
ATTENTION_PREFIXES = (
    "aws_iam_",
    "aws_kms_",
    "aws_security_group",
    "aws_vpc_security_group_",
    "aws_network_acl",
    "aws_route",
    "aws_lb_listener",
    "aws_wafv2_",
    "aws_db_instance",
    "aws_secretsmanager_",
    "aws_sns_topic_policy",
    "aws_s3_bucket_policy",
    "aws_nat_gateway",
    "aws_internet_gateway",
)

ADMIN_POLICIES = ("AdministratorAccess", "PowerUserAccess", "IAMFullAccess")
WEB_PORTS = {80, 443}
WORLD = {"0.0.0.0/0", "::/0"}


# --- Helpers ------------------------------------------------------------------------------


def _after(change: dict) -> dict:
    return (change.get("change") or {}).get("after") or {}


def _unknown(change: dict) -> dict:
    return (change.get("change") or {}).get("after_unknown") or {}


def _actions(change: dict) -> list[str]:
    return (change.get("change") or {}).get("actions") or []


def _is_removed(change: dict) -> bool:
    return "delete" in _actions(change)  # includes replacement (["delete", "create"])


def _ports_are_web_only(low: int | None, high: int | None) -> bool:
    if low is None or high is None:
        return False  # "all traffic" rules have no ports
    return low in WEB_PORTS and high in WEB_PORTS


def _statements(policy_json: str) -> list[dict]:
    try:
        document = json.loads(policy_json)
    except (TypeError, ValueError):
        return []
    statements = document.get("Statement", [])
    return [statements] if isinstance(statements, dict) else list(statements)


def _as_list(value: object) -> list:
    return value if isinstance(value, list) else [value]


# --- One function per rule. Each returns a list of human-readable problems. ---------------


def rule_unexpected_deletion(change: dict, strict: bool) -> list[str]:
    if _is_removed(change) and change["type"] not in MAY_BE_REPLACED:
        verb = "replaced" if "create" in _actions(change) else "deleted"
        return [f"{change['address']} would be {verb}"]
    return []


def rule_world_open_ingress(change: dict, strict: bool) -> list[str]:
    after = _after(change)
    problems = []
    if change["type"] == "aws_vpc_security_group_ingress_rule":
        open_to_world = after.get("cidr_ipv4") in WORLD or after.get("cidr_ipv6") in WORLD
        if open_to_world and not _ports_are_web_only(after.get("from_port"), after.get("to_port")):
            problems.append(f"{change['address']} opens a non-web port to the whole internet")
    if change["type"] == "aws_security_group":
        for rule in after.get("ingress") or []:
            open_to_world = WORLD & set(
                (rule.get("cidr_blocks") or []) + (rule.get("ipv6_cidr_blocks") or [])
            )
            if open_to_world and not _ports_are_web_only(
                rule.get("from_port"), rule.get("to_port")
            ):
                problems.append(f"{change['address']} has an inline rule open to the internet")
    return problems


def rule_database_exposure(change: dict, strict: bool) -> list[str]:
    if change["type"] != "aws_db_instance":
        return []
    after = _after(change)
    problems = []
    if after.get("publicly_accessible") is True:
        problems.append(f"{change['address']} would be publicly accessible")
    if after.get("storage_encrypted") is False:
        problems.append(f"{change['address']} would be unencrypted")
    if strict and after.get("deletion_protection") is False:
        problems.append(f"{change['address']} would lose deletion protection in production")
    if strict and after.get("skip_final_snapshot") is True:
        problems.append(f"{change['address']} would skip its final snapshot in production")
    return problems


def rule_database_tls(change: dict, strict: bool) -> list[str]:
    if change["type"] != "aws_db_parameter_group":
        return []
    if _actions(change) == ["delete"]:  # nothing left to check; replacement is still checked
        return []
    value = None
    for parameter in _after(change).get("parameter") or []:
        if parameter.get("name") == "rds.force_ssl":
            value = parameter.get("value")
    if value != "1":
        return [f"{change['address']} does not force TLS (rds.force_ssl must be 1)"]
    return []


def rule_admin_iam(change: dict, strict: bool) -> list[str]:
    after = _after(change)
    problems = []
    if change["type"] == "aws_iam_role_policy_attachment":
        arn = str(after.get("policy_arn") or "")
        if arn.endswith(ADMIN_POLICIES):
            problems.append(f"{change['address']} attaches {arn.rsplit('/', 1)[-1]}")
    if change["type"] in {"aws_iam_role_policy", "aws_iam_policy", "aws_iam_user_policy"}:
        for statement in _statements(after.get("policy")):
            actions = _as_list(statement.get("Action", []))
            if statement.get("Effect") == "Allow" and any(a in ("*", "*:*") for a in actions):
                problems.append(f"{change['address']} allows every action (Action: *)")
    return problems


def rule_listener_and_keys(change: dict, strict: bool) -> list[str]:
    after = _after(change)
    problems = []
    if change["type"] == "aws_kms_key" and after.get("enable_key_rotation") is False:
        problems.append(f"{change['address']} would have key rotation turned off")
    if strict and change["type"] == "aws_lb_listener" and after.get("port") == 80:
        actions = after.get("default_action") or []
        if any(a.get("type") != "redirect" for a in actions):
            problems.append(f"{change['address']} serves plain HTTP in production (must redirect)")
    return problems


RULES = [
    rule_unexpected_deletion,
    rule_world_open_ingress,
    rule_database_exposure,
    rule_database_tls,
    rule_admin_iam,
    rule_listener_and_keys,
]


# --- Report ---------------------------------------------------------------------------------


def analyse(plan: dict, strict: bool) -> tuple[list[str], list[str], dict[str, list[str]]]:
    """Returns (blocked, attention, changes by action)."""
    blocked: list[str] = []
    attention: list[str] = []
    by_action: dict[str, list[str]] = {}
    for change in plan.get("resource_changes", []):
        actions = _actions(change)
        if actions in (["no-op"], ["read"], []):
            continue
        label = "+".join(actions)
        by_action.setdefault(label, []).append(change["address"])
        for rule in RULES:
            blocked.extend(rule(change, strict))
        if change["type"].startswith(ATTENTION_PREFIXES):
            line = f"{label}: {change['address']}"
            # A value only known after apply cannot be checked by the rules above.
            if "policy" in _unknown(change):
                line += " (policy content is not known until apply: read the code)"
            attention.append(line)
    return blocked, attention, by_action


def render(
    blocked: list[str], attention: list[str], by_action: dict[str, list[str]], strict: bool
) -> str:
    out = ["### Terraform plan review", ""]
    mode = "production (strict)" if strict else "development (problems are warnings)"
    out += [f"Mode: {mode}", ""]
    if blocked:
        out += ["#### BLOCKED" if strict else "#### WARNING: rules broken", ""]
        out += [f"- {line}" for line in blocked] + [""]
    else:
        out += ["No rule is broken.", ""]
    if attention:
        out += ["#### ATTENTION: security-relevant changes, read these", ""]
        out += [f"- `{line}`" for line in attention] + [""]
    out += ["#### All changes", ""]
    if not by_action:
        out += ["Nothing changes.", ""]
    for action, addresses in sorted(by_action.items()):
        out += [f"**{action}** ({len(addresses)})", ""]
        out += [f"- `{a}`" for a in sorted(addresses)] + [""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("plan_json", type=Path)
    parser.add_argument("--strict", action="store_true", help="production: broken rules fail")
    args = parser.parse_args(argv)

    plan = json.loads(args.plan_json.read_text())
    blocked, attention, by_action = analyse(plan, args.strict)
    print(render(blocked, attention, by_action, args.strict))
    return 1 if (blocked and args.strict) else 0


if __name__ == "__main__":
    sys.exit(main())
