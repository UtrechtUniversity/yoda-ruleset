"""Functions for group management and group queries."""
from __future__ import annotations

__copyright__ = 'Copyright (c) 2018-2026, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import time
from collections import OrderedDict
from datetime import datetime
from traceback import format_exc
from typing import Any, Callable, Iterable, List, Optional, Tuple

import genquery

import schema
import sram
from groups_import import parse_data
from util import *

__all__ = ['api_group_data',
           'api_group_categories',
           'api_group_subcategories',
           'api_group_process_csv',
           'rule_group_provision_external_user',
           'rule_group_remove_external_user',
           'rule_group_check_external_user',
           'rule_group_expiration_date_validate',
           'rule_group_description_validate',
           'rule_user_exists',
           'rule_group_user_exists',
           'api_group_search_users',
           'api_group_exists',
           'api_group_create',
           'api_group_update',
           'api_group_delete',
           'api_group_get_description',
           'api_group_user_is_member',
           'api_group_user_add',
           'api_group_user_update_role',
           'api_group_get_user_role',
           'api_group_remove_user_from_group',
           'rule_group_sram_sync',
           'rule_external_users_sram_sync',
           'rule_sram_migration']


def get_groups_data(ctx: rule.Context) -> Iterable[Any]:
    """Return groups and related data."""
    groups = {}

    # First query: obtain a list of groups with group attributes.
    included_attributes = "('category', 'subcategory', 'schema_id', 'data_classification', 'manager', 'description', 'expiration_date', 'sram_co')"
    group_attrs = genquery.row_iterator(
        "USER_GROUP_NAME, META_USER_ATTR_NAME, META_USER_ATTR_VALUE",
        f"USER_TYPE = 'rodsgroup' AND META_USER_ATTR_NAME IN {included_attributes}",
        genquery.AS_LIST, ctx
    )

    for name, attr, value in group_attrs:
        group = groups.setdefault(name, {
            "name": name,
            "managers": [],
            "members": [],
            "read": [],
            "invited": []
        })

        if attr in ["schema_id", "data_classification", "category", "subcategory", "sram_co"]:
            group[attr] = value
        elif attr in ('description', 'expiration_date'):
            # Deal with legacy use of '.' for empty description metadata and expiration date.
            group[attr] = '' if value == '.' else value
        elif attr == "manager":
            group["managers"].append(value)

    # Second query: obtain list of groups with memberships.
    group_members = genquery.row_iterator(
        "USER_GROUP_NAME, USER_NAME, USER_ZONE",
        "USER_TYPE != 'rodsgroup'",
        genquery.AS_LIST, ctx
    )

    for group_name, user_name, user_zone in group_members:
        if group_name in (user_name, 'rodsadmin', 'public'):
            continue

        user = f"{user_name}#{user_zone}"
        if group_name.startswith("read-"):
            # Match read-* group with research-* group.
            group = groups.get(f"research-{group_name[5:]}")
            if group:
                group["read"].append(user)
        elif not group_name.startswith("vault-"):
            group = groups.get(group_name)
            if group:
                group["members"].append(user)

    # Third query: obtain list of invited SRAM users.
    if config.enable_sram:
        sram_invites = genquery.row_iterator(
            "META_USER_ATTR_VALUE, USER_NAME, USER_ZONE",
            "USER_TYPE != 'rodsgroup' AND META_USER_ATTR_NAME = '{}'".format(constants.UUORGMETADATAPREFIX + "sram_invited"),
            genquery.AS_LIST, ctx
        )
        for group_name, user_name, user_zone in sram_invites:
            user = f"{user_name}#{user_zone}"
            group = groups.get(group_name)
            if group:
                group["invited"].append(user)

    return groups.values()


def get_group_data(ctx: rule.Context, name: str) -> dict | None:
    """Get data for one group."""
    group = None

    # First query: obtain a list group attributes.
    group_attrs = genquery.row_iterator(
        "META_USER_ATTR_NAME, META_USER_ATTR_VALUE",
        f"USER_GROUP_NAME = '{name}' AND USER_TYPE = 'rodsgroup'",
        genquery.AS_LIST, ctx
    )

    for attr, value in group_attrs:
        if group is None:
            group = {
                "name": name,
                "managers": [],
                "members": [],
                "read": []
            }

        if attr in ["schema_id", "data_classification", "category", "subcategory", "sram_co"]:
            group[attr] = value
        elif attr in ('description', 'expiration_date'):
            # Deal with legacy use of '.' for empty description metadata and expiration date.
            group[attr] = '' if value == '.' else value
        elif attr == "manager":
            group["managers"].append(value)

    if group is None or name.startswith("vault-"):
        return group

    # Second query: obtain group memberships.
    group_members = genquery.row_iterator(
        "USER_NAME, USER_ZONE",
        f"USER_GROUP_NAME = '{name}' AND USER_TYPE != 'rodsgroup'",
        genquery.AS_LIST, ctx
    )

    for user, zone in group_members:
        if name not in (user, 'rodsadmin', 'public'):
            group["members"].append(f"{user}#{zone}")

    if not name.startswith("research-"):
        return group

    # Third query: obtain group read memberships.
    read_group = "read-" + name[9:]
    group_readers = genquery.row_iterator(
        "USER_NAME, USER_ZONE",
        f"USER_GROUP_NAME = '{read_group}' AND USER_TYPE != 'rodsgroup'",
        genquery.AS_LIST, ctx
    )

    for user, zone in group_readers:
        if user != read_group:
            group["read"].append(f"{user}#{zone}")

    return group


def get_categories(ctx: rule.Context) -> List[str]:
    """Get a list of all group categories.

    :param ctx:      Combined type of a ctx and rei struct

    :returns: List of all group categories
    """
    categories = list(genquery.Query(
                      ctx, "ORDER_DESC(META_USER_ATTR_VALUE)",
                      "USER_TYPE = 'rodsgroup' AND META_USER_ATTR_NAME = 'category'",
                      output=genquery.AS_LIST))

    return [category for category, in categories]


def get_datamanager_categories(ctx: rule.Context, username: Optional[str] = None) -> List[str]:
    """Get a list of all categories where current user is datamanager.

    :param ctx:      Combined type of a ctx and rei struct
    :param username: Name of user to check for (None for current user)

    :returns: List of all categories where current user is datamanager
    """
    effective_user = user.name(ctx) if username is None else username
    datamanager_groups = list(genquery.Query(
                              ctx, 'USER_GROUP_NAME',
                              f"USER_NAME = '{effective_user}' AND USER_ZONE = '{user.zone(ctx)}' AND USER_GROUP_NAME like 'datamanager-%'",
                              output=genquery.AS_LIST))

    # Example: 'datamanager-initial' is groupname of datamanager, second part is category.
    return [
        '-'.join(group_name.split('-')[1:])
        for group_name, in datamanager_groups
    ]


