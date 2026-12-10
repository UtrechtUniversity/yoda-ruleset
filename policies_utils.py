"""iRODS policy utility functions"""

__copyright__ = 'Copyright (c) 2024-2026, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import ast
import posixpath
import re
from enum import Enum
from typing import List, NamedTuple, Optional, Set, Tuple

from config import Config, config
from util import constants, jsonutil, misc, pathutil, rule, user, yoda_names
from util.genquery_col_constants import *


def should_transition_submitted_to_accepted_immediately(folder_path: str, datamanagers: List[Tuple[str, str]]) -> bool:
    """Determines whether a folder that is submitted should be transitioned to
       an "accepted" status immediately, without an approval step.

       :param folder_path: path of folder to be submitted.
       :param datamanagers: list of datamanagers

       :returns: boolean value. True if folder should be transitioned
                 to accepted status immediately, otherwise false.
    """
    space = pathutil.info(folder_path).space
    if space is pathutil.Space.RESEARCH:
        # Data manager approval is not needed if the category has no data managers
        return len(datamanagers) == 0
    elif space is pathutil.Space.DEPOSIT:
        # No approval is needed for data packages in deposit space
        return True
    else:
        # Yoda does not support submitting data packages outside research and deposit space.
        # Do not accept.
        return False


def is_safe_genquery_inp(genquery_inp: object) -> bool:
    """Checks if a GenQuery input matches Yoda policies

       :param genquery_inp: GenQueryInp object containing query information

       :returns: boolean value. True if query may be executed; false if query
                 should be rejected for security or safety reasons.
    """
    return _is_safe_genquery_inp(genquery_inp.selectInp, genquery_inp.sqlCondInp.inx)


def _column_in_select_inp(selectInp: Set[int], columns: Set[int]) -> bool:
    selectedInpHash = ast.literal_eval(str(selectInp))
    selected_columns  = selectedInpHash.keys()
    for column in columns:
        if column in selected_columns:
            return True
    return False


def _column_in_cond_inp(sqlCondInp: Set[int], columns: Set[int]) -> bool:
    condition_columns = ast.literal_eval(str(sqlCondInp))
    for column in columns:
        if column in condition_columns:
            return True
    return False


