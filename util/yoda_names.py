"""This class contains utility functions that process names of Yoda entities (e.g. category names, user names, etc.)"""

__copyright__ = 'Copyright (c) 2019-2026, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import re
from datetime import datetime
from typing import List

from config import config


def is_valid_category(name: str) -> bool:
    """Is this name a valid category name?

    :param name: name of the category

    :returns: boolean value that indicates whether this name is a valid category name
    """
    return (
        re.search(r"^[a-z0-9\-]+$", name) is not None
        and not name.startswith("-")
        and not name.endswith("-")
        and len(name) < 2700
    )


def is_valid_subcategory(name: str) -> bool:
    """Is this name a valid subcategory name?

    :param name: name of the subcategory

    :returns: boolean value that indicates whether this name is a valid subcategory name
    """
    return (
        re.search(r"^[A-Za-z0-9 ,._()-]+$", name) is not None
        and len(name) < 2700
    )


def is_valid_group_description(description: str) -> bool:
    """Is this a valid group description?

    Group descriptions may be empty, may only contain letters, numbers, spaces,
    commas, periods, parentheses, underscores and hyphens, and may be at most
    2700 characters long. This must be the same as the group description check
    in the group manager of the portal.

    :param description: description of the group

    :returns: boolean value that indicates whether this is a valid group description
    """
    # Use fullmatch: with re.search, "$" also matches before a trailing newline.
    return (
        len(description) <= 2700
        and re.fullmatch(r"[A-Za-z0-9,.()_ -]*", description) is not None
    )


def is_valid_groupname(name: str) -> bool:
    """Is this name a valid group name

    :param name: name of the group

    :returns: boolean value that indicates whether this name is a valid group name
    """
    return (
        re.search(r"^[a-z0-9\-]+$", name) is not None
        and not name.startswith("-")
        and not name.endswith("-")
        and len(name) < 64
    )


def is_email_username(name: str) -> bool:
    """Is this name a valid email username?

    :param name: name of the user

    :returns: boolean value that indicates whether this name is a valid email username
    """
    return re.search(r'@.*[^\.]+\.[^\.]+$', name) is not None


def is_internal_user(username: str) -> bool:
    """Determines if a username refers to an internal user (a user in one of the internal domains)

    :param username: name of the user

    :returns: boolean value that indicates whether this username refers to an internal user
    """
    return _is_internal_user(username, config.external_users_domain_filter)


def _is_internal_user(username: str, external_domain_filter: List) -> bool:
    if '@' not in username:
        return True

    for domain in external_domain_filter:
        if domain == "*":
            return True
        elif domain.startswith("*."):
            if username.endswith(domain[1:]) or username.endswith("@" + domain[2:]):
                return True
        else:
            if username.endswith("@" + domain):
                return True

    return False


def is_valid_expiration_date(expiration_date: str) -> bool:
    """Validation of expiration date.

    :param expiration_date: String containing date that has to be validated

    :returns: Indication whether expiration date is an accepted value
    """
    # Copied from rule_group_expiration_date_validate
    if expiration_date in ["", "."]:
        return True

    try:
        if expiration_date != datetime.strptime(expiration_date, "%Y-%m-%d").strftime('%Y-%m-%d'):
            raise ValueError

        # Expiration date should be in the future
        if expiration_date <= datetime.now().strftime('%Y-%m-%d'):
            raise ValueError
        return True
    except ValueError:
        return False


def is_valid_schema_id(schema_id: str) -> bool:
    """Is this schema at least a correctly formatted schema-id?"""
    if schema_id == "":
        return True
    return re.search(r"^[a-zA-Z0-9\-]+\-[0-9]+$", schema_id) is not None


def is_valid_resource_name(name: str) -> bool:
    """Check whether a string is a valid iRODS resource name.

    This uses the same rules as the iRODS server applies when a resource is created
    (validate_resource_name in the iRODS database plugin): the name is 1 to 63
    characters long, starts and ends with a word character ([A-Za-z0-9_]) and may
    contain non-consecutive dashes. It does not check whether the resource exists.

    :param name: String to validate as resource name

    :returns: Boolean indicating whether the string is a valid resource name
    """
    return re.fullmatch(r'(?=.{1,63}\Z)\w+(?:-\w+)*', name, flags=re.ASCII) is not None