def get_subcategories(ctx: rule.Context, category: str) -> List[str]:
    """Get a list of all subcategories within a given group category.

    :param ctx:      Combined type of a ctx and rei struct
    :param category: Category to retrieve subcategories of

    :returns: List of all subcategories within a given group category
    """
    subcategories = set()  # Unique subcategories.
    group_metadata = {}    # Group name => { category => .., subcategory => .. }

    # Collect metadata of each group into `group_metadata` until both
    # the category and subcategory are available, then add the subcategory
    # to `categories` if the category name matches.
    groups = list(genquery.Query(
                  ctx, "USER_GROUP_NAME, META_USER_ATTR_NAME, META_USER_ATTR_VALUE",
                  "USER_TYPE = 'rodsgroup' AND META_USER_ATTR_NAME IN('category','subcategory')",
                  output=genquery.AS_LIST))

    for group_name, attr_name, attr_value in groups:
        if group_name not in group_metadata:
            group_metadata[group_name] = {}

        group_metadata[group_name][attr_name] = attr_value

        # Check if metadata is complete.
        if 'category' in group_metadata[group_name] and 'subcategory' in group_metadata[group_name]:
            # Filter on category.
            if group_metadata[group_name]['category'] == category:
                subcategories.add(group_metadata[group_name]['subcategory'])
            del group_metadata[group_name]

    return sorted(subcategories)


def user_role(ctx: rule.Context, username: str, group_name: str) -> str:
    """Get role of user in group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   User to return type of
    :param group_name: Group name of user

    :returns: User role ('none' | 'reader' | 'normal' | 'manager')
    """
    group = get_group_data(ctx, group_name)
    if '#' not in username:
        username = f"{username}#{user.zone(ctx)}"

    if group:
        if username in group["managers"]:
            return "manager"
        elif username in group["members"]:
            return "normal"
        elif username in group["read"]:
            return "reader"

    return "none"


@api.make()
def api_group_get_user_role(ctx: rule.Context, username: str, group_name: str) -> str:
    """Get role of user in group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   User to return type of
    :param group_name: Group name of user

    :returns: User role ('none' | 'reader' | 'normal' | 'manager')
    """
    return user_role(ctx, username, group_name)


def user_is_datamanager(ctx: rule.Context, category: str, user: str) -> bool:
    """Return if user is datamanager of category.

    :param ctx:      Combined type of a ctx and rei struct
    :param category: Category to check if user is datamanger of
    :param user:     User to check if user is datamanger

    :returns: Boolean indicating if user is datamanager
    """
    return user_role(ctx, user, 'datamanager-{}'.format(category)) \
        in ('normal', 'manager')


def group_category(ctx: rule.Context, group: str) -> str:
    """Return category of group.

    :param ctx:   Combined type of a ctx and rei struct
    :param group: Group to return category of

    :returns: Category name of group
    """
    if group.startswith('vault-'):
        group = ctx.uuGetBaseGroup(group, '')['arguments'][1]
    return ctx.uuGroupGetCategory(group, '', '')['arguments'][1]


@api.make()
def api_group_data(ctx: rule.Context) -> dict:
    """Retrieve group data as hierarchy for user.

    The structure of the group hierarchy parameter is as follows:
    {
      'CATEGORY_NAME': {
        'SUBCATEGORY_NAME': {
          'GROUP_NAME': {
            'description': 'GROUP_DESCRIPTION',
            'data-classification': 'GROUP_DATA_CLASSIFICATION',
            'members': {
              'USER_NAME': {
                'access': (reader | normal | manager)
              }, ...
            }
          }, ...
        }, ...
      }, ...
    }

    :param ctx: Combined type of a ctx and rei struct

    :returns: Group hierarchy, user type and user zone. Only group types managed
              by the group manager are included.
    """
    return (internal_api_group_data(ctx))


def internal_api_group_data(ctx: rule.Context) -> dict:
    # This is the entry point for integration tests against api_group_data
    if user.is_rodsadmin(ctx):
        groups = get_groups_data(ctx)
    else:
        groups    = get_groups_data(ctx)
        full_name = user.full_name(ctx)

        categories = get_datamanager_categories(ctx)

        # Filter groups (only return groups user is part of)
        groups = list(filter(
            lambda group:
                full_name in group['read'] + group['members']
                or ('category' in group and group['category'] in categories), groups))

    # Only process group types managed via group manager
    managed_prefixes = ("priv-", "deposit-", "research-", "grp-", "datamanager-", "datarequests-", "intake-")
    groups = list(filter(lambda group: group['name'].startswith(managed_prefixes), groups))

    # Prepare dictionary for quick lookup of category/environment-level schemas
    schema_lookup_dict = schema.get_schema_category_lookup_dict(ctx)

    # Sort groups on name.
    groups = sorted(groups, key=lambda d: d['name'])

    # Gather group creation dates.
    creation_dates = {}
    zone = user.zone(ctx)
    iter = genquery.row_iterator(
        "USER_NAME, USER_CREATE_TIME",
        f"USER_TYPE = 'rodsgroup' AND USER_ZONE = '{zone}' AND USER_NAME NOT LIKE 'vault-%' and USER_NAME NOT LIKE 'grp-%'",
        genquery.AS_LIST, ctx
    )
    for row in iter:
        creation_dates[row[0]] = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(int(row[1])))

    group_hierarchy = OrderedDict()
    for group in groups:
        group['members'] = sorted(group['members'])
        members = OrderedDict()

        # Normal users
        for member in group['members']:
            members[member] = {'access': 'normal'}

        # Managers
        for member in group['managers']:
            members[member] = {'access': 'manager'}

        # Read users
        for member in group['read']:
            members[member] = {'access': 'reader'}

        # Invited SRAM users
        for member in group['invited']:
            if member in members:
                members[member]['sram'] = 'invited'

        # Log the group which has either no category or subcategory.
        missing = [attribute for attribute in ('category', 'subcategory') if attribute not in group]
        if missing:
            log.write(ctx, 'Group "{}" is not shown in the group hierarchy, it has no {}'.format(
                group['name'], ' and no '.join(missing)))
            continue

        group_hierarchy.setdefault(group['category'], OrderedDict())
        group_hierarchy[group['category']].setdefault(group['subcategory'], OrderedDict())

        # Check whether schema_id is present on group level.
        # If not, use the environment or category default
        if "schema_id" not in group:
            group["schema_id"] = schema_lookup_dict[group.get('category', "__nocategory")]

        group_hierarchy[group['category']][group['subcategory']][group['name']] = {
            'description': group.get('description', ''),
            'schema_id': group['schema_id'],
            'expiration_date': group.get('expiration_date', ''),
            'data_classification': group.get('data_classification', ''),
            'creation_date': creation_dates.get(group['name'], ''),
            'sram_co': group.get('sram_co', ''),
            'members': members
        }

    # Ensure System is the first category.
    try:
        group_hierarchy.move_to_end("System", last=False)
    except KeyError:
        pass

    # Per category the group data has to be ordered by subcat asc as well
    subcat_ordered_group_hierarchy = OrderedDict()
    for cat in group_hierarchy:
        subcats_data = group_hierarchy[cat]
        # order on subcat level per category
        subcat_ordered_group_hierarchy[cat] = OrderedDict(sorted(subcats_data.items(), key=lambda x: x[0]))

    # Sort categories: 'System' first, then all others alphabetically
    subcat_ordered_group_hierarchy = OrderedDict(sorted(subcat_ordered_group_hierarchy.items(), key=lambda item: (item[0] != 'System', item[0].lower())))

    return {'group_hierarchy': subcat_ordered_group_hierarchy, 'user_type': user.get_type(ctx), 'user_zone': user.zone(ctx)}


def user_is_a_datamanager(ctx: rule.Context) -> bool:
    """Return groups whether current user is datamanager of a group, not specifically of a specific group.

    :param ctx: Combined type of a ctx and rei struct

    :returns: Boolean indicating if user is a datamanager.
    """

    is_a_datamanager = False

    iter = genquery.row_iterator(
        "USER_NAME",
        "USER_TYPE = 'rodsgroup' AND USER_NAME like 'datamanager-%'",
        genquery.AS_LIST, ctx
    )
    for row in iter:
        if group.is_member(ctx, row[0]):
            is_a_datamanager = True
            # no need to check for more - this user is a datamanager
            break

    return is_a_datamanager


