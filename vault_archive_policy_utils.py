"""Policy logic for vault data package archiving requests.

This module checks requests to run the admin-vault-archive.sh script (via msiExecCmd).
That script schedules archiving or unarchiving (extraction) of a vault data package
as rodsadmin, so it must only be used in the way that the vault archive module
(api_vault_archive and api_vault_extract in vault_archive.py) uses it.

This module has no iRODS dependencies, so the logic can be unit tested. The caller
(py_acPreProcForExecCmd in policies.py) looks up the facts that need iRODS (whether the
actor is a data manager of the vault group, the archival status of the data package
and whether it is archivable) and passes them in.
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
VAULT_ARCHIVE_SCRIPT = "admin-vault-archive.sh"

# Actions that the vault archive module passes to the script. These values must
# match constants.vault_archive_state.ARCHIVE and EXTRACT. They are duplicated here
# so that this module does not depend on iRODS.
ACTION_ARCHIVE = "archive"
ACTION_EXTRACT = "extract"
ALLOWED_ACTIONS = frozenset({ACTION_ARCHIVE, ACTION_EXTRACT})

# Archival status of a data package that has been archived (must match
# constants.vault_archive_state.ARCHIVED).
STATUS_ARCHIVED = "archived"

# Characters that the msiExecCmd argument parser treats specially (quotes and
# backslashes), plus whitespace and control characters. Allowing them would let one
# argument string be split differently than this policy assumes. Quotes could also
# break out of the string literals that the script passes to irule.
_UNSAFE_CHARS = re.compile(r"""['"\\\s\x00-\x1f\x7f]""")

# Control characters are not allowed in the decoded collection path.
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

_USER_PATTERN = re.compile(r"^([^#/]+)#([^#/]+)$")

# Same check as is_b64_token in admin-vault-archive.sh (length is checked separately).
_B64_PATTERN = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")

# Top-level collection of a vault data package, e.g. /tempZone/home/vault-foo/bar[1700000000]
# (see pathutil.is_archived_datapackage_path).
_DATAPACKAGE_PATTERN = re.compile(r"^/([^/]+)/home/(vault-[^/]+)/([^/]+\[[0-9]+\])$")


@dataclass(frozen=True)
class VaultArchiveRequest:
    """Parsed arguments of a vault archive request."""

    zone:        str  # Zone of the data package
    vault_group: str  # Vault group of the data package (vault-*)
    coll:        str  # Decoded path of the data package collection
    action:      str  # One of ALLOWED_ACTIONS


def parse_vault_archive_args(args: str, actor: str) -> VaultArchiveRequest:
    """Parse and validate the msiExecCmd argument string of the vault archive script.

    The expected format is "<actor> <base64-encoded collection> <action>", as
    constructed by iiAdminVaultArchive in iiVault.r.

    :param args:  Argument string, as passed to msiExecCmd
    :param actor: The user running msiExecCmd (user#zone)

    :raises ValueError: If the arguments are invalid. The message gives the reason.

    :returns: The parsed request
    """
    tokens = args.split(" ")
    if len(tokens) != 3 or "" in tokens:
        raise ValueError("Expected exactly 3 arguments separated by single spaces")

    if any(_UNSAFE_CHARS.search(token) for token in tokens):
        raise ValueError("Arguments contain quotes, backslashes, whitespace or control characters")

    actor_arg, coll_b64, action = tokens

    if actor_arg != actor:
        raise ValueError("Actor not given as first argument")

    actor_match = _USER_PATTERN.match(actor)
    if actor_match is None:
        raise ValueError("Invalid actor")

    if action not in ALLOWED_ACTIONS:
        raise ValueError(f"Action <{action}> is not used by the vault archive module")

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

    # Data packages can only be archived within the zone of the actor.
    if zone != actor_match.group(2):
        raise ValueError("Zone of collection and actor must be the same")

    return VaultArchiveRequest(zone=zone,
                               vault_group=vault_group,
                               coll=coll,
                               action=action)


def vault_archive_denial_reason(request: VaultArchiveRequest,
                                actor_is_datamanager: bool,
                                archival_status: Optional[str],
                                archivable: bool) -> Optional[str]:
    """Decide whether a vault archive request is allowed.

    This matches the checks in api_vault_archive and api_vault_extract in vault_archive.py.

    :param request:              Parsed request (see parse_vault_archive_args)
    :param actor_is_datamanager: Whether the actor is a data manager of the category of the vault group
    :param archival_status:      Current archival status of the data package, or None if it has none
    :param archivable:           Whether the data package is archivable (see vault_archive.vault_archivable)

    :returns: None if the request is allowed, otherwise the reason for denying it
    """
    if not actor_is_datamanager:
        return "Only a data manager of the vault group may archive or unarchive data packages"

    # api_vault_archive
    if request.action == ACTION_ARCHIVE:
        if archival_status:
            return f"Data package already has archival status <{archival_status}>"
        if not archivable:
            return "Data package is not archivable"
        return None

    # api_vault_extract
    if request.action == ACTION_EXTRACT:
        if archival_status != STATUS_ARCHIVED:
            return "Only archived data packages can be unarchived"
        return None

    return f"Action <{request.action}> is not used by the vault archive module"