def _is_safe_genquery_inp(selectInp: Set[int], sqlCondInp: Set[int]) -> bool:
    # Defines groups of GenQuery columns
    dataobject_columns = {COL_D_DATA_ID, COL_D_COLL_ID, COL_DATA_NAME, COL_DATA_REPL_NUM,
                          COL_DATA_VERSION, COL_DATA_TYPE_NAME, COL_DATA_SIZE,
                          COL_D_RESC_NAME, COL_D_DATA_PATH, COL_D_OWNER_NAME, COL_D_OWNER_ZONE,
                          COL_D_REPL_STATUS, COL_D_DATA_STATUS, COL_D_DATA_CHECKSUM,
                          COL_D_EXPIRY, COL_D_MAP_ID, COL_D_COMMENTS, COL_D_CREATE_TIME, COL_D_MODIFY_TIME,
                          COL_DATA_MODE, COL_D_RESC_HIER, COL_D_RESC_ID}
    collection_columns = {COL_COLL_ID, COL_COLL_NAME, COL_COLL_PARENT_NAME,
                          COL_COLL_OWNER_NAME, COL_COLL_OWNER_ZONE,
                          COL_COLL_MAP_ID, COL_COLL_INHERITANCE, COL_COLL_COMMENTS,
                          COL_COLL_CREATE_TIME, COL_COLL_MODIFY_TIME,
                          COL_COLL_TYPE, COL_COLL_INFO1, COL_COLL_INFO2}
    resource_columns   = {COL_R_RESC_ID, COL_R_RESC_NAME, COL_R_ZONE_NAME, COL_R_TYPE_NAME, COL_R_CLASS_NAME,
                          COL_R_LOC, COL_R_VAULT_PATH, COL_R_FREE_SPACE, COL_R_RESC_INFO, COL_R_RESC_COMMENT,
                          COL_R_CREATE_TIME, COL_R_MODIFY_TIME, COL_R_RESC_STATUS,
                          COL_R_FREE_SPACE_TIME, COL_R_RESC_CHILDREN, COL_R_RESC_CONTEXT, COL_R_RESC_PARENT,
                          COL_R_RESC_PARENT_CONTEXT}
    user_columns       = {COL_USER_ID, COL_USER_NAME, COL_USER_TYPE, COL_USER_ZONE,
                          COL_USER_INFO, COL_USER_COMMENT, COL_USER_CREATE_TIME, COL_USER_MODIFY_TIME,
                          COL_USER_GROUP_ID, COL_USER_GROUP_NAME}

    dataobject_avu_columns = {COL_META_DATA_ATTR_NAME, COL_META_DATA_ATTR_VALUE, COL_META_DATA_ATTR_UNITS}
    collection_avu_columns = {COL_META_COLL_ATTR_NAME, COL_META_COLL_ATTR_VALUE, COL_META_COLL_ATTR_UNITS}
    resource_avu_columns = {COL_META_RESC_ATTR_NAME, COL_META_RESC_ATTR_VALUE, COL_META_RESC_ATTR_UNITS}
    user_avu_columns = {COL_META_USER_ATTR_NAME, COL_META_USER_ATTR_VALUE, COL_META_USER_ATTR_UNITS}

    uses_dataobject_columns = (_column_in_select_inp(selectInp, dataobject_columns)
                               or _column_in_cond_inp(sqlCondInp, dataobject_columns))
    uses_collection_columns = (_column_in_select_inp(selectInp, collection_columns)
                               or _column_in_cond_inp(sqlCondInp, collection_columns))
    uses_resource_columns = (_column_in_select_inp(selectInp, resource_columns)
                             or _column_in_cond_inp(sqlCondInp, resource_columns))
    uses_user_columns = (_column_in_select_inp(selectInp, user_columns)
                         or _column_in_cond_inp(sqlCondInp, user_columns))

    uses_dataobject_avu_columns = (_column_in_select_inp(selectInp, dataobject_avu_columns)
                                   or _column_in_cond_inp(sqlCondInp, dataobject_avu_columns))
    uses_collection_avu_columns = (_column_in_select_inp(selectInp, collection_avu_columns)
                                   or _column_in_cond_inp(sqlCondInp, collection_avu_columns))
    uses_resource_avu_columns = (_column_in_select_inp(selectInp, resource_avu_columns)
                                 or _column_in_cond_inp(sqlCondInp, resource_avu_columns))
    uses_user_avu_columns = (_column_in_select_inp(selectInp, user_avu_columns)
                             or _column_in_cond_inp(sqlCondInp, user_avu_columns))

    if uses_dataobject_avu_columns and not (uses_collection_columns or uses_dataobject_columns):
        return False
    elif uses_collection_avu_columns and not uses_collection_columns:
        return False
    elif uses_resource_avu_columns and not (uses_resource_columns
                                            or uses_collection_columns
                                            or uses_dataobject_columns):
        return False
    elif uses_user_avu_columns and not uses_user_columns:
        return False
    else:
        return True


# Determine whether changes to data objects on a particular resource need
# to trigger policies (e.g. asynchronous replication) by default.
def should_resource_trigger_policies(config: Config, resource: str) -> bool:
    if resource in config.resource_primary:
        return True

    if resource in config.resource_vault:
        return True

    for pattern in config.resource_trigger_pol:
        if re.match(pattern, resource):
            return True

    return False


# Determine whether resource should be exempt from policies (currently only for asynchronous replication)
def should_resource_be_replication_exempt(config: Config, resource: str) -> bool:
    exempt_list = config.resource_repl_exempt
    if exempt_list:
        for pattern in exempt_list:
            if pattern in resource:
                return True

    return False


def format_client_description(option: str) -> str:
    """Format the client option string for logging.

    Only a limited set of characters is allowed; anything else is replaced by a
    placeholder to prevent log injection.

    :param option: Client option string as provided by the connecting client

    :returns: A client description, or 'client: <filtered>' for unexpected input
    """
    if re.match(r'^[A-Za-z0-9,\./ \-;]+$', option):
        # Some client names like GoCommands have trailing semicolons. Strip those.
        if option.endswith(';'):
            return 'client: ' + option[:-1]
        return 'client: ' + option
    else:
        return 'client: <filtered>'


