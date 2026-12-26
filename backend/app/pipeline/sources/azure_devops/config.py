"""Azure DevOps Server source config: JSON Schema + typed config
(spec §7; ADR-0035, ADR-0037).

The config never holds a secret: `auth` names the environment variables
that do. The filter (`area_paths`, `wiql_where`) lives here, not in the
Instance, so it can change over an Instance's history.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from jsonschema import Draft202012Validator, ValidationError
from jsonschema.exceptions import best_match

from app.pipeline.value_names import FLAG_NAMES
from app.pipeline.sources.azure_devops.paths import CodeRoot, CodeRoots

DEFAULT_DIFF_GLOBS = ("*.diff", "*.patch")
DEFAULT_MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024

# Candidate field reference names per logical field, first present wins.
# Covers the Agile, Scrum and CMMI process templates; a config overrides
# any entry with its own list.
DEFAULT_FIELDS: dict[str, tuple[str, ...]] = {
    "description": ("System.Description", "Microsoft.VSTS.TCM.ReproSteps"),
    "acceptance_criteria": ("Microsoft.VSTS.Common.AcceptanceCriteria",),
    "estimate": (
        "Microsoft.VSTS.Scheduling.OriginalEstimate",
        "Microsoft.VSTS.Scheduling.Effort",
        "Microsoft.VSTS.Scheduling.StoryPoints",
        "Microsoft.VSTS.Scheduling.Size",
    ),
}

_ENV_NAME_PATTERN = "^[A-Za-z_][A-Za-z0-9_]*$"

# What the form and the API say when a username, password or token is typed
# where a variable name belongs (#144). It never repeats the typed value,
# which may be a real secret. `x-pattern-message` is a display annotation the
# Rules form reads for a failed `pattern` (frontend `form-schema.ts`).
_ENV_NAME_MESSAGE = (
    "Enter the name of an environment variable (letters, digits and _), such as ADO_USERNAME, "
    "not the username, password or token itself. Put the value in the backend's environment (.env)."
)


def _env_name(title: str, description: str) -> dict[str, Any]:
    return {
        "title": title,
        "description": description,
        "type": "string",
        "pattern": _ENV_NAME_PATTERN,
        "x-pattern-message": _ENV_NAME_MESSAGE,
    }


_FIELD_HELP = {
    "description": "The work item fields read as its description.",
    "acceptance_criteria": "The work item fields read as its acceptance criteria.",
    "estimate": "The work item fields read as its estimate.",
}

AZURE_DEVOPS_CONFIG_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Azure DevOps Server source config",
    "type": "object",
    "required": ["name", "requirement_id", "code_roots"],
    "additionalProperties": False,
    # The Rules page's wording and order (#155).
    "x-order": [
        "name",
        "area_paths",
        "requirement_id.pattern",
        "code_roots",
        "auth",
        "requirement_id.format",
        "requirement_id.flags",
        "wiql_where",
        "diff_globs",
        "diff_code_root",
        "max_attachment_bytes",
        "verify_tls",
        "ca_bundle",
        "fields",
    ],
    "x-summary": [
        "These rules are called {name}.",
        "Knotlore will read work items from {area_paths}.",
        "It will find requirement IDs that look like {requirement_id.pattern}, and write them as {requirement_id.format}.",
        "It will link changesets to code under {code_roots}.",
        "It will sign in using {auth}.",
    ],
    "properties": {
        "name": {
            "title": "Config name",
            "description": "What this set of rules is called in Knotlore.",
            "type": "string",
            "minLength": 1,
            "x-essential": True,
            "x-question": "What should this config be called?",
            "x-example": "Billing project rules",
        },
        "area_paths": {
            "title": "Which areas to read",
            "description": "Only work items under these area paths are read.",
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "x-essential": True,
            "x-question": "Which parts of the project should Knotlore read?",
            "x-example": "Sample\\Billing",
            "x-default-text": "the whole project",
        },
        "wiql_where": {
            "title": "Extra filter (WIQL)",
            "description": "A condition added to the work item query, in Azure DevOps query language.",
            "type": "string",
            "minLength": 1,
            "x-essential": False,
            "x-example": "[System.State] <> 'Removed'",
            "x-default-text": "None",
        },
        "auth": {
            "title": "Sign-in",
            "description": (
                "The names of the server settings that hold your credentials. "
                "The values go in the backend's .env, never here."
            ),
            "x-essential": True,
            "x-question": "How should Knotlore sign in?",
            "x-example": "ADO_USERNAME and ADO_PASSWORD",
            "x-kind": "sign-in",
            "x-default-text": "nothing, so only recorded sample data can be read",
            "oneOf": [
                {
                    "title": "Access token",
                    "type": "object",
                    "required": ["pat_env"],
                    "additionalProperties": False,
                    "properties": {
                        "pat_env": _env_name(
                            "Token environment variable",
                            "Name of the environment variable that holds the personal access token "
                            "(e.g. ADO_PAT). Put the token itself in the backend's .env, not here.",
                        )
                    },
                },
                {
                    "title": "Username and password",
                    "type": "object",
                    "required": ["username_env", "password_env"],
                    "additionalProperties": False,
                    "properties": {
                        "username_env": _env_name(
                            "Username environment variable",
                            "Name of the environment variable that holds the username (e.g. ADO_USERNAME). "
                            "Put the username itself in the backend's .env, not here. "
                            "For NTLM, write it as DOMAIN\\user or user@domain.",
                        ),
                        "password_env": _env_name(
                            "Password environment variable",
                            "Name of the environment variable that holds the password (e.g. ADO_PASSWORD). "
                            "Put the password itself in the backend's .env, not here.",
                        ),
                        "scheme": {
                            "title": "Sign-in method",
                            "description": "How the server checks a username and password.",
                            "enum": ["ntlm", "basic"],
                            "x-value-text": {"ntlm": "Windows sign-in (NTLM)", "basic": "Basic sign-in"},
                            "default": "ntlm",
                        },
                    },
                },
            ],
        },
        "ca_bundle": {
            "title": "Your organisation's certificate",
            "description": "A certificate file, if the server uses one issued inside your organisation.",
            "type": "string",
            "minLength": 1,
            "x-essential": False,
            "x-example": "/etc/ssl/certs/company-ca.pem",
            "x-default-text": "Not needed",
        },
        "verify_tls": {
            "title": "Check the server's certificate",
            "description": "Turn off only for a test server. Every document then carries a warning.",
            "type": "boolean",
            "default": True,
            "x-essential": False,
            "x-default-text": "On",
        },
        "fields": {
            "title": "Custom field names",
            "description": "Only if your process template renames fields like Title or Description.",
            "type": "object",
            "additionalProperties": False,
            "x-essential": False,
            "x-example": "Custom.Description",
            "x-default-text": "Standard Agile, Scrum and CMMI names",
            "properties": {
                name: {
                    "title": name.replace("_", " ").capitalize(),
                    "description": _FIELD_HELP[name],
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "minItems": 1,
                }
                for name in DEFAULT_FIELDS
            },
        },
        "requirement_id": {
            "title": "Requirement IDs",
            "description": "How requirement IDs are found in work item text and changeset comments.",
            "type": "object",
            "required": ["pattern"],
            "additionalProperties": False,
            "x-group": True,
            "properties": {
                "pattern": {
                    "title": "How requirement IDs look",
                    "description": (
                        "Knotlore finds these IDs in work item titles and text, "
                        "and links the work item to that requirement."
                    ),
                    "type": "string",
                    "minLength": 1,
                    "x-kind": "pattern",
                    "x-essential": True,
                    "x-question": "How do requirement IDs look in your work items?",
                    "x-example": "BR01, BR-12, br 7",
                },
                "flags": {
                    "title": "Upper and lower case in IDs",
                    "description": "Ignoring case matches br01 as well as BR01.",
                    "type": "string",
                    "x-suggestions": list(FLAG_NAMES),
                    "x-value-text": FLAG_NAMES,
                    "x-essential": False,
                    "x-default-text": "Case matters",
                },
                "format": {
                    "title": "How IDs are written in the graph",
                    "description": "Turns every match into one spelling, so br 1 and BR-01 become one requirement.",
                    "type": "string",
                    "x-essential": False,
                    "x-example": "BR{:02d} writes 1 as BR01",
                    "x-default-text": "found",
                },
            },
        },
        "code_roots": {
            "title": "Your code folders",
            "description": "TFVC paths that hold your code, so changesets link to the files they changed.",
            "type": "array",
            "minItems": 1,
            "x-essential": True,
            "x-question": "Where does your code live in TFVC?",
            "x-example": "$/Sample/Main/",
            "x-line": "{name}: {prefixes}",
            "x-default-text": "no code folders yet",
            "items": {
                "type": "object",
                "required": ["name", "prefixes"],
                "additionalProperties": False,
                "properties": {
                    "name": {
                        "title": "Short name",
                        "description": "What this code folder is called in the graph.",
                        "type": "string",
                        "minLength": 1,
                    },
                    "prefixes": {
                        "title": "TFVC folders",
                        "description": "Every server path that holds this code, such as $/Sample/Main/.",
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string", "minLength": 1},
                    },
                },
            },
        },
        "diff_code_root": {
            "title": "Code folder for attached diffs",
            "description": "Needed only when you have more than one code folder. Use its short name.",
            "type": "string",
            "minLength": 1,
            "x-essential": False,
            "x-example": "main",
            "x-default-text": "The first code folder",
        },
        "diff_globs": {
            "title": "Attachments that count as code changes",
            "description": "Attached files with these names are read as diffs and linked to the files they change.",
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "default": list(DEFAULT_DIFF_GLOBS),
            "x-essential": False,
            "x-example": "*.diff, *.patch",
            "x-default-text": "*.diff, *.patch",
        },
        "max_attachment_bytes": {
            "title": "Largest attachment to read (bytes)",
            "description": "Bigger attachments are skipped and reported.",
            "type": "integer",
            "minimum": 1,
            "default": DEFAULT_MAX_ATTACHMENT_BYTES,
            "x-essential": False,
            "x-example": "5242880 is 5 MB",
            "x-kind": "bytes",
            "x-default-text": "5 MB",
        },
    },
}


def _schema_error(raw: dict[str, Any]) -> ValidationError | None:
    """The most relevant schema violation, if any. A failed variable-name
    pattern gets its schema's own message, without the typed value."""
    error: ValidationError | None = best_match(
        Draft202012Validator(AZURE_DEVOPS_CONFIG_SCHEMA).iter_errors(raw)
    )
    if error is not None and error.validator == "pattern":
        schema = error.schema
        message = schema.get("x-pattern-message") if isinstance(schema, dict) else None
        if isinstance(message, str):
            error.message = message
    return error