@api.make()
def api_group_process_csv(ctx: rule.Context, csv_header_and_data: str, allow_update: bool, delete_users: bool) -> api.Result:
    """Process contents of CSV file containing group definitions.

    Parsing is stopped immediately when an error is found and the rownumber is returned to the user.

    :param ctx:                 Combined type of a ctx and rei struct
    :param csv_header_and_data: CSV data holding a head conform description and the actual row data
    :param allow_update:        Allow updates in groups
    :param delete_users:        Allow for deleting of users from groups

    :returns: Dict containing status, error(s) and the resulting group definitions so the frontend can present the results

    """
    # Only admins and datamanagers are allowed to use this functionality.
    if not user.is_rodsadmin(ctx) and not user_is_a_datamanager(ctx):
        return api.Error('errors', ['Insufficient rights to perform this operation'])

    # Step 1: Parse the data in the uploaded file.
    data, error = parse_data(ctx, csv_header_and_data)
    if len(error):
        return api.Error('errors', [error])

    # Step 2: Validate the data.
    validation_errors = validate_data(ctx, data, allow_update)
    if len(validation_errors) > 0:
        return api.Error('errors', validation_errors)

    # Step 3: Create / update groups.
    status_msg = apply_data(ctx, data, allow_update, delete_users)
    if status_msg['status'] == 'error':
        return api.Error('errors', [status_msg['message']])

    return api.Result.ok(info=[status_msg['message']])


def validate_data(ctx: rule.Context, data: dict, allow_update: bool) -> List:
    """Validation of extracted data.

    :param ctx:          Combined type of a ctx and rei struct
    :param data:         Data to be processed
    :param allow_update: Allow for updating of groups

    :returns: Errors if found any
    """
    errors = []

    can_add_category = user.is_member_of(ctx, 'priv-category-add')
    is_admin = user.is_rodsadmin(ctx)

    for (category, subcategory, groupname, _managers, _members, _viewers, _schema_id, _expiration_date) in data:

        if group.exists(ctx, groupname) and not allow_update:
            errors.append('Group "{}" already exists. It has not been updated.'.format(groupname))

        # Is user admin or has category add privileges?
        if not (is_admin or can_add_category):
            if category not in get_categories(ctx):
                # Insufficient permissions to add new category.
                errors.append('Category {} does not exist and cannot be created due to insufficient permissions.'.format(category))
            elif subcategory not in get_subcategories(ctx, category):
                # Insufficient permissions to add new subcategory.
                errors.append('Subcategory {} does not exist and cannot be created due to insufficient permissions.'.format(subcategory))

    return errors


def apply_data(ctx: rule.Context, data: dict, allow_update: bool, delete_users: bool) -> dict:
    """ Update groups with the validated data

    :param ctx:          Combined type of a ctx and rei struct
    :param data:         Data to be processed
    :param allow_update: Allow updates in groups
    :param delete_users:  Allow for deleting of users from groups

    :returns: Errors if found any, or message with actions if everything is successful
    """

    for (category, subcategory, group_name, managers, members, viewers, schema_id, expiration_date) in data:
        new_group = False
        users_added, users_removed, roles_changed = 0, 0, 0
        message = ''

        log.write(ctx, 'CSV import - Adding and updating group: {}'.format(group_name))

        # First create the group. Note that the actor will become a groupmanager
        if not len(schema_id):
            schema_id = config.default_yoda_schema
        response = group_create(ctx, group_name, category, subcategory, schema_id, expiration_date, '', 'unspecified', False)
        if response:
            new_group = True
            message += "Group '{}' created.".format(group_name)
        elif (response.status == "error_group_exists" or (response.status == "error_sram_error" and "already exists" in response.status_info)) and allow_update:
            log.write(ctx, 'CSV import - WARNING: group "{}" not created, it already exists'.format(group_name))
            message += "Group '{}' already exists.".format(group_name)
        else:
            return {"status": "error", "message": "Error while attempting to create group {}. Status/message: {} / {}".format(group_name, response.status, response.status_info)}

        # Now add the users and set their role if other than member
        allusers = managers + members + viewers
        for username in list(set(allusers)):   # duplicates removed
            currentrole = user_role(ctx, username, group_name)
            if currentrole == "none":
                response = group_user_add(ctx, username, group_name)
                if response:
                    currentrole = "normal"
                    log.write(ctx, "CSV import - Notice: added user {} to group {}".format(username, group_name))
                    users_added += 1
                else:
                    log.write(ctx, "CSV import - Warning: error occurred while attempting to add user {} to group {}".format(username, group_name))
                    log.write(ctx, "CSV import - Status: {} , Message: {}".format(response.status, response.status_info))
            else:
                log.write(ctx, "CSV import - Notice: user {} is already present in group {}.".format(username, group_name))

            # Set requested role. Note that user could be listed in multiple roles.
            # In case of multiple roles, manager takes precedence over normal,
            # and normal over reader
            role = 'reader'
            if username in members:
                role = 'normal'
            if username in managers:
                role = 'manager'

            if _are_roles_equivalent(role, currentrole):
                log.write(ctx, "CSV import - Notice: user {} already has role {} in group {}.".format(username, role, group_name))
            else:
                response = group_user_update_role(ctx, username, group_name, role)
                roles_changed += 1

                if response:
                    log.write(ctx, "CSV import - Notice: changed role of user {} in group {} to {}".format(username, group_name, role))
                else:
                    log.write(ctx, "CSV import - Warning: error while attempting to change role of user {} in group {} to {}".format(username, group_name, role))
                    log.write(ctx, "CSV import - Status: {} , Message: {}".format(response.status, response.status_info))

        # Always remove the rods user for new groups, unless it is in the
        # CSV file.
        if (new_group and "rods" not in allusers and user_role(ctx, "rods", group_name) != "none"):
            response = group_remove_user_from_group(ctx, "rods", group_name)
            if response:
                log.write(ctx, "CSV import - Notice: removed rods user from group " + group_name)
            else:
                log.write(ctx, "CSV import - Warning: error while attempting to remove user rods from group {}".format(group_name))
                log.write(ctx, "CSV import - Status: {} , Message: {}".format(response.status, response.status_info))

        # Remove users not in sheet
        if delete_users:
            # build list of current users
            currentusers = []
            for prefix in ['read-', 'research-']:
                iter = genquery.row_iterator(
                    "USER_GROUP_NAME, USER_NAME, USER_ZONE",
                    "USER_TYPE != 'rodsgroup' AND USER_GROUP_NAME = '{}'".format(prefix + '-'.join(group_name.split('-')[1:])),
                    genquery.AS_LIST, ctx
                )

                for row in iter:
                    # append [user,group_name]
                    currentusers.append([row[1], row[0]])

            for userdata in currentusers:
                username = userdata[0]
                usergroupname = userdata[1]
                if username not in allusers:
                    if username in managers:
                        if len(managers) == 1:
                            log.write(ctx, "CSV import - Error: cannot remove user {} from group {}, because he/she is the only group manager".format(username, usergroupname))
                            continue
                        else:
                            managers.remove(username)

                    response = group_remove_user_from_group(ctx, username, usergroupname)
                    if response:
                        log.write(ctx, "CSV import - Removing user {} from group {}".format(username, usergroupname))
                        users_removed += 1
                    else:
                        log.write(ctx, "CSV import - Warning: error while attempting to remove user {} from group {}".format(username, usergroupname))
                        log.write(ctx, "CSV import - Status: {} , Message: {}".format(response.status, response.status_info))

        if users_added > 0:
            message += ' Users added ({}).'.format(users_added)
        if users_removed > 0:
            message += ' Users removed ({}).'.format(users_removed)
        if roles_changed > 0:
            message += ' Roles changed ({}).'.format(roles_changed)

        # If no users added, no users removed and not new group created.
        if not any((users_added, users_removed, roles_changed, new_group)):
            message += ' No changes made.'

    return {"status": "ok", "message": message}