def check_anonymous_access_allowed(ctx: rule.Context, address: str) -> bool:
    """Check if access to the anonymous account is allowed from a particular network
       address. Non-local access to the anonymous account should only be allowed from
       DavRODS servers, for security reasons.

    :param ctx:  Combined type of a callback and rei struct
    :param address: Network address to check

    :returns: True if access from this network address is allowed; otherwise False
    """
    permit_list = ["127.0.0.1"] + config.remote_anonymous_access
    return address in permit_list


def check_max_connections_exceeded(ctx: rule.Context) -> bool:
    """Check if user exceeds the maximum number of connections.

    :param ctx: Combined type of a callback and rei struct

    :returns: True if maximum number of connections is exceeded; otherwise False
              Also returns False if the maximum number of connections check has been
              disabled, or if the maximum number does not apply to the present user.
    """
    if not config.user_max_connections_enabled:
        return False
    elif user.name(ctx) in ['anonymous', 'rods']:
        return False
    else:
        return user.number_of_connections(ctx) > config.user_max_connections_number


def get_session_refusal_reason(ctx: rule.Context, session_map: dict) -> Optional[str]:
    """Check whether a session should be refused before the client authenticates.
       These checks apply regardless of which authentication API the client uses.

    :param ctx:         Combined type of a callback and rei struct
    :param session_map: Session variables map of the agent

    :returns: Reason for refusing the session, or None if the session is allowed
    """
    proxy_user = session_map['proxy_user']
    client_user = session_map['client_user']
    client_address = session_map['connection']['client_address']

    # Check the proxy user, since that is the user that authenticates. The authentication
    # PEPs verify that it matches the user in the authentication request. The client user
    # is not checked: iRODS only allows a proxy user to act on behalf of a different client
    # user if the proxy user is a rodsadmin. This is the case for server-to-server
    # connections, which originate from other servers in the zone.
    if (proxy_user['user_name'] == 'anonymous'
            and not check_anonymous_access_allowed(ctx, client_address)):
        return f'Refused access to anonymous account from address {client_address}.'

    if check_max_connections_exceeded(ctx):
        return f'Refused access for {client_user["user_name"]}#{client_user["irods_zone"]}, max connections exceeded.'

    return None


def is_forwarded_pam_auth_request(proxy_user_data: dict,
                                  auth_scheme: Optional[str],
                                  auth_operation: Optional[str]) -> bool:
    """Check whether an authentication framework (API 110000) request is a PAM password
       check.

    The consumer forwards such requests over a server-to-server connection on which it
    has already authenticated with the service account, so the proxy user differs from
    the authenticating user. We rely on the privilege level rather than the proxy user
    name, because the name comes from the startup pack and has not been verified until
    the proxy user has authenticated.

    :param proxy_user_data: Proxy user data from the session variables
    :param auth_scheme:     Authentication scheme of the request
    :param auth_operation:  Authentication operation of the request

    :returns: Boolean indicating whether this is a forwarded PAM password check
    """
    # Refers to rodsadmin privileges in local zone
    return (proxy_user_data['authentication_info']['privilege_level'] == constants.LOCAL_PRIV_USER_AUTH
            and auth_scheme == 'pam_password'
            and auth_operation == 'auth_agent_auth_request')


def is_privileged_proxy_user(proxy_user_data: dict) -> bool:
    """Check whether the proxy user of a connection has rodsadmin privileges in the local zone.

    This is the case for rodsadmin clients and for server-to-server connections, where the
    service account is the proxy user. We rely on the privilege level rather than the proxy
    user name, because the name comes from the startup pack.

    :param proxy_user_data: Proxy user data from the session variables

    :returns: Boolean indicating whether the proxy user is a privileged local user
    """
    # Refers to rodsadmin privileges in local zone
    try:
        return int(proxy_user_data['authentication_info']['privilege_level']) == constants.LOCAL_PRIV_USER_AUTH
    except (KeyError, TypeError, ValueError):
        return False