def validate_azure_devops_config(raw: dict[str, Any]) -> None:
    error = _schema_error(raw)
    if error is not None:
        raise error
    roots = {r["name"] for r in raw["code_roots"]}
    diff_root = raw.get("diff_code_root")
    if diff_root is not None and diff_root not in roots:
        raise ValidationError(
            f"diff_code_root {diff_root!r} is not one of the code_roots {sorted(roots)}",
            path=["diff_code_root"],
        )
    re.compile(raw["requirement_id"]["pattern"])


@dataclass(frozen=True)
class PatAuth:
    pat_env: str


@dataclass(frozen=True)
class PasswordAuth:
    username_env: str
    password_env: str
    scheme: Literal["ntlm", "basic"] = "ntlm"


@dataclass(frozen=True)
class RequirementIdRule:
    pattern: str
    flags: str = ""
    format: str = "{}"


@dataclass(frozen=True)
class AzureDevOpsConfig:
    name: str
    requirement_id: RequirementIdRule
    code_roots: tuple[CodeRoot, ...]
    diff_code_root: str
    area_paths: tuple[str, ...] = ()
    wiql_where: str | None = None
    auth: PatAuth | PasswordAuth | None = None
    ca_bundle: str | None = None
    verify_tls: bool = True
    fields: dict[str, tuple[str, ...]] = field(default_factory=lambda: dict(DEFAULT_FIELDS))
    diff_globs: tuple[str, ...] = DEFAULT_DIFF_GLOBS
    max_attachment_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES

    def path_resolver(self) -> CodeRoots:
        return CodeRoots(list(self.code_roots), diff_code_root=self.diff_code_root)


