"""Functions to reserve a DOI for a future publication."""
from __future__ import annotations

__copyright__ = 'Copyright (c) 2027, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import datacite
import publication
from publication_utils import generate_preliminary_doi
from util import *

__all__ = ['api_vault_reserve_doi']


@api.make()
def api_vault_reserve_doi(ctx: rule.Context) -> api.Result:
    """Reserve a version DOI on the user's account. Later, it can be used while submitting for publication.

    The DOI is created at DataCite as a draft DOI, so no other users can take it in the meantime.
    A draft DOI does not resolve until the data package is published.

    :param ctx: Combined type of a callback and rei struct

    :returns: The reserved DOI
    """
    # Fills in a dict from the AVUs
    publication_config = publication.get_publication_config(ctx)

    # Guard for missing keys for the look-up list
    required_keys = ["dataCitePrefix", "yodaPrefix", "randomIdLength"]
    if any(key not in publication_config for key in required_keys):
        return api.Error('config_missing', 'Could not read the publication configuration.')

    # Reserve a draft DOI
    reservation = create_draft_doi(ctx, publication_config)
    if reservation is None:
        return api.Error('datacite_error', 'Could not reserve a DOI at DataCite, please try again later.')

    attribute = f"{constants.DOI_RESERVATION_PREFIX}{reservation['randomId']}"
    response = ctx.uuUserModify(user.full_name(ctx), attribute, reservation["versionDOI"], '', '')['arguments']

    # In case of an error in uuUserModify, the draft DOI is deleted from DataCite.
    message = response[4]
    if message != '':
        datacite.draft_doi_delete(reservation["versionDOI"])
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
    for _attempt in range(constants.DOI_RESERVATION_ATTEMPTS):
        reservation: dict = {}
        generate_preliminary_doi(publication_config, reservation)

        payload = {"data": {"type": "dois", "attributes": {"doi": reservation["versionDOI"]}}}
        response = datacite.metadata_post(jsonutil.dump(payload))

        if response.status_code == 201:
            return reservation
        if response.status_code != 422:
            log.write(ctx, f"create_draft_doi: HTTP code {response.status_code} received from DataCite.")
            return None

    log.write(ctx, f"create_draft_doi: {constants.DOI_RESERVATION_ATTEMPTS} DOIs are all taken.")
    return None