def _are_roles_equivalent(a: str, b: str) -> bool:
    """Checks whether two roles are equivalent, Yoda and Yoda-clienttools use slightly different names."""
    r_role_names = ["viewer", "reader"]
    m_role_names = ["member", "normal"]

    if a == b:
        return True
    elif a in r_role_names and b in r_role_names:
        return True
    elif a in m_role_names and b in m_role_names:
        return True
    else:
        return False


def group_user_exists(ctx: rule.Context, group_name: str, username: str, include_readonly: bool) -> bool:
    group = get_group_data(ctx, group_name)
    if '#' not in username:
        username = f"{username}#{user.zone(ctx)}"

    if group:
        if not include_readonly:
            return username in group["members"]
        else:
            return username in group["read"] or username in group["members"]
    else:
        return False


@rule.make(inputs=[0], outputs=[1])
def rule_user_exists(ctx: rule.Context, username: str) -> str:
    """Rule wrapper to check if a user exists.

    :param ctx:      Combined type of a ctx and rei struct
    :param username: User to check for existence

    :returns: Indicator if user exists
    """
    return "true" if user.exists(ctx, username) else "false"


@rule.make(inputs=[0, 1, 2], outputs=[3])
def rule_group_user_exists(ctx: rule.Context, group_name: str, user_name: str, include_readonly: bool) -> str:
    """Check if a user is a member of the given group.

    rule_group_user_exists(group, user, includeRo, membership)
    If includeRo is true, membership of a group's read-only shadow group will be
    considered as well. Otherwise, the user must be a normal member or manager of
    the given group.

    :param ctx:              Combined type of a ctx and rei struct
    :param group_name:       Group to check for user membership
    :param user_name:        User to check for membership
    :param include_readonly: Include read-only shadow group users

    :returns: Indicator if user is a member of the given group.
    """
    exists = group_user_exists(ctx, group_name, user_name, include_readonly)
    return "true" if exists else "false"


@api.make()
def api_group_categories(ctx: rule.Context) -> api.Result:
    """Retrieve category list."""
    return get_categories(ctx)


@api.make()
def api_group_subcategories(ctx: rule.Context, category: str) -> api.Result:
    """Retrieve subcategory list.

    :param ctx:      Combined type of a ctx and rei struct
    :param category: Category to retrieve subcategories of

    :returns: Subcategory list of specified category
    """
    return get_subcategories(ctx, category)


def provisionExternalUser(ctx: rule.Context, username: str, creatorUser: str, creatorZone: str) -> int:
    """Call External User Service API to add new user.

    :param ctx:         Combined type of a ctx and rei struct
    :param username:    Username of external user
    :param creatorUser: User creating the external user
    :param creatorZone: Zone of user creating the external user

    :returns: Response status code
    """
    import requests

    eus_api_fqdn       = config.eus_api_fqdn
    eus_api_port       = config.eus_api_port
    eus_api_secret     = config.eus_api_secret
    eus_api_tls_verify = config.eus_api_tls_verify

    url = 'https://' + eus_api_fqdn + ':' + eus_api_port + '/api/user/add'

    data = {}
    data['username'] = username
    data['creator_user'] = creatorUser
    data['creator_zone'] = creatorZone

    try:
        response = requests.post(url, data=jsonutil.dump(data),
                                 headers={'X-Yoda-External-User-Secret':
                                          eus_api_secret},
                                 timeout=10,
                                 verify=eus_api_tls_verify)
    except (requests.ConnectionError, requests.ConnectTimeout):
        return -1

    return response.status_code


def rule_group_provision_external_user(rule_args, ctx, rei):
    """Provision external user."""
    status = 1
    message = "An internal error occurred."

    status = provisionExternalUser(ctx, rule_args[0], rule_args[1], rule_args[2])

    if status < 0:
        message = """Error: Could not connect to external user service.\n
                     Please contact a Yoda administrator"""
    elif status == 400:
        message = """Error: Invalid request to external user service.\n"
                     Please contact a Yoda administrator"""
    elif status == 401:
        message = """Error: Invalid user credentials for external user service.\n"
                     Please contact a Yoda administrator"""
    elif status == 403:
        message = """Error: Unauthorized request to external user service.\n"
                     Please contact a Yoda administrator"""
    elif status == 405:
        message = """Error: Invalid input for external user service.\n"
                     Please contact a Yoda administrator"""
    elif status == 415:
        message = """Error: Invalid input MIME type for external user service.\n"
                     Please contact a Yoda administrator"""
    elif status == 200 or status == 201 or status == 409:
        status = 0
        message = ""
    elif status == 500:
        status = 0
        message = """Error: could not provision external user service.\n"
                     Please contact a Yoda administrator"""

    rule_args[3] = status
    rule_args[4] = message


def removeExternalUser(ctx: rule.Context, username: str, userzone: str) -> str:
    """Call External User Service API to remove user.

    :param ctx:      Combined type of a ctx and rei struct
    :param username: Username of user to remove
    :param userzone: Zone of user to remove

    :returns: Response status code
    """
    import requests
    eus_api_fqdn       = config.eus_api_fqdn
    eus_api_port       = config.eus_api_port
    eus_api_secret     = config.eus_api_secret
    eus_api_tls_verify = config.eus_api_tls_verify

    url = 'https://' + eus_api_fqdn + ':' + eus_api_port + '/api/user/delete'

    data = {}
    data['username'] = username
    data['userzone'] = userzone

    response = requests.post(url, data=jsonutil.dump(data),
                             headers={'X-Yoda-External-User-Secret':
                                      eus_api_secret},
                             timeout=10,
                             verify=eus_api_tls_verify)

    return str(response.status_code)


@rule.make(inputs=[0, 1], outputs=[])
def rule_group_remove_external_user(ctx: rule.Context, username: str, userzone: str) -> str:
    """Remove external user from EUS

      :param ctx:      Combined type of a ctx and rei struct
      :param username: Name of user to remove
      :param userzone: Zone of user to remove

      :returns:        HTTP status code of remove request, or "0"
                       if insufficient permissions.
   """
    if user.is_rodsadmin(ctx):
        ret = removeExternalUser(ctx, username, userzone)
        ctx.writeString("serverLog", "Status code for removing external user "
                                     + username + "#" + userzone
                                     + " : " + ret)
        return ret
    else:
        ctx.writeString("serverLog", "Cannot remove external user "
                                     + username + "#" + userzone
                                     + " : need admin permissions.")
        return '0'


@rule.make(inputs=[0], outputs=[1])
def rule_group_check_external_user(ctx: rule.Context, username: str) -> str:
    """Check that a user is external.

    :param ctx:      Combined type of a ctx and rei struct
    :param username: Name of the user (without zone) to check if external

    :returns: String indicating if user is external ('1': yes, '0': no)
    """
    if config.enable_sram:
        # All users are internal when SRAM is enabled.
        return '0'

    if yoda_names.is_internal_user(username):
        return '0'
    return '1'