# Name of the data request status attribute. This value must match DATAREQUESTSTATUSATTRNAME
# in datarequest.py. It is duplicated here so that this module does not depend on the
# data request module, and the metadata policy logic can be unit tested.
DATAREQUEST_STATUS_ATTR_NAME = "status"


class MetadataPolicyCategory(Enum):
    """Category of a metadata modification, which determines which policy checks apply to it."""

    # Metadata modifications that are allowed in general, because they do not affect
    # reserved attributes, or apply to an entity other than a collection or data object.
    UNRESTRICTED = 'unrestricted'

    # Change of the status attribute of a research or deposit folder.
    FOLDER_STATUS = 'folder_status'

    # Change of research or deposit organizational metadata for scheduling revisions / replication.
    SCHEDULED_ORG_METADATA = 'scheduled_org_metadata'

    # Change of the status attribute of a vault data package.
    VAULT_STATUS = 'vault_status'

    # Change of research package metadata, which is set when saving the metadata form.
    RESEARCH_USER_METADATA = 'research_user_metadata'

    # Change of the status attribute of a data request.
    DATAREQUEST_STATUS = 'datarequest_status'


def get_metadata_policy_category(obj_type: str,
                                 obj_name: str,
                                 attr: str,
                                 unit: str) -> MetadataPolicyCategory:
    """Determine which category of metadata policy checks applies to a metadata modification.

    :param obj_type: Type of the entity, as used by imeta (-d, -C, -R, -u)
    :param obj_name: Name of the entity (logical path for data objects and collections)
    :param attr:     Attribute name of the AVU
    :param unit:     Unit of the AVU

    :returns: Category of policy checks for this modification
    """
    if obj_type not in ['-d', '-C']:
        # Metadata policies only apply to collections and data objects.
        return MetadataPolicyCategory.UNRESTRICTED

    space = pathutil.info(obj_name).space

    if space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT] and attr == constants.IISTATUSATTRNAME:
        return MetadataPolicyCategory.FOLDER_STATUS

    elif (space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT]
          and attr in [constants.UUORGMETADATAPREFIX + "revision_scheduled",
                       constants.UUORGMETADATAPREFIX + "replication_scheduled"]):
        return MetadataPolicyCategory.SCHEDULED_ORG_METADATA

    elif space is pathutil.Space.VAULT and attr == constants.IIVAULTSTATUSATTRNAME:
        return MetadataPolicyCategory.VAULT_STATUS

    elif obj_type == '-C' and space is pathutil.Space.RESEARCH and unit.startswith(constants.UUUSERMETADATAROOT + '_'):
        return MetadataPolicyCategory.RESEARCH_USER_METADATA

    elif space is pathutil.Space.DATAREQUEST and attr == DATAREQUEST_STATUS_ATTR_NAME:
        return MetadataPolicyCategory.DATAREQUEST_STATUS

    else:
        return MetadataPolicyCategory.UNRESTRICTED


def get_folder_status_modification_error(option: str, unit: str) -> Optional[str]:
    """Validate the form of a modification of the folder status attribute.

    :param option: Metadata operation (add, set, rm, rmw, ...)
    :param unit:   Unit of the AVU

    :returns: Reason why the modification is not allowed, or None if its form is valid
    """
    if unit != '':
        return 'Invalid status attribute'

    if option not in ['set', 'rm', 'rmw']:
        # "add" has no meaning on the status attribute, as there must
        # always be either 0 or 1 instance of this attr.
        return 'Only "set" and "rm" operations allowed on folder status attribute'

    return None


