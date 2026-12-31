"""The plan guard: what it blocks, what it only highlights, what it lets through."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "scripts" / "plan_guard.py"
spec = importlib.util.spec_from_file_location("plan_guard", SCRIPT)
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def change(rtype: str, actions: list[str], after: dict | None = None, name: str = "x", **extra):
    return {
        "address": f"module.platform.{rtype}.{name}",
        "type": rtype,
        "change": {"actions": actions, "after": after or {}, "after_unknown": extra},
    }


def plan(*changes: dict) -> dict:
    return {"resource_changes": list(changes)}


def blocked(*changes: dict, strict: bool = True) -> list[str]:
    return guard.analyse(plan(*changes), strict)[0]


def test_a_normal_release_passes() -> None:
    result = blocked(
        change("aws_ecs_task_definition", ["delete", "create"], name="api"),
        change("aws_ecs_task_definition", ["delete", "create"], name="worker"),
        change("terraform_data", ["delete", "create"], name="migrate"),
        change("aws_ecs_service", ["update"], name="api"),
    )
    assert result == []


@pytest.mark.parametrize("actions", [["delete"], ["delete", "create"], ["create", "delete"]])
def test_deleting_or_replacing_anything_else_is_blocked(actions: list[str]) -> None:
    result = blocked(change("aws_db_instance", actions, {"storage_encrypted": True}, name="this"))
    assert any("aws_db_instance.this" in line for line in result)


def test_database_without_forced_tls_is_blocked() -> None:
    after = {"parameter": [{"name": "rds.force_ssl", "value": "0"}]}
    assert blocked(change("aws_db_parameter_group", ["update"], after))


def test_database_with_forced_tls_passes() -> None:
    after = {"parameter": [{"name": "rds.force_ssl", "value": "1"}]}
    assert not blocked(change("aws_db_parameter_group", ["update"], after))


def test_database_with_forced_tls_as_a_number_passes() -> None:
    after = {"parameter": [{"name": "rds.force_ssl", "value": 1}]}
    assert not blocked(change("aws_db_parameter_group", ["update"], after))


def test_database_without_the_tls_setting_is_blocked() -> None:
    after = {"parameter": []}
    assert blocked(change("aws_db_parameter_group", ["create"], after), strict=True)
    assert blocked(change("aws_db_parameter_group", ["create"], after), strict=False)


def test_database_parameter_group_is_listed_for_attention() -> None:
    after = {"parameter": [{"name": "rds.force_ssl", "value": "1"}]}
    attention = guard.analyse(plan(change("aws_db_parameter_group", ["update"], after)), True)[1]
    assert len(attention) == 1


def test_replacing_a_parameter_group_still_checks_tls() -> None:
    after = {"parameter": [{"name": "rds.force_ssl", "value": "0"}]}
    result = blocked(change("aws_db_parameter_group", ["create", "delete"], after))
    assert len(result) == 2  # replaced, and TLS not forced


def test_deleting_a_parameter_group_gives_one_problem() -> None:
    result = blocked(change("aws_db_parameter_group", ["delete"]))
    assert len(result) == 1


def test_creating_resources_is_not_a_deletion() -> None:
    assert blocked(change("aws_cloudwatch_metric_alarm", ["create"])) == []


def test_opening_ssh_to_the_world_is_blocked() -> None:
    rule = {"cidr_ipv4": "0.0.0.0/0", "from_port": 22, "to_port": 22}
    assert blocked(change("aws_vpc_security_group_ingress_rule", ["create"], rule))


def test_opening_web_ports_to_the_world_is_allowed() -> None:
    for port in (80, 443):
        rule = {"cidr_ipv4": "0.0.0.0/0", "from_port": port, "to_port": port}
        assert blocked(change("aws_vpc_security_group_ingress_rule", ["create"], rule)) == []


def test_all_traffic_rule_has_no_ports_and_is_blocked() -> None:
    rule = {"cidr_ipv6": "::/0", "from_port": None, "to_port": None, "ip_protocol": "-1"}
    assert blocked(change("aws_vpc_security_group_ingress_rule", ["create"], rule))


def test_private_source_on_any_port_is_fine() -> None:
    rule = {"cidr_ipv4": "10.0.0.0/16", "from_port": 5432, "to_port": 5432}
    assert blocked(change("aws_vpc_security_group_ingress_rule", ["create"], rule)) == []


def test_inline_security_group_rule_open_to_the_world_is_blocked() -> None:
    sg = {"ingress": [{"cidr_blocks": ["0.0.0.0/0"], "from_port": 3389, "to_port": 3389}]}
    assert blocked(change("aws_security_group", ["update"], sg))


@pytest.mark.parametrize(
    "after",
    [{"publicly_accessible": True}, {"storage_encrypted": False}],
)
def test_database_exposure_is_blocked_everywhere(after: dict) -> None:
    assert blocked(change("aws_db_instance", ["update"], after), strict=True)
    assert blocked(change("aws_db_instance", ["update"], after), strict=False)


def test_production_database_protections_cannot_be_dropped() -> None:
    assert blocked(change("aws_db_instance", ["update"], {"deletion_protection": False}))
    assert blocked(change("aws_db_instance", ["update"], {"skip_final_snapshot": True}))
    # dev is allowed to be disposable
    assert (
        blocked(change("aws_db_instance", ["update"], {"deletion_protection": False}), strict=False)
        == []
    )


def test_admin_policies_are_blocked() -> None:
    attach = {"policy_arn": "arn:aws:iam::aws:policy/AdministratorAccess"}
    assert blocked(change("aws_iam_role_policy_attachment", ["create"], attach))
    star = {
        "policy": json.dumps({"Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]})
    }
    assert blocked(change("aws_iam_role_policy", ["update"], star))
    listed = {"policy": json.dumps({"Statement": {"Effect": "Allow", "Action": ["s3:Get*", "*"]}})}
    assert blocked(change("aws_iam_policy", ["create"], listed))


def test_narrow_policies_pass_and_deny_statements_are_ignored() -> None:
    narrow = {
        "policy": json.dumps({"Statement": [{"Effect": "Allow", "Action": ["logs:PutLogEvents"]}]})
    }
    deny = {
        "policy": json.dumps({"Statement": [{"Effect": "Deny", "Action": "*", "Resource": "*"}]})
    }
    assert blocked(change("aws_iam_role_policy", ["update"], narrow)) == []
    assert blocked(change("aws_iam_role_policy", ["update"], deny)) == []


def test_plain_http_listener_blocked_in_production_only() -> None:
    http = {"port": 80, "default_action": [{"type": "forward"}]}
    redirect = {"port": 80, "default_action": [{"type": "redirect"}]}
    assert blocked(change("aws_lb_listener", ["update"], http), strict=True)
    assert blocked(change("aws_lb_listener", ["update"], http), strict=False) == []
    assert blocked(change("aws_lb_listener", ["update"], redirect), strict=True) == []


def test_key_rotation_cannot_be_turned_off() -> None:
    assert blocked(change("aws_kms_key", ["update"], {"enable_key_rotation": False}))


def test_security_relevant_changes_are_highlighted_but_do_not_block() -> None:
    rule = {"cidr_ipv4": "10.0.0.0/16", "from_port": 8000, "to_port": 8000}
    _, attention, _ = guard.analyse(
        plan(
            change("aws_vpc_security_group_ingress_rule", ["create"], rule, name="a"),
            change("aws_cloudwatch_metric_alarm", ["create"], name="b"),
        ),
        strict=True,
    )
    assert attention == ["create: module.platform.aws_vpc_security_group_ingress_rule.a"]


def test_policy_unknown_until_apply_is_flagged_for_reading() -> None:
    _, attention, _ = guard.analyse(
        plan(change("aws_iam_role_policy", ["update"], {}, policy=True)), strict=True
    )
    assert "not known until apply" in attention[0]


def test_no_op_changes_are_ignored() -> None:
    assert guard.analyse(plan(change("aws_db_instance", ["no-op"])), True) == ([], [], {})


def test_exit_code_depends_on_strict(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "plan.json"
    file.write_text(json.dumps(plan(change("aws_db_instance", ["delete"], name="this"))))
    assert guard.main([str(file), "--strict"]) == 1
    assert "BLOCKED" in capsys.readouterr().out
    assert guard.main([str(file)]) == 0
    assert "WARNING" in capsys.readouterr().out
