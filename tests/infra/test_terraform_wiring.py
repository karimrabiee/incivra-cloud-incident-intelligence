"""Static checks of the Terraform code that need no Terraform binary and no AWS access.

They catch the mistakes that otherwise surface only at `terraform validate`: a module call that
passes an input the module does not declare, a required input that nobody passes, a reference to
an output that does not exist, a variable that is used but never declared. They do not replace
`terraform validate` (CI runs that too); they make the feedback instant and local.
"""

from __future__ import annotations

import re
from pathlib import Path

import hcl2
import pytest

INFRA = Path(__file__).resolve().parents[2] / "infra"
ROOTS = [INFRA / "bootstrap", INFRA / "environments" / "dev", INFRA / "environments" / "prod"]


def _unquote(value: object) -> object:
    """python-hcl2 keeps the quotes of block labels and adds bookkeeping keys; drop both."""
    if isinstance(value, dict):
        return {str(k).strip('"'): _unquote(v) for k, v in value.items() if k != "__is_block__"}
    if isinstance(value, list):
        return [_unquote(v) for v in value]
    return value


def _parse(directory: Path) -> dict[str, list]:
    """Merge every .tf file of one directory into {block type: [blocks]}."""
    merged: dict[str, list] = {}
    for path in sorted(directory.glob("*.tf")):
        with path.open() as handle:
            for key, blocks in _unquote(hcl2.load(handle)).items():
                merged.setdefault(key, []).extend(blocks)
    return merged


def _names(blocks: list) -> set[str]:
    return {name for block in blocks for name in block}


def _variables(directory: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for block in _parse(directory).get("variable", []):
        out.update(block)
    return out


def _clean(value: object) -> str:
    return str(value).strip('"')


def _module_calls(directory: Path) -> list[tuple[str, dict]]:
    return [
        (name, body)
        for block in _parse(directory).get("module", [])
        for name, body in block.items()
    ]


ALL_DIRS = sorted({p.parent for p in INFRA.rglob("*.tf")})
META_ARGS = {"source", "count", "for_each", "depends_on", "providers", "version"}


@pytest.mark.parametrize("directory", ALL_DIRS, ids=lambda d: str(d.relative_to(INFRA)))
def test_every_directory_parses(directory: Path) -> None:
    assert _parse(directory)


@pytest.mark.parametrize("directory", ALL_DIRS, ids=lambda d: str(d.relative_to(INFRA)))
def test_module_calls_match_the_module_interface(directory: Path) -> None:
    for name, body in _module_calls(directory):
        target = (directory / _clean(body["source"])).resolve()
        declared = _variables(target)
        passed = set(body) - META_ARGS
        unknown = passed - set(declared)
        assert not unknown, f"{directory.name}: module.{name} passes undeclared inputs {unknown}"
        required = {v for v, spec in declared.items() if "default" not in spec}
        missing = required - passed
        assert not missing, f"{directory.name}: module.{name} does not pass required {missing}"


@pytest.mark.parametrize("directory", ALL_DIRS, ids=lambda d: str(d.relative_to(INFRA)))
def test_references_resolve(directory: Path) -> None:
    text = "\n".join(p.read_text() for p in sorted(directory.glob("*.tf")))
    text = re.sub(r"#.*", "", text)  # comments
    declared = set(_variables(directory))
    used_vars = set(re.findall(r"\bvar\.([a-z_0-9]+)", text))
    assert used_vars <= declared, f"{directory.name}: undeclared variables {used_vars - declared}"
    unused = declared - used_vars
    assert not unused, f"{directory.name}: declared but never used: {sorted(unused)}"

    modules = dict(_module_calls(directory))
    for mod, output in re.findall(r"\bmodule\.([a-z_0-9]+)\.([a-z_0-9]+)", text):
        if mod not in modules:
            continue  # nested address such as module.platform.module.registry (a -target in docs)
        target = (directory / _clean(modules[mod]["source"])).resolve()
        outputs = _names(_parse(target).get("output", []))
        assert output in outputs, f"{directory.name}: module.{mod}.{output} does not exist"


@pytest.mark.parametrize("directory", ALL_DIRS, ids=lambda d: str(d.relative_to(INFRA)))
def test_local_references_resolve(directory: Path) -> None:
    parsed = _parse(directory)
    text = re.sub(r"#.*", "", "\n".join(p.read_text() for p in sorted(directory.glob("*.tf"))))
    locals_defined = {k for block in parsed.get("locals", []) for k in block}
    used = set(re.findall(r"\blocal\.([a-z_0-9]+)", text))
    assert used <= locals_defined, f"{directory.name}: undefined locals {used - locals_defined}"
    resources = {
        (rtype, rname)
        for block in parsed.get("resource", [])
        for rtype, named in block.items()
        for rname in named
    }
    for rtype, rname in re.findall(r"\b(aws_[a-z0-9_]+|terraform_data)\.([a-z_0-9]+)\b", text):
        # "aws_x.name" also matches provider-docs words; only check names that look like ours.
        data = {
            (t, n) for block in parsed.get("data", []) for t, named in block.items() for n in named
        }
        if (
            (rtype, rname) not in resources
            and (rtype, rname) not in data
            and rtype in {t for t, _ in resources}
        ):
            pytest.fail(f"{directory.name}: {rtype}.{rname} is referenced but not defined")


def test_no_secret_value_is_generated_into_state() -> None:
    """Passwords come from ephemeral resources through write-only arguments. A random_password
    resource would keep its value in the state file."""
    for path in INFRA.rglob("*.tf"):
        code = re.sub(r"#.*", "", path.read_text())
        assert not re.search(r'resource\s+"random_password"', code), path
        assert not re.search(r"\bsecret_string\s*=", code), f"{path}: use secret_string_wo"


def test_every_root_module_requires_a_terraform_that_has_write_only_arguments() -> None:
    for root in ROOTS:
        text = (root / "versions.tf").read_text()
        assert 'required_version = ">= 1.11.0"' in text, root


def test_the_image_tag_is_validated_before_it_reaches_aws() -> None:
    text = (INFRA / "modules" / "platform" / "variables.tf").read_text()
    assert "a-zA-Z0-9" in text.replace("A-Za-z0-9", "a-zA-Z0-9") and "latest" in text
