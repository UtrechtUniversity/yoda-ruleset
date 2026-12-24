"""Functions to reserve a DOI for a future publication."""
from __future__ import annotations

__copyright__ = 'Copyright (c) 2027, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import genquery
from tstrings import t

import datacite
import publication
import vault
from publication_utils import generate_preliminary_doi
from util import *

__all__ = ['api_vault_reserve_doi',
           'api_vault_get_reserved_dois']


@api.make()
def api_vault_reserve_doi(ctx: rule.Context) -> api.Result:
    """Reserve a version DOI on the user's account. Later, it can be used while submitting for publication.

    The DOI is created at DataCite as a draft DOI, so no other users can take it in the meantime.
    A draft DOI does not resolve until the data package is published.

    :param ctx: Combined type of a callback and rei struct

    :returns: The reserved DOI
    """
    from requests.exceptions import RequestException

    # Fills in a dict from the AVUs
    publication_config = publication.get_publication_config(ctx)

    # Guard for missing keys for the look-up list
    required_keys = ["dataCitePrefix", "yodaPrefix", "randomIdLength"]
    if any(key not in publication_config for key in required_keys):
        return api.Error('config_missing', 'Could not read the publication configuration.')

    # Guard for the maximum number of reserved DOIs that are not used.
    reservations = [a.v for a in avu.of_user(ctx, user.name(ctx)) if a.a.startswith(constants.DOI_RESERVATION_PREFIX)]
    not_used = [doi for doi in reservations if get_reservation_status(ctx, doi)[0] != "used"]
    if len(not_used) >= constants.DOI_RESERVATION_LIMIT:
        return api.Error('reservation_limit', 'You have reached the maximum number of reserved DOIs. No DOI has been reserved.')

    # Reserve a draft DOI
    reservation = create_draft_doi(ctx, publication_config)
    if reservation is None:
        return api.Error('datacite_error', 'DataCite is not reachable for now. No DOI is reserved, please try again later.')

    attribute = f"{constants.DOI_RESERVATION_PREFIX}{reservation['randomId']}"
    response = ctx.uuUserModify(user.full_name(ctx), attribute, reservation["versionDOI"], '', '')['arguments']

    # In case of an error in uuUserModify, the draft DOI is deleted from DataCite.
    message = response[4]
    if message != '':
        try:
            datacite.draft_doi_delete(reservation["versionDOI"], timeout=constants.DATACITE_PORTAL_TIMEOUT)
        except RequestException:
            log.write(ctx, f"api_vault_reserve_doi: could not delete draft DOI <{reservation['versionDOI']}> at DataCite.")
        return api.Error('policy_error', message)

    # Return the reserved DOI
    return reservation["versionDOI"]


def create_draft_doi(ctx: rule.Context, publication_config: dict) -> dict | None:
    """Create a random version DOI at DataCite as a draft.

    DataCite refuses a DOI that already exists (HTTP 422), hence a created draft DOI is unique
    and cannot be used by others. If the request is refused, try another random ID.

    :param ctx:                Combined type of a callback and rei struct
    :param publication_config: Dict with publication configuration

    :returns: Dict with randomId and versionDOI, or None if DataCite created no draft
    """
    from requests.exceptions import RequestException

    for _attempt in range(constants.DOI_RESERVATION_ATTEMPTS):
        reservation: dict = {}
        generate_preliminary_doi(publication_config, reservation)

        payload = {"data": {"type": "dois", "attributes": {"doi": reservation["versionDOI"]}}}
        try:
            response = datacite.metadata_post(jsonutil.dump(payload), timeout=constants.DATACITE_PORTAL_TIMEOUT)
        except RequestException as e:
            # Timeout: DataCite may be down.
            log.write(ctx, f"create_draft_doi: DataCite not reachable: {e}")
            return None

        if response.status_code == 201:
            return reservation
        if response.status_code != 422:
            log.write(ctx, f"create_draft_doi: HTTP code {response.status_code} received from DataCite.")
            return None

    log.write(ctx, f"create_draft_doi: {constants.DOI_RESERVATION_ATTEMPTS} DOIs are all taken.")
    return None


@api.make()
def api_vault_get_reserved_dois(ctx: rule.Context) -> api.Result:
    """Get the DOIs reserved on the user's account, and if each one is used or not.

    :param ctx: Combined type of a callback and rei struct

    :returns: Dict with the maximum number of reservations and the list of them
    """
    reservations = []
    for item in avu.of_user(ctx, user.name(ctx)):
        if not item.a.startswith(constants.DOI_RESERVATION_PREFIX):
            continue
        status, package = get_reservation_status(ctx, item.v)
        reservations.append({"doi": item.v, "status": status, "package": package})

    return {"max": constants.DOI_RESERVATION_LIMIT, "reservations": reservations}


def get_reservation_status(ctx: rule.Context, doi: str) -> tuple[str, str]:
    """Find if a reserved DOI is used, from the metadata of the vault packages.

    :param ctx: Combined type of a callback and rei struct
    :param doi: Reserved DOI

    :returns: Tuple of status ("attached", "used" or "open") and the vault package path, or "" when open
    """
    waiting = [constants.vault_package_state.SUBMITTED_FOR_PUBLICATION,
               constants.vault_package_state.APPROVED_FOR_PUBLICATION]

    # A package which is submitted with this DOI, but not published.
    iter = genquery.row_iterator("COLL_NAME",
                                 t("META_COLL_ATTR_NAME = 'org_publication_reservedDOI' AND META_COLL_ATTR_VALUE = '{doi}'"),
                                 genquery.AS_LIST, ctx)
    for row in iter:
        if vault.get_coll_vault_status(ctx, row[0]) in waiting:
            return "attached", row[0]

    # A package which is published with this DOI.
    iter = genquery.row_iterator("COLL_NAME",
                                 t("META_COLL_ATTR_NAME = 'org_publication_versionDOI' AND META_COLL_ATTR_VALUE = '{doi}'"),
                                 genquery.AS_LIST, ctx)
    for row in iter:
        return "used", row[0]

    return "open", ""