def azure_devops_config_from_dict(raw: dict[str, Any]) -> AzureDevOpsConfig:
    validate_azure_devops_config(raw)
    auth_raw = raw.get("auth")
    auth: PatAuth | PasswordAuth | None
    if auth_raw is None:
        auth = None
    elif "pat_env" in auth_raw:
        auth = PatAuth(pat_env=auth_raw["pat_env"])
    else:
        auth = PasswordAuth(
            username_env=auth_raw["username_env"],
            password_env=auth_raw["password_env"],
            scheme=auth_raw.get("scheme", "ntlm"),
        )
    roots = tuple(CodeRoot(name=r["name"], prefixes=tuple(r["prefixes"])) for r in raw["code_roots"])
    fields = dict(DEFAULT_FIELDS)
    fields.update({k: tuple(v) for k, v in raw.get("fields", {}).items()})
    req = raw["requirement_id"]
    return AzureDevOpsConfig(
        name=raw["name"],
        requirement_id=RequirementIdRule(
            pattern=req["pattern"], flags=req.get("flags", ""), format=req.get("format", "{}")
        ),
        code_roots=roots,
        diff_code_root=raw.get("diff_code_root", roots[0].name),
        area_paths=tuple(raw.get("area_paths", ())),
        wiql_where=raw.get("wiql_where"),
        auth=auth,
        ca_bundle=raw.get("ca_bundle"),
        verify_tls=raw.get("verify_tls", True),
        fields=fields,
        diff_globs=tuple(raw.get("diff_globs", DEFAULT_DIFF_GLOBS)),
        max_attachment_bytes=raw.get("max_attachment_bytes", DEFAULT_MAX_ATTACHMENT_BYTES),
    )


def load_azure_devops_config(path: str) -> AzureDevOpsConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return azure_devops_config_from_dict(raw)


def credential_variables(raw: dict[str, Any]) -> list[tuple[str, str]]:
    """`(auth field, variable name)` for each environment variable a config
    names, in the order the form shows them. Reads only the names; a value
    that isn't a valid variable name is skipped, so nothing else in the
    server's environment can be looked up through a config."""
    auth = raw.get("auth")
    if not isinstance(auth, dict):
        return []
    fields = ("pat_env",) if "pat_env" in auth else ("username_env", "password_env")
    pattern = re.compile(_ENV_NAME_PATTERN)
    return [
        (field, auth[field])
        for field in fields
        if isinstance(auth.get(field), str) and pattern.fullmatch(auth[field])
    ]
