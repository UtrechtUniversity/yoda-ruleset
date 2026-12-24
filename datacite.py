"""Functions for communicating with DataCite and some utilities."""
from __future__ import annotations

__copyright__ = 'Copyright (c) 2019-2026, Utrecht University'
__license__ = 'GPLv3, see LICENSE'

import random
import string
from typing import TYPE_CHECKING

from util import *

if TYPE_CHECKING:
    import requests


def metadata_post(payload: str, timeout: int = 30) -> requests.Response:
    """Register DOI metadata with DataCite."""
    import requests
    url = f"{config.datacite_rest_api_url}/dois"
    auth = (config.datacite_username, config.datacite_password)
    headers = {'Content-Type': 'application/json', 'charset': 'UTF-8'}

    response = requests.post(url,
                             auth=auth,
                             data=payload.encode(),
                             headers=headers,
                             timeout=timeout,
                             verify=config.datacite_tls_verify)

    return response


def metadata_put(doi: str, payload: str) -> requests.Response:
    """Update metadata with DataCite."""
    import requests
    url = f"{config.datacite_rest_api_url}/dois/{doi}"
    auth = (config.datacite_username, config.datacite_password)
    headers = {'Content-Type': 'application/json', 'charset': 'UTF-8'}

    response = requests.put(url,
                            auth=auth,
                            data=payload.encode(),
                            headers=headers,
                            timeout=30,
                            verify=config.datacite_tls_verify)

    return response


def metadata_get(doi: str, timeout: int = 30) -> requests.Response:
    """Check with DataCite if DOI is available."""
    import requests
    url = f"{config.datacite_rest_api_url}/dois/{doi}"
    auth = (config.datacite_username, config.datacite_password)
    headers = {'Content-Type': 'application/json', 'charset': 'UTF-8'}

    response = requests.get(url,
                            auth=auth,
                            headers=headers,
                            timeout=timeout,
                            verify=config.datacite_tls_verify)

    return response


def draft_doi_delete(doi: str, timeout: int = 30) -> requests.Response:
    """Delete a draft DOI at DataCite. DataCite only allows deletion for a draft DOI."""
    import requests
    url = f"{config.datacite_rest_api_url}/dois/{doi}"
    auth = (config.datacite_username, config.datacite_password)

    response = requests.delete(url,
                               auth=auth,
                               timeout=timeout,
                               verify=config.datacite_tls_verify)

    return response


def is_draft(response: requests.Response) -> bool:
    """Check whether a DataCite GET response indicates a DOI is a draft or not.

    :param response: Response of a GET request

    :returns: True if the DOI is a draft DOI in DataCite
    """
    if response.status_code != 200:
        return False
    return response.json()["data"]["attributes"]["state"] == "draft"


def generate_random_id(length: int) -> str:
    """Generate random ID for DOI."""
    characters = string.ascii_uppercase + string.digits
    return ''.join(random.choice(characters) for x in range(int(length)))


def get_errors(response: dict) -> str:
    """Get errors from DataCite response"""
    error_msg = ''

    if 'errors' in response:
        errors = response['errors']
        for error in errors:
            if 'source' in error:
                error_msg += "DataCite error from attribute \"" + error['source'] + "\": \"" + error['title'] + "\". "
            else:
                error_msg += "DataCite error: \"" + error['title'] + "\". "

    return error_msg