@rule.make(inputs=[0], outputs=[1])
def rule_group_expiration_date_validate(ctx: rule.Context, expiration_date: str) -> str:
    """Validation of expiration date.

    :param ctx:             Combined type of a callback and rei struct
    :param expiration_date: String containing date that has to be validated

    :returns: Indication whether expiration date is an accepted value
    """
    if expiration_date in ["", "."]:
        return 'true'

    try:
        if expiration_date != datetime.strptime(expiration_date, "%Y-%m-%d").strftime('%Y-%m-%d'):
            raise ValueError

        # Expiration date should be in the future
        if expiration_date <= datetime.now().strftime('%Y-%m-%d'):
            raise ValueError
        return 'true'
    except ValueError:
        return 'false'


@rule.make(inputs=[0], outputs=[1])
def rule_group_description_validate(ctx: rule.Context, description: str) -> str:
    """Validation of group description.

    :param ctx:         Combined type of a callback and rei struct
    :param description: Group description that has to be validated

    :returns: Indication whether group description is an accepted value
    """
    return 'true' if yoda_names.is_valid_group_description(description) else 'false'


@api.make()
def api_group_search_users(ctx: rule.Context, pattern: str) -> api.Result:
    (username, zone_name) = user.from_str(ctx, pattern)
    userList = []

    userIter = genquery.row_iterator("USER_NAME, USER_ZONE",
                                     "USER_TYPE = 'rodsuser' AND USER_NAME LIKE '%{}%' AND USER_ZONE LIKE '%{}%'".format(username, zone_name),
                                     genquery.AS_LIST, ctx)

    adminIter = genquery.row_iterator("USER_NAME, USER_ZONE",
                                      "USER_TYPE = 'rodsadmin' AND USER_NAME LIKE '%{}%' AND USER_ZONE LIKE '%{}%'".format(username, zone_name),
                                      genquery.AS_LIST, ctx)

    for row in userIter:
        userList.append("{}#{}".format(row[0], row[1]))
    for row in adminIter:
        userList.append("{}#{}".format(row[0], row[1]))

    userList.sort()
    return userList


@api.make()
def api_group_exists(ctx: rule.Context, group_name: str) -> api.Result:
    """Check if group exists.

    :param ctx:        Combined type of a ctx and rei struct
    :param group_name: Name of the group to check for existence

    :returns: Boolean indicating if group exists
    """
    return group.exists(ctx, group_name)


def group_name_conflicts(ctx: rule.Context, group_name: str) -> Tuple:
    """Return tuple of whether there are name conflicts, and the message"""
    msg_start = f"Group {group_name} not created"
    if group.exists(ctx, group_name):
        return True, f"{msg_start}, it already exists"

    if group_name.startswith('deposit-'):
        research_group_name = group_name.replace('deposit-', 'research-', 1)
        if group.exists(ctx, research_group_name):
            return True, f"{msg_start}, it already exists as a research group"
    else:
        deposit_group_name = group_name.replace("research-", "deposit-", 1)
        if group.exists(ctx, deposit_group_name):
            return True, f"{msg_start}, it already exists as a deposit group"

    vault_group_name = group_name.replace("research-", "vault-", 1)

    if group.exists(ctx, vault_group_name):
        return True, f"{msg_start}, it already exists as a vault group"

    return False, ''


def group_create(ctx: rule.Context,
                 group_name: str,
                 category: str,
                 subcategory: str,
                 schema_id: str,
                 expiration_date: str,
                 description: str,
                 data_classification: str,
                 sram_co: bool) -> api.Result:
    """Create a new group.

    :param ctx:                 Combined type of a ctx and rei struct
    :param group_name:          Name of the group to create
    :param category:            Category of the group to create
    :param subcategory:         Subcategory of the group to create
    :param schema_id:           Schema-id for the group to be created
    :param expiration_date:     Retention period for the group
    :param description:         Description of the group to create
    :param data_classification: Data classification of the group to create
    :param sram_co:             Create SRAM CO if True

    :returns: API status result
    """
    try:
        co_identifier = ''

        # Post SRAM collaboration and connect to service if SRAM is enabled and group is SRAM CO.
        if config.enable_sram and sram_co:
            response_sram = sram.post_collaboration(ctx, group_name, description)

            if "error" in response_sram:
                message = response_sram['message']
                return api.Error('sram_error', message)
            else:
                co_identifier = response_sram['identifier']

            if not sram.connect_service_collaboration(ctx, co_identifier):
                return api.Error('sram_error', 'Something went wrong connecting service to group "{}" in SRAM'.format(group_name))

        name_conflicts_exist, msg = group_name_conflicts(ctx, group_name)
        if name_conflicts_exist:
            return api.Error('group_exists', msg)

        response = ctx.uuGroupAdd(group_name, category, subcategory, schema_id, expiration_date, description, data_classification, co_identifier, str(sram_co), '', '')['arguments']
        status = response[9]
        message = response[10]
        if status == '0':
            # Put SRAM invitation if SRAM is enabled, group is NOT a SRAM CO, user is external and not member of external users CO.
            if config.enable_sram:
                username, _ = user.from_str(ctx, user.name(ctx))
                if (not sram_co and yoda_names.is_email_username(username)
                   and not yoda_names.is_internal_user(username)
                   and not sram.is_user_co_member(ctx, config.sram_external_users_co, username)):
                    sram.put_collaboration_invitation(ctx, group_name, username, config.sram_external_users_co)
                    # Mark user as invited.
                    msi.sudo_obj_meta_add(ctx, user.name(ctx), "-u", constants.UUORGMETADATAPREFIX + "sram_invited", group_name, "", "")
            return api.Result.ok()
        elif status in {'-1089000', '-809000', '-806000'}:
            return api.Error('group_exists', "Group {} not created, it already exists".format(group_name))
        else:
            return api.Error('policy_error', message)
    except Exception:
        log.write(ctx, f'Error occurred when creating group "{group_name}": {format_exc()}')
        return api.Error('error_internal', f'Something went wrong creating group "{group_name}". Please contact a system administrator')


@api.make()
def api_group_create(ctx: rule.Context,
                     group_name: str,
                     category: str,
                     subcategory: str,
                     schema_id: str,
                     expiration_date: str,
                     description: str,
                     data_classification: str,
                     sram_co: bool) -> api.Result:
    """Create a new group.

    :param ctx:                 Combined type of a ctx and rei struct
    :param group_name:          Name of the group to create
    :param category:            Category of the group to create
    :param subcategory:         Subcategory of the group to create
    :param schema_id:           Schema-id for the group to be created
    :param expiration_date:     Retention period for the group
    :param description:         Description of the group to create
    :param data_classification: Data classification of the group to create
    :param sram_co:             If True, create a SRAM CO

    :returns: API status result
    """
    return group_create(ctx, group_name, category, subcategory, schema_id, expiration_date, description, data_classification, sram_co)


@api.make()
def api_group_update(ctx: rule.Context, group_name: str, property_name: str, property_value: str) -> api.Result:
    """Update group property.

    :param ctx:            Combined type of a ctx and rei struct
    :param group_name:     Name of the group to update property of
    :param property_name:  Name of the property to update
    :param property_value: Value of the property to update

    :returns: API status result
    """
    try:
        response = ctx.uuGroupModify(group_name, property_name, property_value, '', '')['arguments']
        status = response[3]
        message = response[4]
        if status == '0':
            return api.Result.ok()
        else:
            return api.Error('policy_error', message)
    except Exception:
        log.write(ctx, f'Error occurred when updating group "{group_name}": {format_exc()}')
        return api.Error('error_internal', f'Something went wrong updating group "{group_name}". Please contact a system administrator')