def get_folder_status_removal_error(option: str, value: str, current_status: str) -> Optional[str]:
    """Check whether a removal of the folder status attribute removes the current status.

    The metadata policy treats removing the folder status attribute as a transition
    from the current status to FOLDER (no status), and the pre-transition actions
    (e.g. removing the folder locks) are performed before the AVU is actually removed.
    The transition is validated against the current status, not against the value in
    the request. So without this check, a request that removes a status value that the
    folder does not have would be validated and acted upon as if the current status
    were removed, while the catalog removes nothing:

    - imeta rm / rmw: the catalog operation fails, but the pre-transition actions
      (e.g. unlocking the folder) have already been performed.
    - The atomic metadata operations API: removing a non-existent AVU silently succeeds,
      so the request succeeds and the post-transition actions are performed as well.

    For example, a user could unlock a submitted folder by removing a bogus status value,
    while the folder keeps its SUBMITTED status. To prevent this, a removal is only allowed
    if it matches the current status, so that the AVU is really removed and the status
    transition actually takes place.

    :param option:         Metadata operation (add, set, rm, rmw, ...)
    :param value:          Value of the AVU (an SQL LIKE pattern for rmw)
    :param current_status: Current value of the folder status attribute ('' if the folder has no status)

    :returns: Reason why the removal is not allowed, or None if it is allowed or the operation is not a removal
    """
    if option == 'rm':
        matches = value == current_status
    elif option == 'rmw':
        matches = misc.sql_like_match(value, current_status)
    else:
        return None

    if current_status == '' or not matches:
        return 'Folder status to remove does not match current folder status'

    return None


def is_scheduled_org_metadata_option_allowed(option: str) -> bool:
    """Check whether a regular user may perform a metadata operation on scheduling metadata.

    :param option: Metadata operation (add, set, rm, rmw, ...)

    :returns: Boolean indicating whether a regular user may perform this operation
    """
    return option in ['add']


# Range of the balance IDs in the values of the scheduling metadata. Must match the range
# used when scheduling replication (replication.py) and revisions (revisions.py).
SCHEDULED_ORG_METADATA_BALANCE_ID_MIN = 1
SCHEDULED_ORG_METADATA_BALANCE_ID_MAX = 64


def is_valid_scheduling_balance_id(balance_id: str) -> bool:
    """Check whether a string is a valid balance ID for scheduling metadata.

    :param balance_id: String to validate as balance ID

    :returns: Boolean indicating whether the string is a valid balance ID
    """
    # Only accept plain ASCII digits: int() also accepts e.g. whitespace, signs and non-ASCII digits.
    return (re.fullmatch(r'[0-9]{1,2}', balance_id, flags=re.ASCII) is not None
            and SCHEDULED_ORG_METADATA_BALANCE_ID_MIN <= int(balance_id) <= SCHEDULED_ORG_METADATA_BALANCE_ID_MAX)


def get_scheduled_org_metadata_value_error(attr: str, value: str) -> Optional[str]:
    """Validate the format of the value of scheduling metadata added by a regular user.

    Regular users may add the scheduling attributes, because the ruleset schedules
    replication and revisions in the context of the user who uploads or changes a
    data object. The batch replication and revision jobs process these AVUs with
    rodsadmin privileges and trust their values:

    - The jobs parse the balance ID with int() before checking whether the data
      object belongs to their balance range. An invalid value makes every job run
      fail on that data object, which can block processing for all users.
    - The resource names are used as source and destination of the replication
      and are included in the options of the replication call, separated by '++++'.
      Characters such as '+' and '=' could be used to inject additional options.

    Therefore, the value must have exactly the format that the ruleset itself uses:

    - org_replication_scheduled: "<source resource>,<destination resource>,<balance ID>"
    - org_revision_scheduled:    "<resource>,<balance ID>"

    Resource names must be valid iRODS resource names. Whether the resources exist
    is not checked.

    :param attr:  Attribute name of the AVU
    :param value: Value of the AVU

    :returns: Reason why the value is not allowed, or None if its format is valid or the attribute is not scheduling metadata
    """
    parts = value.split(',')

    if attr == constants.UUORGMETADATAPREFIX + "replication_scheduled":
        valid = (len(parts) == 3
                 and yoda_names.is_valid_resource_name(parts[0])
                 and yoda_names.is_valid_resource_name(parts[1])
                 and is_valid_scheduling_balance_id(parts[2]))
        expected = '<source resource>,<destination resource>,<balance ID>'
    elif attr == constants.UUORGMETADATAPREFIX + "revision_scheduled":
        valid = (len(parts) == 2
                 and yoda_names.is_valid_resource_name(parts[0])
                 and is_valid_scheduling_balance_id(parts[1]))
        expected = '<resource>,<balance ID>'
    else:
        return None

    if not valid:
        return f'Invalid value for attribute {attr}, expected format: {expected}'

    return None


