import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

CONTRACTS = Path(__file__).resolve().parents[3] / "packages" / "contracts"
SCHEMA_DIR = CONTRACTS / "schemas" / "v1"
FIXTURE_DIR = CONTRACTS / "fixtures" / "v1"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


SCHEMAS = {p.name.removesuffix(".schema.json"): _load(p) for p in sorted(SCHEMA_DIR.glob("*.schema.json"))}
REGISTRY = Registry().with_resources(
    (s["$id"], Resource.from_contents(s, default_specification=DRAFT202012)) for s in SCHEMAS.values()
)
INDEX = _load(FIXTURE_DIR / "index.json")["fixtures"]


def test_expected_schemas_present():
    assert set(SCHEMAS) == {
        "connection-state", "source-metadata", "service-error", "account-scope",
        "preview", "approved-evidence", "job-status", "worker-output",
    }


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_schema_is_valid(name):
    schema = SCHEMAS[name]
    Draft202012Validator.check_schema(schema)
    assert schema["$id"]
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_every_fixture_file_is_indexed():
    listed = {e["file"] for e in INDEX}
    on_disk = {f"{k}/{p.name}" for k in ("valid", "invalid") for p in (FIXTURE_DIR / k).glob("*.json")}
    assert listed == on_disk


@pytest.mark.parametrize("entry", INDEX, ids=[e["file"] for e in INDEX])
def test_fixture(entry):
    validator = Draft202012Validator(
        SCHEMAS[entry["schema"]], registry=REGISTRY, format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    errors = list(validator.iter_errors(_load(FIXTURE_DIR / entry["file"])))
    if entry["expected"] == "valid":
        assert not errors, [e.message for e in errors]
    else:
        assert errors


def test_job_states_covered():
    states = {_load(FIXTURE_DIR / e["file"])["state"] for e in INDEX if e["schema"] == "job-status" and e["expected"] == "valid"}
    assert states == {"queued", "running", "completed", "failed", "canceled"}


def test_formats_enforced_like_ajv():
    """Python must reject bad date-time and uri values, matching ajv-formats on the TS side."""
    good = _load(FIXTURE_DIR / "valid" / "source-metadata-basic.json")
    status = _load(FIXTURE_DIR / "valid" / "job-status-queued.json")
    checker = Draft202012Validator.FORMAT_CHECKER
    assert list(Draft202012Validator(SCHEMAS["source-metadata"], format_checker=checker).iter_errors({**good, "source_link": "not a uri"}))
    assert list(Draft202012Validator(SCHEMAS["job-status"], registry=REGISTRY, format_checker=checker).iter_errors({**status, "updated_at": "yesterday"}))