@api.make()
def api_group_delete(ctx: rule.Context, group_name: str) -> api.Result:
    """Delete a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param group_name: Name of the group to delete

    :returns: API status result
    """
    try:
        co_identifier = sram.get_co_identifier(ctx, group_name)

        response = ctx.uuGroupRemove(group_name, '', '')['arguments']
        status = response[1]
        message = response[2]
        if status != '0':
            return api.Error('policy_error', message)

        # Delete SRAM collaboration if group is a SRAM group.
        if co_identifier and not sram.delete_collaboration(ctx, co_identifier):
            return api.Error('sram_error', 'Something went wrong deleting group "{}" in SRAM'.format(group_name))

        return api.Result.ok()
    except Exception:
        log.write(ctx, f'Error occurred when deleting group "{group_name}": {format_exc()}')
        return api.Error('error_internal', f'Something went wrong deleting group "{group_name}". Please contact a system administrator')


@api.make()
def api_group_get_description(ctx: rule.Context, group_name: str) -> api.Result:
    """Retrieve description of a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param group_name: Name of the group

    :returns: Description of the group
    """
    description = ""
    iter = genquery.row_iterator(
        "META_USER_ATTR_VALUE",
        f"USER_GROUP_NAME = '{group_name}' AND USER_TYPE = 'rodsgroup' AND META_USER_ATTR_NAME = 'description'",
        genquery.AS_LIST, ctx
    )

    for value, in iter:
        description = value
        break

    return description if description != "." else ""


@api.make()
def api_group_user_is_member(ctx: rule.Context, username: str, group_name: str) -> api.Result:
    """Check if user is member of a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   Name of the user
    :param group_name: Name of the group

    :returns: Boolean indicating if user is member of the group
    """
    return group_user_exists(ctx, group_name, username, True)


def group_user_add(ctx: rule.Context, username: str, group_name: str, role: str = "normal") -> api.Result:
    """Add a user to a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   Name of the user
    :param group_name: Name of the group
    :param role:       Role of the user

    :returns: Dict with API status result
    """
    try:
        co_identifier = sram.get_co_identifier(ctx, group_name)
        user_name, _ = user.from_str(ctx, username)
        # Group is a SRAM CO.
        if co_identifier and not yoda_names.is_email_username(user_name):
            return api.Error('invalid_email', 'User {} cannot be added to group {} because user email is invalid'.format(user_name, group_name))

        role_map = {"viewer": "reader", "member": "normal"}
        normalized_role = role_map.get(role, role)
        if normalized_role not in ["normal", "reader", "manager"]:
            return api.Error("unsupported_role", f"Unsupported role: {role}")

        response = ctx.uuGroupUserAdd(group_name, username, '', '')['arguments']
        status = response[2]
        message = response[3]
        if status == '0':
            put_invite = False
            if co_identifier:
                # Put SRAM invitation if group is a SRAM CO and user is not member yet.
                if not sram.is_user_co_member(ctx, co_identifier, user_name):
                    put_invite = True
            elif not co_identifier and not yoda_names.is_internal_user(user_name):
                # Put SRAM invitation if group is not a SRAM CO, user is external and user is not member yet.
                co_identifier = config.sram_external_users_co
                if not sram.is_user_co_member(ctx, co_identifier, user_name):
                    put_invite = True

            if put_invite:
                sram.put_collaboration_invitation(ctx, group_name, user_name, co_identifier)
                # Mark user as invited.
                msi.sudo_obj_meta_add(ctx, username, "-u", constants.UUORGMETADATAPREFIX + "sram_invited", group_name, "", "")

            if normalized_role != "normal":
                result = group_user_update_role(ctx, username, group_name, normalized_role)
                if not result:
                    return result

            return api.Result.ok(info=("SRAM invitation" if put_invite else None))
        else:
            return api.Error('policy_error', message)
    except Exception:
        log.write(ctx, f'Error occurred when adding {username} to "{group_name}": {format_exc()}')
        return api.Error('error_internal', f'Something went wrong adding {username} to group "{group_name}". Please contact a system administrator')


@api.make()
def api_group_user_add(ctx: rule.Context, username: str, group_name: str, role: str = "normal") -> api.Result:
    """Add a user to a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   Name of the user
    :param group_name: Name of the group
    :param role:       Role of the user

    :returns: Dict with API status result
    """
    return group_user_add(ctx, username, group_name, role)


def group_user_update_role(ctx: rule.Context, username: str, group_name: str, new_role: str) -> api.Result:
    """Update role of a user in a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   Name of the user
    :param group_name: Name of the group
    :param new_role:   New role of the user

    :returns: API status result
    """
    try:
        response = ctx.uuGroupUserChangeRole(group_name, username, new_role, '', '')['arguments']
        status = response[3]
        message = response[4]
        if status == '0':
            return api.Result.ok()
        else:
            return api.Error('policy_error', message)
    except Exception:
        log.write(ctx, f'Error occurred when updating role for {username} in group "{group_name}": {format_exc()}')
        return api.Error('error_internal', f'Something went wrong updating role for {username} in group "{group_name}". Please contact a system administrator')


@api.make()
def api_group_user_update_role(ctx: rule.Context, username: str, group_name: str, new_role: str) -> api.Result:
    """Update role of a user in a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   Name of the user
    :param group_name: Name of the group
    :param new_role:   New role of the user

    :returns: API status result
    """
    return group_user_update_role(ctx, username, group_name, new_role)


def group_remove_user_from_group(ctx: rule.Context, username: str, group_name: str) -> api.Result:
    """Remove a user from a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   Name of the user
    :param group_name: Name of the group

    :returns: API status result
    """
    try:
        response = ctx.uuGroupUserRemove(group_name, username, '', '')['arguments']
        status = response[2]
        message = response[3]
        if status != '0':
            return api.Error('policy_error', message)

        # Remove user from CO if group is a SRAM CO.
        user_name, _ = user.from_str(ctx, username)
        co_identifier = sram.get_co_identifier(ctx, group_name)
        if co_identifier:
            uid = sram.get_co_member_uid(ctx, co_identifier, user_name)
            if uid == '':
                return api.Error('sram_error', 'Something went wrong getting the unique user id for user {} from SRAM. Please contact a system administrator.'.format(user_name))
            elif not sram.delete_collaboration_membership(ctx, co_identifier, uid):
                return api.Error('sram_error', 'Something went wrong removing {} from group "{}" in SRAM'.format(user_name, group_name))
        else:
            if not yoda_names.is_internal_user(user_name) and sram.is_user_marked_invited(ctx, user_name, group_name):
                # Delete pending invitation for this user
                try:
                    sram.delete_pending_invitation(ctx, config.sram_external_users_co, username)
                except Exception:
                    return api.Error('sram_error', f"Something went wrong while deleting the open invitation for user {username}.")
                # Remove invitation metadata.
                msi.sudo_obj_meta_remove(ctx, username, "-u", "", constants.UUORGMETADATAPREFIX + "sram_invited", group_name, "", "")

        return api.Result.ok()
    except Exception:
        log.write(ctx, f'Error occurred when removing {username} from group "{group_name}": {format_exc()}')
        return api.Error('error_internal', f'Something went wrong removing {username} from group "{group_name}". Please contact a system administrator')


