"""Policy logic for vault data package deaccession requests.

This module checks requests to run the admin-vault-deaccession.sh script (via msiExecCmd).
That script changes the deaccession status of a vault data package as rodsadmin, so it
must only be used in the way that the vault deaccession module (api_vault_request_deaccession,
api_vault_cancel_deaccession, api_vault_approve_deaccession and vault_complete_deaccession
in vault_deaccession.py) uses it.

This module has no iRODS dependencies, so the logic can be unit tested. The caller
(py_acPreProcForExecCmd in policies.py) looks up the facts that need iRODS (whether the
actor is a data manager of the vault group or an admin, whether a transition is pending
and whether the transition is legal) and passes them in.
"""

from __future__ import annotations

__copyright__ = 'Copyright (c) 2026, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import base64
import binascii
import re
from dataclasses import dataclass
from typing import Optional

# Name of the msiExecCmd script that this policy applies to.
VAULT_DEACCESSION_SCRIPT = "admin-vault-deaccession.sh"

# Statuses that the vault deaccession module passes to the script. These values must
# match constants.vault_deaccession_state. They are duplicated here so that this module
# does not depend on iRODS. ACTIVE is empty, so a cancellation has no status argument.
STATUS_ACTIVE                = ""
STATUS_DEACCESSION_REQUESTED = "DEACCESSION_REQUESTED"
STATUS_DEACCESSION_APPROVED  = "DEACCESSION_APPROVED"
STATUS_DEACCESSION_COMPLETE  = "DEACCESSION_COMPLETE"
ALLOWED_STATUSES = frozenset({STATUS_ACTIVE,
                              STATUS_DEACCESSION_REQUESTED,
                              STATUS_DEACCESSION_APPROVED,
                              STATUS_DEACCESSION_COMPLETE})

# Characters that the msiExecCmd argument parser treats specially (quotes and
# backslashes), plus whitespace and control characters. Allowing them would let one
# argument string be split differently than this policy assumes. Quotes could also
# break out of the string literals that the script passes to irule.
_UNSAFE_CHARS = re.compile(r"""['"\\\s\x00-\x1f\x7f]""")

# Control characters are not allowed in the decoded collection path.
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

_USER_PATTERN = re.compile(r"^([^#/]+)#([^#/]+)$")

# Same check as is_b64_token in admin-vault-deaccession.sh (length is checked separately).
_B64_PATTERN = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")

# Top-level collection of a vault data package, e.g. /tempZone/home/vault-foo/bar[1700000000]
# (see pathutil.is_archived_datapackage_path).
_DATAPACKAGE_PATTERN = re.compile(r"^/([^/]+)/home/(vault-[^/]+)/([^/]+\[[0-9]+\])$")


@dataclass(frozen=True)
class VaultDeaccessionRequest:
    """Parsed arguments of a vault deaccession request."""

    zone:        str  # Zone of the data package
    vault_group: str  # Vault group of the data package (vault-*)
    coll:        str  # Decoded path of the data package collection
    status:      str  # One of ALLOWED_STATUSES


def parse_vault_deaccession_args(args: str, actor: str) -> VaultDeaccessionRequest:
    """Parse and validate the msiExecCmd argument string of the vault deaccession script.

    The expected format is "<actor> <base64-encoded collection> <status>", as
    constructed by iiAdminVaultDeaccession in iiVault.r. The status is empty for a
    cancellation (ACTIVE).

    :param args:  Argument string, as passed to msiExecCmd
    :param actor: The user running msiExecCmd (user#zone)

    :raises ValueError: If the arguments are invalid. The message gives the reason.

    :returns: The parsed request
    """
    tokens = args.split(" ")
    if len(tokens) not in (2, 3) or "" in tokens[:2]:
        raise ValueError("Expected 2 or 3 arguments separated by single spaces")

    if any(_UNSAFE_CHARS.search(token) for token in tokens):
        raise ValueError("Arguments contain quotes, backslashes, whitespace or control characters")

    actor_arg, coll_b64 = tokens[:2]
    status = tokens[2] if len(tokens) == 3 else STATUS_ACTIVE

    if actor_arg != actor:
        raise ValueError("Actor not given as first argument")

    actor_match = _USER_PATTERN.match(actor)
    if actor_match is None:
        raise ValueError("Invalid actor")

    if status not in ALLOWED_STATUSES:
        raise ValueError(f"Status <{status}> is not used by the vault deaccession module")

    if _B64_PATTERN.match(coll_b64) is None or len(coll_b64) % 4 != 0:
        raise ValueError("Collection is not base64-encoded")

    try:
        coll = base64.b64decode(coll_b64, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        raise ValueError("Collection is not base64-encoded UTF-8")

    if _CONTROL_CHARS.search(coll):
        raise ValueError("Collection contains control characters")

    coll_match = _DATAPACKAGE_PATTERN.match(coll)
    if coll_match is None:
        raise ValueError("Collection is not a vault data package")
    zone, vault_group, _ = coll_match.groups()

    # Data packages can only be deaccessioned within the zone of the actor.
    if zone != actor_match.group(2):
        raise ValueError("Zone of collection and actor must be the same")

    return VaultDeaccessionRequest(zone=zone,
                                   vault_group=vault_group,
                                   coll=coll,
                                   status=status)


def vault_deaccession_denial_reason(request: VaultDeaccessionRequest,
                                    actor_is_datamanager: bool,
                                    actor_is_admin: bool,
                                    transition_pending: bool,
                                    transition_legal: bool) -> Optional[str]:
    """Decide whether a vault deaccession request is allowed.

    This matches the checks in request_deaccession_status_transition in vault_deaccession.py.

    :param request:              Parsed request (see parse_vault_deaccession_args)
    :param actor_is_datamanager: Whether the actor is a data manager of the category of the vault group
    :param actor_is_admin:       Whether the actor is an admin (see admin.is_admin)
    :param transition_pending:   Whether a vault status transition is pending (see vault_deaccession.is_transition_pending)
    :param transition_legal:     Whether the transition is legal
                                 (see policies_deaccession_status.can_transition_deaccession_status)

    :returns: None if the request is allowed, otherwise the reason for denying it
    """
    if request.status == STATUS_DEACCESSION_REQUESTED:
        if not actor_is_datamanager:
            return "Only a data manager of the vault group may request deaccession"
    elif request.status == STATUS_DEACCESSION_APPROVED:
        if not actor_is_admin:
            return "Only an admin may approve deaccession"
    elif request.status == STATUS_DEACCESSION_COMPLETE:
        if not actor_is_admin:
            return "Only an admin may complete deaccession"
    elif request.status == STATUS_ACTIVE:
        if not actor_is_datamanager and not actor_is_admin:
            return "Only a data manager of the vault group or an admin may cancel deaccession"
    else:
        return f"Status <{request.status}> is not used by the vault deaccession module"

    if transition_pending:
        return "A vault status transition is pending"

    if not transition_legal:
        return "Illegal status transition"

    return None