class AtomicMetadataRequest(NamedTuple):
    """Request to the atomic metadata operations API, expressed in terms of imeta operations."""

    obj_type:   str                                 # -d, -C, -R or -u
    obj_name:   str                                 # Name of the entity
    operations: List[Tuple[str, str, str, str]]     # List of (option, attribute, value, unit)


# Mapping of atomic metadata operations API entity types to imeta object types.
ATOMIC_METADATA_ENTITY_TYPES = {'collection':  '-C',
                                'data_object': '-d',
                                'resource':    '-R',
                                'user':        '-u'}

# Mapping of atomic metadata operations to equivalent imeta operations.
ATOMIC_METADATA_OPERATIONS = {'add':    'add',
                              'remove': 'rm'}


def get_atomic_metadata_operations(json_input: bytes) -> Optional[AtomicMetadataRequest]:
    """Parse the input of the atomic metadata operations API.

    The input of the atomic metadata operations API (rc_atomic_apply_metadata_operations,
    API number 20002) is a JSON object with an "entity_name" string, an "entity_type" string,
    an optional "admin_mode" boolean and a list of "operations". Each operation has an
    "operation" (add or remove), an "attribute", a "value" and optional "units".
    The client library includes the terminating NUL byte in the buffer.

    Operations are converted to the equivalent imeta operations, so that the same
    policy logic can be applied as for regular metadata modifications.

    :param json_input: Raw input buffer of the API request

    :returns: Parsed request, or None if the input could not be parsed or is not valid
    """
    try:
        data = jsonutil.fast_parse(json_input.rstrip(b'\x00').decode('utf-8'))
    except (jsonutil.ParseError, UnicodeDecodeError):
        return None

    if not isinstance(data, dict):
        return None

    entity_name = data.get('entity_name')
    entity_type = data.get('entity_type')
    operations = data.get('operations')

    if (not isinstance(entity_name, str)
            or not isinstance(entity_type, str)
            or entity_type not in ATOMIC_METADATA_ENTITY_TYPES
            or not isinstance(operations, list)):
        return None

    if 'admin_mode' in data and not isinstance(data['admin_mode'], bool):
        return None

    result = []
    for operation in operations:
        if not isinstance(operation, dict):
            return None

        op = operation.get('operation')
        attr = operation.get('attribute')
        value = operation.get('value')
        unit = operation.get('units', '')

        if (not isinstance(op, str)
                or op not in ATOMIC_METADATA_OPERATIONS
                or not isinstance(attr, str)
                or not isinstance(value, str)
                or not isinstance(unit, str)):
            return None

        result.append((ATOMIC_METADATA_OPERATIONS[op], attr, value, unit))

    return AtomicMetadataRequest(ATOMIC_METADATA_ENTITY_TYPES[entity_type], entity_name, result)


def get_atomic_folder_status_operations_error(request: AtomicMetadataRequest) -> Optional[str]:
    """Check whether a request to the atomic metadata operations API combines folder status changes with other operations.

    The policy for folder status changes does not only validate the change: it also performs
    the pre-transition actions (e.g. unlocking the folder or clearing its provenance log).
    These actions are committed immediately, independently of the atomic metadata operations.
    The operations of an atomic request are checked one by one, so if a folder status change is
    combined with other operations, the actions of the folder status change could be performed
    even though the request as a whole is denied or the operations are not all applied as
    validated. For example, removing the current SUBMITTED status followed by an operation that
    is not allowed would unlock the folder, while it keeps its SUBMITTED status. Similarly,
    repeating a removal of the folder status would perform the transition actions twice.

    Therefore, a folder status change must be the only operation in an atomic request, so that
    the pre-transition actions and the change itself either both take place or neither does.
    The ruleset itself does not change the folder status using this API.

    :param request: Parsed request to the atomic metadata operations API

    :returns: Reason why the request is not allowed, or None if it does not combine folder status changes with other operations
    """
    has_folder_status_operation = any(
        get_metadata_policy_category(request.obj_type, request.obj_name, attr, unit) is MetadataPolicyCategory.FOLDER_STATUS
        for _, attr, _, unit in request.operations)

    if has_folder_status_operation and len(request.operations) != 1:
        return 'A folder status change must be the only operation in an atomic metadata request'

    return None