@api.make()
def api_group_remove_user_from_group(ctx: rule.Context, username: str, group_name: str) -> api.Result:
    """Remove a user from a group.

    :param ctx:        Combined type of a ctx and rei struct
    :param username:   Name of the user
    :param group_name: Name of the group

    :returns: API status result
    """
    return group_remove_user_from_group(ctx, username, group_name)


@rule.make()
def rule_group_sram_sync(ctx: rule.Context) -> None:
    """Synchronize groups with SRAM.

    :param ctx: Combined type of a ctx and rei struct
    """
    if not user.is_rodsadmin(ctx):
        return

    if not config.enable_sram:
        log.write(ctx, "SRAM needs to be enabled to sync groups")
        return

    log.write(ctx, "Start syncing groups with SRAM")
    groups = get_groups_data(ctx)

    for group in groups:
        group_name = group["name"]
        members = group['members'] + group['read']
        managers = group['managers']
        invited = group['invited']
        description = group.get('description', '')

        co_identifier = sram.get_co_identifier(ctx, group_name)
        sram_co = sram_state(ctx, group, co_identifier)

        if sram_co:
            log.write(ctx, "Sync group {} with SRAM".format(group_name))
            if not bool(co_identifier):
                response_sram = sram.post_collaboration(ctx, group_name, description)

                if "error" in response_sram:
                    message = response_sram['message']
                    log.write(ctx, "Something went wrong creating group {} in SRAM: {}".format(group_name, message))
                    break
                else:
                    co_identifier = response_sram['identifier']
                    avu.associate_to_group(ctx, group_name, "co_identifier", co_identifier)

                if not sram.connect_service_collaboration(ctx, co_identifier):
                    log.write(ctx, "Something went wrong connecting service to group {} in SRAM".format(group_name))
                    break

            log.write(ctx, "Get members of group {} from SRAM".format(group_name))
            co_members = [member['email'] for member in sram.get_co_members(ctx, co_identifier)]

            log.write(ctx, "Sync members of group {} with SRAM".format(group_name))
            for member in members:
                # Validate email.
                if not yoda_names.is_email_username(member):
                    log.write(ctx, "User {} cannot be added to group {} because user email is invalid".format(member, group_name))
                    continue

                # Check if member is invited.
                if member in invited:
                    if member.split('#')[0] in co_members:
                        log.write(ctx, "User {} added to group {}".format(member, group_name))
                        # Remove invitation metadata.
                        msi.sudo_obj_meta_remove(ctx, member, "-u", "", constants.UUORGMETADATAPREFIX + "sram_invited", group_name, "", "")
                    else:
                        log.write(ctx, "User {} already invited to group {}".format(member, group_name))
                        continue

                # Not invited and not yet in the CO.
                if member not in invited and member.split('#')[0] not in co_members:
                    sram.put_collaboration_invitation(ctx, group_name, member.split('#')[0], co_identifier)
                    msi.sudo_obj_meta_add(ctx, member, "-u", constants.UUORGMETADATAPREFIX + "sram_invited", group_name, "", "")
                    log.write(ctx, "User {} invited to group {}".format(member, group_name))
                    continue

                # Member is group manager and in the CO.
                if member in managers and member.split('#')[0] in co_members:
                    uid = sram.get_co_member_uid(ctx, co_identifier, member)
                    if uid == '':
                        log.write(ctx, "Something went wrong getting the SRAM user id for user {} of group {}".format(member, group_name))
                    elif sram.update_collaboration_membership(ctx, co_identifier, uid, "manager"):
                        log.write(ctx, "Updated {} user to manager of group {}".format(member, group_name))
                    else:
                        log.write(ctx, "Something went wrong updating {} user to manager of group {} in SRAM".format(member, group_name))

    log.write(ctx, "Finished syncing groups with SRAM")


@rule.make()
def rule_external_users_sram_sync(ctx: rule.Context) -> None:
    """Synchronize external users with SRAM external users CO.

    :param ctx: Combined type of a ctx and rei struct
    """
    if not user.is_rodsadmin(ctx):
        log.write(ctx, "SRAM sync requires rodsadmin privileges")
        return

    if not config.enable_sram:
        log.write(ctx, "SRAM needs to be enabled to sync external users")
        return

    log.write(ctx, "Starting SRAM external users synchronization")
    try:
        co_members = [member['email'] for member in sram.get_co_members(ctx, config.sram_external_users_co)]
        groups = get_groups_data(ctx)
    except Exception as e:
        log.write(ctx, f"SRAM sync failed during data fetch: {e}")
        return

    for group in groups:
        group_name = group["name"]
        members = group['members'] + group['read'] + group['managers']
        invited = group['invited']
        co_identifier = sram.get_co_identifier(ctx, group_name)
        # Get SRAM CO value from group
        sram_co = sram_state(ctx, group, co_identifier)

        if not bool(co_identifier) and not sram_co:
            log.write(ctx, f"Sync members of group {group_name} with SRAM external users CO")
            for member in members:
                # Check if member has valid email and is an external user.
                username, _ = user.from_str(ctx, member)
                if yoda_names.is_email_username(username):
                    if not yoda_names.is_internal_user(username):
                        # Remove invitation metadata if user is member of the external users CO.
                        if username in co_members and member in invited:
                            log.write(ctx, f"User {username} is member of group {group_name}, removing invitation metadata")
                            if sram.is_user_marked_invited(ctx, username, group_name):
                                msi.sudo_obj_meta_remove(ctx, member, "-u", "", constants.UUORGMETADATAPREFIX + "sram_invited", group_name, "", "")
                        # Put invite and add invitation metadata if user is not member of the external users CO.
                        elif username not in co_members and member not in invited:
                            sram.put_collaboration_invitation(ctx, group_name, username, config.sram_external_users_co)
                            if not sram.is_user_marked_invited(ctx, username, group_name):
                                msi.sudo_obj_meta_add(ctx, member, "-u", constants.UUORGMETADATAPREFIX + "sram_invited", group_name, "", "")
                            log.write(ctx, f"User {username} invited to group {group_name}")
                    else:
                        # Clean up internal user invited metadata
                        if member in invited:
                            log.write(ctx, f"Removing invitation metadata for internal user {username}")
                            if sram.is_user_marked_invited(ctx, username, group_name):
                                msi.sudo_obj_meta_remove(ctx, member, "-u", "", constants.UUORGMETADATAPREFIX + "sram_invited", group_name, "", "")

    log.write(ctx, "Finished syncing external users with SRAM")


