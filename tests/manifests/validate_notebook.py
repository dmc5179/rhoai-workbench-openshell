#!/usr/bin/env python3
"""Validate one rendered Notebook against the captured v1 CRD schema."""

import json
import sys

import jsonschema

if len(sys.argv) != 3:
    raise SystemExit("usage: validate_notebook.py NOTEBOOK_JSON SCHEMA_JSON")

with open(sys.argv[1], encoding="utf-8") as notebook_file:
    notebook = json.load(notebook_file)
with open(sys.argv[2], encoding="utf-8") as schema_file:
    schema = json.load(schema_file)

jsonschema.Draft7Validator.check_schema(schema)
jsonschema.validate(instance=notebook, schema=schema)