def get_atomic_acl_operations_logical_path(json_input: bytes) -> Optional[str]:
    """Extract the logical path from the input of the atomic ACL operations API.

    The input of the atomic ACL operations API (rc_atomic_apply_acl_operations,
    API number 20005) is a JSON object with a "logical_path" string and a list of
    "operations". The client library includes the terminating NUL byte in the buffer.

    :param json_input: Raw input buffer of the API request

    :returns: Logical path, or None if the input could not be parsed
    """
    try:
        data = jsonutil.fast_parse(json_input.rstrip(b'\x00').decode('utf-8'))
    except (jsonutil.ParseError, UnicodeDecodeError):
        return None

    if not isinstance(data, dict):
        return None

    logical_path = data.get('logical_path')
    if not isinstance(logical_path, str):
        return None

    return logical_path


def get_touch_logical_path(json_input: bytes) -> Optional[str]:
    """Extract the logical path from the input of the touch API.

    The input of the touch API (rc_touch, API number 20007) is a JSON object with a
    "logical_path" string and an optional "options" object. The client library
    includes the terminating NUL byte in the buffer.

    :param json_input: Raw input buffer of the API request

    :returns: Logical path, or None if the input could not be parsed
    """
    try:
        data = jsonutil.fast_parse(json_input.rstrip(b'\x00').decode('utf-8'))
    except (jsonutil.ParseError, UnicodeDecodeError):
        return None

    if not isinstance(data, dict):
        return None

    logical_path = data.get('logical_path', None)
    if not isinstance(logical_path, str):
        return None

    return logical_path


def is_acl_modification_restricted_path(path: str) -> bool:
    """Check whether ACL modifications by regular users are prohibited on a path.

    Regular users are not allowed to change ACLs in research and deposit space.
    The path is checked both as given and in normalized form (duplicate slashes,
    trailing slashes and '.'/'..' components removed), so that non-canonical
    spellings of a path cannot be used to bypass the check.

    :param path: Logical path to check

    :returns: Boolean indicating whether ACL modifications are restricted for this path
    """
    restricted_spaces = [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT]
    normalized_path = posixpath.normpath(re.sub('/+', '/', path))

    return any(pathutil.info(p).space in restricted_spaces
               for p in (path, normalized_path))


# Keywords in the condInput of data object operations (e.g. put, create, open, copy, replicate)
# that make the iRODS server apply metadata or ACLs to the data object when the replica is
# finalized (e.g. "iput --metadata" and "iput --acl"). See lib/core/include/irods/rodsKeyWdDef.h.
INCLUDED_METADATA_ACL_KEYWORDS = {'metadataIncluded': 'metadata',
                                  'aclIncluded':      'ACLs'}


def get_cond_input_keys(cond_input: object) -> List[str]:
    """Get the keywords of a condInput (keyValPair_t) structure of an API request.

    :param cond_input: condInput structure, as passed to a policy enforcement point

    :returns: List of keywords in the condInput
    """
    return [str(cond_input.key[i]) for i in range(cond_input.len)]


def get_included_metadata_acl_error(cond_input_keys: List[str]) -> Optional[str]:
    """Check whether a data object operation includes metadata or ACLs to apply to the data object.

    The iRODS server applies metadata and ACLs that are included in a data object operation
    (e.g. "iput --metadata" and "iput --acl") when the replica is finalized. It does so by calling
    the atomic metadata operations API and the access control API internally, which does not
    trigger the policy enforcement points of these APIs. As a result, these modifications would
    bypass the Yoda metadata policies (e.g. for folder status and scheduling metadata) and ACL
    policies (e.g. no ACL changes by regular users in research space). Yoda does not use this
    feature, so such operations are not allowed for regular users.

    :param cond_input_keys: Keywords in the condInput of the data object operation

    :returns: Reason why the operation is not allowed, or None if it does not include metadata or ACLs
    """
    included = [what for keyword, what in INCLUDED_METADATA_ACL_KEYWORDS.items() if keyword in cond_input_keys]
    if included:
        return f'Including {" and ".join(included)} in data object operations is not allowed'

    return None
