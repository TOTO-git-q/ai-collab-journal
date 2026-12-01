#!/usr/bin/env python3
"""Strict closed-schema verifier for AI Collab Journal public_submission.v2 JSON."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

MAX_BYTES = 32_768
SUBMISSION_FILENAME_RE = re.compile(r"^[a-f0-9]{8,16}\.json$")

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA_PATH = REPO_ROOT / "schema" / "public_submission.v2.schema.json"


class ValidationError(Exception):
    """Raised when a public submission fails structural or consistency checks."""


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValidationError(f"Duplicate JSON key detected: {key!r}")
        obj[key] = value
    return obj


def _reject_non_finite_constant(const_str: str) -> Any:
    raise ValidationError(f"Non-finite JSON constant rejected: {const_str!r}")


def strict_loads_bytes(raw_bytes: bytes) -> Any:
    """Parse raw UTF-8 JSON rejecting BOM/size violations, duplicate keys, and NaN/Infinity."""
    if len(raw_bytes) > MAX_BYTES:
        raise ValidationError(f"Submission size {len(raw_bytes)} bytes exceeds {MAX_BYTES} byte limit")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError(f"Invalid UTF-8 encoding: {exc}") from exc
    if text.startswith("\ufeff"):
        raise ValidationError("UTF-8 BOM is not allowed in public submission JSON")
    try:
        return json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite_constant,
        )
    except ValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid JSON syntax: {exc}") from exc


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _validate_against_subschema(val: Any, schema: dict[str, Any], path: str = "$") -> None:
    if "const" in schema and val != schema["const"]:
        raise ValidationError(f"{path}: expected constant {schema['const']!r}, got {val!r}")

    if "type" in schema:
        allowed_types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        matched = any(
            (t == "null" and val is None)
            or (t == "boolean" and isinstance(val, bool))
            or (t == "integer" and _is_int(val))
            or (t == "number" and _is_num(val))
            or (t == "string" and isinstance(val, str))
            or (t == "array" and isinstance(val, list))
            or (t == "object" and isinstance(val, dict))
            for t in allowed_types
        )
        if not matched:
            raise ValidationError(f"{path}: value type does not match {allowed_types}")

    if val is None:
        return

    if "enum" in schema and val not in schema["enum"]:
        raise ValidationError(f"{path}: value {val!r} not in allowed enum")

    if isinstance(val, str) and "pattern" in schema:
        if not re.fullmatch(schema["pattern"], val):
            raise ValidationError(f"{path}: string {val!r} fails pattern {schema['pattern']!r}")

    if _is_num(val):
        fval = float(val)
        if "minimum" in schema and fval < schema["minimum"]:
            raise ValidationError(f"{path}: {val} < minimum {schema['minimum']}")
        if "maximum" in schema and fval > schema["maximum"]:
            raise ValidationError(f"{path}: {val} > maximum {schema['maximum']}")

    if isinstance(val, list):
        if "minItems" in schema and len(val) < schema["minItems"]:
            raise ValidationError(f"{path}: array length {len(val)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(val) > schema["maxItems"]:
            raise ValidationError(f"{path}: array length {len(val)} > maxItems {schema['maxItems']}")
        if schema.get("uniqueItems") and len(set(val)) != len(val):
            raise ValidationError(f"{path}: array items must be unique")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(val):
                _validate_against_subschema(item, item_schema, f"{path}[{idx}]")

    if isinstance(val, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in val:
                raise ValidationError(f"{path}: missing required key {req!r}")
        if schema.get("additionalProperties") is False:
            extra = set(val.keys()) - set(props.keys())
            if extra:
                raise ValidationError(f"{path}: unexpected additional keys {sorted(extra)}")
        for k, v in val.items():
            if k in props:
                _validate_against_subschema(v, props[k], f"{path}.{k}")


def _check_semantic_consistency(doc: dict[str, Any]) -> None:
    tb_sum = sum(float(v) for v in doc["time_bands_pct"].values())
    if not (99.0 <= tb_sum <= 101.0):
        raise ValidationError(f"$.time_bands_pct: sum {tb_sum:.2f} outside [99.0, 101.0]")

    im_vals = list(doc["intent_mix_pct"].values())
    all_null = all(v is None for v in im_vals)
    all_num = all(v is not None for v in im_vals)
    if not (all_null or all_num):
        raise ValidationError("$.intent_mix_pct: cannot mix null and numeric values")
    if all_num:
        im_sum = sum(float(v) for v in im_vals)
        if not (99.0 <= im_sum <= 101.0):
            raise ValidationError(f"$.intent_mix_pct: sum {im_sum:.2f} outside [99.0, 101.0]")

    wb = doc["wait_buckets_pct"]
    if wb is not None:
        wb_sum = sum(float(v) for v in wb.values())
        if not (99.0 <= wb_sum <= 101.0):
            raise ValidationError(f"$.wait_buckets_pct: sum {wb_sum:.2f} outside [99.0, 101.0]")

    if doc["token_tier"] == "unavailable" and doc["subagent_share_pct"] is not None:
        raise ValidationError("$.subagent_share_pct must be null when token_tier is 'unavailable'")


def validate_submission_bytes(
    raw_bytes: bytes,
    *,
    filename: str | None = None,
    check_filename: bool = False,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
) -> dict[str, Any]:
    """Validate raw submission JSON bytes against closed v2 schema, duplicate keys, and sums."""
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    doc = strict_loads_bytes(raw_bytes)
    _validate_against_subschema(doc, schema)
    assert isinstance(doc, dict)
    _check_semantic_consistency(doc)

    if check_filename:
        if not filename or not SUBMISSION_FILENAME_RE.fullmatch(filename):
            raise ValidationError(f"Filename {filename!r} must match ^[a-f0-9]{{8,16}}\\.json$")
        stem = filename[:-5]
        if doc["submission_id"] != stem:
            raise ValidationError(
                f"Filename stem {stem!r} does not match submission_id {doc['submission_id']!r}"
            )

    return doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify AI Collab Journal public_submission.v2 JSON.")
    parser.add_argument("files", nargs="+", help="Path(s) to submission JSON file(s)")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH, help="Path to JSON schema")
    parser.add_argument("--check-filename", action="store_true", help="Require <submission_id>.json naming")
    args = parser.parse_args(argv)

    failed = 0
    for fstr in args.files:
        p = Path(fstr)
        try:
            if not p.is_file():
                raise ValidationError(f"{fstr}: must be a regular file")
            raw = p.read_bytes()
            validate_submission_bytes(
                raw,
                filename=p.name,
                check_filename=args.check_filename,
                schema_path=args.schema,
            )
            print(f"PASS: {p} ({len(raw)} bytes)")
        except ValidationError as exc:
            print(f"FAIL: {p}: {exc}", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