def _migrate_sram_to_non_sram(ctx: rule.Context, log_func: Callable, group: dict, co_identifier: str, dry_run: bool) -> None:
    """Migrate SRAM group to non-SRAM."""
    log_func(f"\nMigrating group: {group['name']} to non-SRAM")

    # Get external users CO members from SRAM
    ext_co_members = [member['email'] for member in
                      sram.get_co_members(ctx, config.sram_external_users_co)]

    # Check if external user exists in the group
    members = group['members'] + group['read'] + group['managers']

    for member in members:
        username, _ = user.from_str(ctx, member)
        if yoda_names.is_email_username(username):

            log_func(f"\nChecking if the user {username} is invited to the group {group['name']}")

            is_invited = sram.is_user_marked_invited(ctx, username, group['name'])

            if is_invited:
                if not yoda_names.is_internal_user(username):
                    if username not in ext_co_members:
                        # Delete invitation to SRAM CO
                        try:
                            if not dry_run:
                                sram.delete_pending_invitation(ctx, co_identifier, username)
                            log_func(f"\nSuccessfully deleted pending invitation for external user {username}.")
                        except Exception:
                            log_func(f"\nSomething went wrong while deleting the open invitation for user {username} in SRAM CO {group['name']}.")

                        # Send new invitation to external users CO
                        if not dry_run:
                            sram.put_collaboration_invitation(ctx, group['name'], username, config.sram_external_users_co)
                        log_func(f"\nSuccessfully sent a new invitation to {username} for SRAM external user CO.")

                    elif username in ext_co_members:
                        # Remove invitation metadata if user is member of the external users CO.
                        try:
                            if not dry_run:
                                msi.sudo_obj_meta_remove(ctx, username, "-u", "", constants.UUORGMETADATAPREFIX + "sram_invited", group['name'], "", "")
                            log_func(f"\nSuccessfully removed invitation metadata for user {username}.")
                        except Exception:
                            log_func(f"\nSomething went wrong removing invitation metadata for user {username}.")
                else:
                    # Delete invitation to SRAM CO for internal user.
                    try:
                        if not dry_run:
                            sram.delete_pending_invitation(ctx, co_identifier, username)
                        log_func(f"\nSuccessfully deleted pending invitation for external user {username}.")
                    except Exception:
                        log_func(f"\nSomething went wrong while deleting the open invitation for user {username} in SRAM CO {group['name']}.")

                    # Remove invitation metadata as user is internal user.
                    try:
                        if not dry_run:
                            msi.sudo_obj_meta_remove(ctx, username, "-u", "", constants.UUORGMETADATAPREFIX + "sram_invited", group['name'], "", "")
                        log_func(f"\nSuccessfully removed invitation metadata for user {username}.")
                    except Exception:
                        log_func(f"\nSomething went wrong removing invitation metadata for user {username}.")

    # Delete collaboration in SRAMea
    if not dry_run:
        if co_identifier and not sram.delete_collaboration(ctx, co_identifier):
            log_func(f"\nSomething went wrong deleting group {group['name']} in SRAM.")
            return

    # Delete SRAM CO metadata
    try:
        if not dry_run:
            if 'sram_co' in group:
                msi.sudo_obj_meta_remove(ctx, group['name'], "-u", "", "sram_co", "True", "", "")
            msi.sudo_obj_meta_remove(ctx, group['name'], "-u", "", "co_identifier", co_identifier, "", "")
            msi.sudo_obj_meta_add(ctx, group['name'], "-u", "sram_co", "False", "", "")
        log_func(f"\nSuccessfully removed SRAM related metadata for group {group['name']}.")
    except Exception:
        log_func(f"\nSomething went wrong with deleting SRAM related metadata for group {group['name']}.")


def _migrate_non_sram_to_sram(ctx: rule.Context, log_func: Callable, group: dict, co_identifier: str, dry_run: bool) -> None:
    """Migrate non-SRAM group to SRAM."""
    log_func(f"\nMigrating group: {group['name']} to SRAM")

    # Check if the SRAM CO exists
    co_members = None
    try:
        co_members = sram.get_co_members(ctx, co_identifier)
    except Exception:
        log_func(f"\nSomething went wrong confirming if co_identifier exists in SRAM for {group['name']}")
        return

    if co_identifier and co_members is not None and len(co_members) > 0:
        # Add sram_co metadata to SRAM group
        try:
            if not dry_run:
                if 'sram_co' not in group:
                    msi.sudo_obj_meta_add(ctx, group['name'], "-u", "sram_co", "True", "", "")
                    log_func(f"\nSuccessfully added missing sram_co value to metadata for group {group['name']}.")
        except Exception:
            log_func(f"\nSomething went wrong adding missing SRAM related metadata to the group {group['name']}")
    else:
        log_func(f"\nNo valid SRAM CO found or there are no members in group {group['name']}")


def sram_state(ctx: rule.Context, group: dict, co_identifier: str) -> bool:
    """Check SRAM state of group.

    :param ctx:           Combined type of ctx and rei struct
    :param group:         Group data
    :param co_identifier: Identifier for SRAM Collaborative Organisation

    :returns: Boolean value for sram state
    """
    if 'sram_co' not in group and bool(co_identifier):
        return True
    elif 'sram_co' not in group and not bool(co_identifier):
        return False
    else:
        return group['sram_co'] == 'True'


@rule.make(inputs=[0, 1, 2, 3])
def rule_sram_migration(ctx: rule.Context, log_file: bool, dry_run: bool, target_group_type: str, group_name: str) -> None:
    """Migrate existing groups to SRAM or non-SRAM group.

    :param ctx:               Combined type of a ctx and rei struct
    :param log_file:          If True, the log file will be generated at /var/lib/irods/log/sram-migration.log
    :param dry_run:           If True, the migration will run all the steps without making the changes
    :param target_group_type: Convert group to either 'SRAM' or 'non-SRAM' group
    :param group_name:        Name of the group to be migrated
    """
    if not user.is_rodsadmin(ctx):
        log.write(ctx, "SRAM migration requires rodsadmin privileges")
        return

    if not config.enable_sram:
        log.write(ctx, "SRAM needs to be enabled to migrate existing group")
        return

    if not config.sram_external_users_co:
        log.write(ctx, "SRAM external user CO needs to be configured for migration")
        return

    def _log(message: str) -> None:
        """Write to log file if writer is available."""
        if writer:
            writer.write(message + "\n")

    # Save to log file if log_file == True.
    writer = None
    if log_file:
        log_loc = f"/var/lib/irods/log/sram-migration-{datetime.now().strftime('%Y-%m-%d')}.log"
        writer = open(log_loc, "a")  # noqa: SIM115

    try:
        if dry_run:
            _log("\n..................DRY RUN MODE...................")
        else:
            _log("\n....................LIVE MODE.....................")
        _log("\nGetting group data and SRAM related metadata ...")

        # Get group data.
        group = get_group_data(ctx, group_name)
        group['name'] = group_name  # Ensure name is available

        # Get SRAM related metadata.
        co_identifier = sram.get_co_identifier(ctx, group_name)

        # Determine SRAM state.
        sram_co = sram_state(ctx, group, co_identifier)

        # Route to appropriate migration.
        if target_group_type.lower() == 'non-sram':
            if sram_co and bool(co_identifier):
                _migrate_sram_to_non_sram(ctx, _log, group, co_identifier, dry_run)
            elif not sram_co and not bool(co_identifier):
                if 'sram_co' not in group:
                    msi.sudo_obj_meta_add(ctx, group['name'], "-u", "sram_co", "False", "", "")
                log.write(ctx, f"Group {group_name} is already a non-SRAM group. Skipping...")
                _log(f"\nGroup {group_name} is already a non-SRAM group. Skipping...")
            else:
                log.write(ctx, f"Something went wrong in converting group {group_name} to non-SRAM group. Skipping...")
                _log(f"\nSomething went wrong in converting group {group_name} to non-SRAM group. Skipping...")
        else:
            if sram_co and bool(co_identifier):
                _migrate_non_sram_to_sram(ctx, _log, group, co_identifier, dry_run)
                log.write(ctx, f"Group {group_name} is already a SRAM group. Skipping...")
                _log(f"\nGroup {group_name} is already a SRAM group. Skipping...")
            else:
                log.write(ctx, f"Something went wrong in converting group {group_name} to SRAM group. Skipping...")
                _log(f"\nSomething went wrong in converting group {group_name} to SRAM group. Skipping...")
    finally:
        if writer:
            writer.close()
