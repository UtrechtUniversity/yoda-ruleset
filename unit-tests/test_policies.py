"""Unit tests for the policies"""

__copyright__ = 'Copyright (c) 2023-2026, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

sys.path.append('..')

# The 'user' module (imported by policies_utils) depends on iRODS-provided
# modules that are not available when running the unit tests. Stub them out
# before importing policies_utils so it can be imported here.
for _irods_module in ('genquery', 'session_vars', 'irods_types'):
    sys.modules.setdefault(_irods_module, MagicMock())

from policies_utils import *   # noqa: E402
from policies_utils import _is_safe_genquery_inp   # noqa: E402 # Internal function, so import separately
from util import config  # noqa: E402


resc_config = config.Config(resource_primary=["irodsResc"],
                            resource_vault=["irodsResc"],
                            resource_replica=["irodsRescRepl"],
                            resource_trigger_pol=["triggerResc"],
                            resource_repl_exempt=["exemptResc"])


class PoliciesTest(TestCase):

    def test_is_safe_genquery_inp(self):
        # Queries that do not pose any problems
        # select D_DATA_ID where DATA_NAME = 'rods' and COLL_NAME = '/tempZone/home'
        selectInp = {401: 1}
        sqlCondInp = [403, 501]
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select D_CREATE_TIME, D_MODIFY_TIME, DATA_MODE, D_RESC_ID, D_DATA_ID, DATA_SIZE, D_OWNER_NAME, D_OWNER_ZONE, D_REPL_STATUS, D_DATA_CHECKSUM where COLL_NAME ='/tempZone/home' and DATA_NAME ='rods'
        selectInp = {419: 1, 420: 1, 421: 1, 423: 1, 401: 1, 407: 1, 411: 1, 412: 1, 413: 1, 415: 1}
        sqlCondInp = [501, 403]
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select COLL_INFO2, COLL_ID, COLL_NAME, COLL_OWNER_NAME, COLL_OWNER_ZONE, COLL_CREATE_TIME, COLL_MODIFY_TIME, COLL_TYPE, COLL_INFO1 where COLL_NAME ='/tempZone/home/rods'
        selectInp = {512: 1, 500: 1, 501: 1, 503: 1, 504: 1, 508: 1, 509: 1, 510: 1, 511: 1}
        sqlCondInp = [501]
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select D_CREATE_TIME, D_MODIFY_TIME, DATA_MODE, D_DATA_ID, DATA_NAME, COLL_NAME, DATA_SIZE where COLL_NAME  = '/tempZone/home/rods'
        selectInp = {419: 1, 420: 1, 421: 1, 401: 1, 403: 1, 501: 1, 407: 1}
        sqlCondInp = [501]
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select ZONE_CONNECTION, ZONE_COMMENT, ZONE_NAME, ZONE_TYPE where
        selectInp = {104: 1, 105: 1, 102: 1, 103: 1}
        sqlCondInp = []
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select META_COLL_ATTR_VALUE where COLL_NAME = '/a/b/c'
        selectInp = {611: 1}
        sqlCondInp = [501]
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select META_COLL_ATTR_VALUE, COLL_NAME where
        selectInp = {611: 1, 501: 1}
        sqlCondInp = []
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select META_DATA_ATTR_VALUE, DATA_NAME where
        selectInp = {601: 1, 403: 1}
        sqlCondInp = []
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select META_RESC_ATTR_VALUE, RESC_NAME where
        selectInp = {631: 1, 302: 1}
        sqlCondInp = []
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select META_USER_ATTR_VALUE, USER_NAME where
        selectInp = {641: 1, 202: 1}
        sqlCondInp = []
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select META_DATA_ATTR_VALUE where DATA_NAME = 'test.dat'
        selectInp = {601: 1}
        sqlCondInp = [403]
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # select META_DATA_ATTR_VALUE, COLL_NAME where
        selectInp = {601: 1, 501: 1}
        sqlCondInp = []
        self.assertTrue(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # Query for collection metadata without collection column selected or collection condition
        # select META_COLL_ATTR_VALUE where
        selectInp = {611: 1}
        sqlCondInp = []
        self.assertFalse(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # Query for data object metadata without dataobject column selected or data object condition
        # select META_DATA_ATTR_VALUE where
        selectInp = {601: 1}
        sqlCondInp = []
        self.assertFalse(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # Query for resource metadata without any other column selected or condition
        # select META_RESC_ATTR_VALUE where
        selectInp = {631: 1}
        sqlCondInp = []
        self.assertFalse(_is_safe_genquery_inp(selectInp, sqlCondInp))

        # Query for user metadata without any other column selected or condition
        selectInp = {641: 1}
        sqlCondInp = []
        self.assertFalse(_is_safe_genquery_inp(selectInp, sqlCondInp))

    def test_should_transition_submitted_to_accepted_immediately(self):
        self.assertTrue(should_transition_submitted_to_accepted_immediately("/tempZone/home/research-foo/datapackage", []))
        self.assertFalse(should_transition_submitted_to_accepted_immediately("/tempZone/home/research-foo/datapackage", [("datamanager", "tempZone")]))
        self.assertTrue(should_transition_submitted_to_accepted_immediately("/tempZone/home/deposit-foo/datapackage", []))
        self.assertTrue(should_transition_submitted_to_accepted_immediately("/tempZone/home/deposit-foo/datapackage", [("any", "any")]))
        self.assertFalse(should_transition_submitted_to_accepted_immediately("/tempZone/home/not-deposit-or-research/datapackage", []))
        self.assertFalse(should_transition_submitted_to_accepted_immediately("/tempZone/home/not-deposit-or-research/datapackage", [("any", "any")]))

    def test_should_resource_trigger_policies(self):
        self.assertTrue(should_resource_trigger_policies(resc_config, "irodsResc"))
        self.assertTrue(should_resource_trigger_policies(resc_config, "triggerResc"))
        self.assertFalse(should_resource_trigger_policies(resc_config, "exemptResc"))
        self.assertFalse(should_resource_trigger_policies(resc_config, "randomResc"))

    def test_should_resource_be_replication_exempt(self):
        self.assertFalse(should_resource_be_replication_exempt(resc_config, "irodsResc"))
        self.assertFalse(should_resource_be_replication_exempt(resc_config, "triggerResc"))
        self.assertTrue(should_resource_be_replication_exempt(resc_config, "exemptResc"))
        self.assertFalse(should_resource_be_replication_exempt(resc_config, "randomResc"))

    def test_format_client_description(self):
        self.assertEqual(format_client_description("foo"), "client: foo")
        # Strip trailing semicolons
        self.assertEqual(format_client_description("foo;"), "client: foo")
        # Filter client name if it has weird characters like newlines
        self.assertEqual(format_client_description("foo\nbar"), "client: <filtered>")

    @patch("policies_utils.config")
    def test_check_anonymous_access_allowed(self, mock_config):
        # ctx is not used by the function, so a dummy value suffices.
        ctx = MagicMock()

        # Localhost is always allowed, even when no remote addresses are configured.
        mock_config.remote_anonymous_access = []
        self.assertTrue(check_anonymous_access_allowed(ctx, "127.0.0.1"))

        # A non-local address is only allowed when it is in the configured permit list.
        mock_config.remote_anonymous_access = ["1.2.3.4", "1.2.3.5"]
        self.assertTrue(check_anonymous_access_allowed(ctx, "1.2.3.4"))
        self.assertTrue(check_anonymous_access_allowed(ctx, "1.2.3.5"))
        # Localhost remains allowed alongside configured remote addresses.
        self.assertTrue(check_anonymous_access_allowed(ctx, "127.0.0.1"))
        # Addresses not in the permit list are rejected.
        self.assertFalse(check_anonymous_access_allowed(ctx, "1.2.3.6"))
        self.assertFalse(check_anonymous_access_allowed(ctx, "8.8.8.8"))

    @patch("policies_utils.user")
    @patch("policies_utils.config")
    def test_check_max_connections_exceeded(self, mock_config, mock_user):
        ctx = MagicMock()

        # When the check is disabled, the number of connections is never exceeded,
        # regardless of the observed number of connections.
        mock_config.user_max_connections_enabled = False
        mock_config.user_max_connections_number = 4
        mock_user.name.return_value = "researcher"
        mock_user.number_of_connections.return_value = 100
        self.assertFalse(check_max_connections_exceeded(ctx))

        # The check does not apply to the 'anonymous' and 'rods' users.
        mock_config.user_max_connections_enabled = True
        mock_user.number_of_connections.return_value = 100
        for exempt_user in ("anonymous", "rods"):
            mock_user.name.return_value = exempt_user
            self.assertFalse(check_max_connections_exceeded(ctx))

        # For a regular user, the limit is exceeded only when the observed number
        # of connections is strictly greater than the configured maximum.
        mock_user.name.return_value = "researcher"
        mock_user.number_of_connections.return_value = 5
        self.assertTrue(check_max_connections_exceeded(ctx))

        # The configured maximum itself is still allowed (boundary case).
        mock_user.number_of_connections.return_value = 4
        self.assertFalse(check_max_connections_exceeded(ctx))

        mock_user.number_of_connections.return_value = 3
        self.assertFalse(check_max_connections_exceeded(ctx))

    @patch("policies_utils.check_max_connections_exceeded")
    @patch("policies_utils.config")
    def test_get_session_refusal_reason(self, mock_config, mock_max_connections_exceeded):
        ctx = MagicMock()
        mock_config.remote_anonymous_access = ["1.2.3.4"]
        mock_max_connections_exceeded.return_value = False

        def session_map(proxy_user, client_user, address):
            return {"proxy_user": {"user_name": proxy_user, "irods_zone": "tempZone"},
                    "client_user": {"user_name": client_user, "irods_zone": "tempZone"},
                    "connection": {"client_address": address}}

        # Anonymous user from permitted addresses
        self.assertIsNone(get_session_refusal_reason(ctx, session_map("anonymous", "anonymous", "127.0.0.1")))
        self.assertIsNone(get_session_refusal_reason(ctx, session_map("anonymous", "anonymous", "1.2.3.4")))

        # Anonymous user from an address that is not permitted
        self.assertIsNotNone(get_session_refusal_reason(ctx, session_map("anonymous", "anonymous", "1.2.3.5")))

        # Anonymous proxy user with a different client user from an address that is not permitted
        self.assertIsNotNone(get_session_refusal_reason(ctx, session_map("anonymous", "researcher", "1.2.3.5")))

        # Rodsadmin acting on behalf of the anonymous user (server-to-server connection)
        self.assertIsNone(get_session_refusal_reason(ctx, session_map("rods", "anonymous", "1.2.3.5")))

        # Regular user from any address
        self.assertIsNone(get_session_refusal_reason(ctx, session_map("researcher", "researcher", "1.2.3.5")))

        # Regular user that exceeds the maximum number of connections
        mock_max_connections_exceeded.return_value = True
        self.assertIsNotNone(get_session_refusal_reason(ctx, session_map("researcher", "researcher", "1.2.3.5")))

    def test_is_forwarded_pam_auth_request(self):
        # Auth request from admin with pam_password scheme
        self.assertTrue(is_forwarded_pam_auth_request(
            {"authentication_info": {"privilege_level": 5}},
            'pam_password',
            'auth_agent_auth_request',
        ))

        # Not from admin
        self.assertFalse(is_forwarded_pam_auth_request(
            {"authentication_info": {"privilege_level": 1}},
            'pam_password',
            'auth_agent_auth_request',
        ))

        # Not pam_password authentication
        self.assertFalse(is_forwarded_pam_auth_request(
            {"authentication_info": {"privilege_level": 5}},
            'native',
            'auth_agent_auth_request',
        ))

        # Not an authentication request
        self.assertFalse(is_forwarded_pam_auth_request(
            {"authentication_info": {"privilege_level": 5}},
            'pam_password',
            'auth_agent_auth_response',
        ))

    def test_is_privileged_proxy_user(self):
        def proxy(level):
            return {'user_name': 'x', 'irods_zone': 'tempZone',
                    'authentication_info': {'privilege_level': level}}
        self.assertTrue(is_privileged_proxy_user(proxy(5)))
        self.assertTrue(is_privileged_proxy_user(proxy('5')))
        self.assertFalse(is_privileged_proxy_user(proxy(4)))  # Privileged remote user
        self.assertFalse(is_privileged_proxy_user(proxy(3)))  # Local user
        self.assertFalse(is_privileged_proxy_user(proxy(0)))
        self.assertFalse(is_privileged_proxy_user(proxy(None)))
        self.assertFalse(is_privileged_proxy_user(proxy('rodsadmin')))
        self.assertFalse(is_privileged_proxy_user({}))
        self.assertFalse(is_privileged_proxy_user({'authentication_info': {}}))

    def test_get_metadata_policy_category(self):
        cat = MetadataPolicyCategory

        # Entities other than collections and data objects are not restricted.
        self.assertEqual(get_metadata_policy_category("-u", "researcher", "org_status", ""), cat.UNRESTRICTED)
        self.assertEqual(get_metadata_policy_category("-R", "irodsResc", "org_vault_status", ""), cat.UNRESTRICTED)

        # Folder status.
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/research-a/x", "org_status", ""), cat.FOLDER_STATUS)
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/research-a", "org_status", ""), cat.FOLDER_STATUS)
        self.assertEqual(get_metadata_policy_category("-d", "/tempZone/home/research-a/x/y.txt", "org_status", ""), cat.FOLDER_STATUS)
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/deposit-a/x", "org_status", "u"), cat.FOLDER_STATUS)
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/vault-a/x", "org_status", ""), cat.UNRESTRICTED)

        # Scheduling metadata.
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/research-a/x", "org_revision_scheduled", ""), cat.SCHEDULED_ORG_METADATA)
        self.assertEqual(get_metadata_policy_category("-d", "/tempZone/home/deposit-a/x.txt", "org_replication_scheduled", ""), cat.SCHEDULED_ORG_METADATA)
        self.assertEqual(get_metadata_policy_category("-d", "/tempZone/home/vault-a/x.txt", "org_replication_scheduled", ""), cat.UNRESTRICTED)

        # Vault status.
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/vault-a/x", "org_vault_status", ""), cat.VAULT_STATUS)
        self.assertEqual(get_metadata_policy_category("-d", "/tempZone/home/vault-a/x/y.txt", "org_vault_status", ""), cat.VAULT_STATUS)
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/research-a/x", "org_vault_status", ""), cat.UNRESTRICTED)

        # Research user metadata (only collections in research space).
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/research-a/x", "title", "usr_0_s"), cat.RESEARCH_USER_METADATA)
        self.assertEqual(get_metadata_policy_category("-d", "/tempZone/home/research-a/x.txt", "title", "usr_0_s"), cat.UNRESTRICTED)
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/deposit-a/x", "title", "usr_0_s"), cat.UNRESTRICTED)
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/research-a/x", "title", "usr"), cat.UNRESTRICTED)
        # Folder status takes precedence over research user metadata.
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/research-a/x", "org_status", "usr_0_s"), cat.FOLDER_STATUS)

        # Data request status.
        self.assertEqual(get_metadata_policy_category("-d", "/tempZone/home/datarequests-research/1/datarequest.json", "status", ""), cat.DATAREQUEST_STATUS)
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/datarequests-research/1", "status", ""), cat.DATAREQUEST_STATUS)
        self.assertEqual(get_metadata_policy_category("-d", "/tempZone/home/research-a/x.txt", "status", ""), cat.UNRESTRICTED)

        # Other metadata.
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/research-a/x", "foo", "bar"), cat.UNRESTRICTED)
        self.assertEqual(get_metadata_policy_category("-C", "/tempZone/home/rods", "org_status", ""), cat.UNRESTRICTED)

    def test_get_folder_status_modification_error(self):
        self.assertIsNone(get_folder_status_modification_error("set", ""))
        self.assertIsNone(get_folder_status_modification_error("rm", ""))
        self.assertIsNone(get_folder_status_modification_error("rmw", ""))
        self.assertEqual(get_folder_status_modification_error("set", "u"), 'Invalid status attribute')
        self.assertEqual(get_folder_status_modification_error("add", "u"), 'Invalid status attribute')
        self.assertIsNotNone(get_folder_status_modification_error("add", ""))
        self.assertIsNotNone(get_folder_status_modification_error("mod", ""))

    def test_get_folder_status_removal_error(self):
        # Operations other than removals are not checked here.
        self.assertIsNone(get_folder_status_removal_error("set", "LOCKED", "SUBMITTED"))
        self.assertIsNone(get_folder_status_removal_error("add", "LOCKED", ""))
        # Removing the current status is allowed.
        self.assertIsNone(get_folder_status_removal_error("rm", "SUBMITTED", "SUBMITTED"))
        self.assertIsNone(get_folder_status_removal_error("rmw", "SUBMITTED", "SUBMITTED"))
        self.assertIsNone(get_folder_status_removal_error("rmw", "SUB%", "SUBMITTED"))
        self.assertIsNone(get_folder_status_removal_error("rmw", "%", "LOCKED"))
        # Removing a status value that the folder does not have is not allowed (e.g. a bogus
        # value used to unlock a submitted folder without changing its status).
        self.assertIsNotNone(get_folder_status_removal_error("rm", "bogus", "SUBMITTED"))
        self.assertIsNotNone(get_folder_status_removal_error("rm", "LOCKED", "SUBMITTED"))
        self.assertIsNotNone(get_folder_status_removal_error("rm", "submitted", "SUBMITTED"))
        self.assertIsNotNone(get_folder_status_removal_error("rmw", "LOCK%", "SUBMITTED"))
        # Nothing to remove if the folder has no status.
        self.assertIsNotNone(get_folder_status_removal_error("rm", "", ""))
        self.assertIsNotNone(get_folder_status_removal_error("rm", "LOCKED", ""))
        self.assertIsNotNone(get_folder_status_removal_error("rmw", "%", ""))

    def test_is_valid_scheduling_balance_id(self):
        self.assertTrue(is_valid_scheduling_balance_id("1"))
        self.assertTrue(is_valid_scheduling_balance_id("32"))
        self.assertTrue(is_valid_scheduling_balance_id("64"))
        self.assertTrue(is_valid_scheduling_balance_id("01"))
        self.assertFalse(is_valid_scheduling_balance_id("0"))
        self.assertFalse(is_valid_scheduling_balance_id("65"))
        self.assertFalse(is_valid_scheduling_balance_id("100"))
        self.assertFalse(is_valid_scheduling_balance_id(""))
        self.assertFalse(is_valid_scheduling_balance_id("x"))
        self.assertFalse(is_valid_scheduling_balance_id("-1"))
        # Values that int() would accept, but that are not in the format used by the ruleset.
        self.assertFalse(is_valid_scheduling_balance_id("+5"))
        self.assertFalse(is_valid_scheduling_balance_id(" 5"))
        self.assertFalse(is_valid_scheduling_balance_id("5\n"))
        self.assertFalse(is_valid_scheduling_balance_id("1_0"))
        self.assertFalse(is_valid_scheduling_balance_id("\u0665"))

    def test_get_scheduled_org_metadata_value_error(self):
        replication = "org_replication_scheduled"
        revision = "org_revision_scheduled"

        # Values in the format used by the ruleset (see replication.py and revisions.py).
        self.assertIsNone(get_scheduled_org_metadata_value_error(replication, "irodsResc,irodsRescRepl,1"))
        self.assertIsNone(get_scheduled_org_metadata_value_error(replication, "resc-a,resc_b,64"))
        self.assertIsNone(get_scheduled_org_metadata_value_error(revision, "irodsResc,1"))
        self.assertIsNone(get_scheduled_org_metadata_value_error(revision, "irodsResc,64"))

        # Other attributes are not checked here.
        self.assertIsNone(get_scheduled_org_metadata_value_error("org_status", "anything"))
        self.assertIsNone(get_scheduled_org_metadata_value_error("org_replication_status", "bar"))

        # Values that the batch jobs cannot parse, which would block processing.
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a,b,x"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a,b"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a,b,1,2"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, ""))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, "a,x"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, "a"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, "a,1,2"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, ""))

        # Balance IDs outside the range used by the ruleset.
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a,b,0"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a,b,65"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, "a,0"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, "a, 5"))

        # Invalid resource names, e.g. attempts to inject replication options.
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a++++irodsAdmin=,b,1"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a,b++++all=,1"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, ",b,1"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a,,1"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(replication, "a b,c,1"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, "a=b,1"))
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, ",1"))

        # Legacy revision format (resource only, from v1.8 or earlier) is not created anymore.
        self.assertIsNotNone(get_scheduled_org_metadata_value_error(revision, "irodsResc"))

    def test_is_scheduled_org_metadata_option_allowed(self):
        self.assertTrue(is_scheduled_org_metadata_option_allowed("add"))
        self.assertFalse(is_scheduled_org_metadata_option_allowed("set"))
        self.assertFalse(is_scheduled_org_metadata_option_allowed("rm"))
        self.assertFalse(is_scheduled_org_metadata_option_allowed("rmw"))

    def test_get_atomic_metadata_operations(self):
        valid = (b'{"admin_mode": false, "entity_name": "/tempZone/home/research-a/x", "entity_type": "collection",'
                 b' "operations": [{"operation": "add", "attribute": "a", "value": "v", "units": "u"},'
                 b' {"operation": "remove", "attribute": "org_status", "value": "LOCKED"}]}\x00')
        self.assertEqual(get_atomic_metadata_operations(valid),
                         AtomicMetadataRequest("-C", "/tempZone/home/research-a/x",
                                               [("add", "a", "v", "u"), ("rm", "org_status", "LOCKED", "")]))

        for entity_type, obj_type in [("collection", "-C"), ("data_object", "-d"), ("resource", "-R"), ("user", "-u")]:
            request = get_atomic_metadata_operations(
                f'{{"entity_name": "x", "entity_type": "{entity_type}", "operations": []}}'.encode())
            self.assertEqual(request, AtomicMetadataRequest(obj_type, "x", []))

        invalid_inputs = [
            b'',
            b'not json',
            b'\xff\xfe',
            b'[]',
            b'{"entity_type": "collection", "operations": []}',
            b'{"entity_name": 42, "entity_type": "collection", "operations": []}',
            b'{"entity_name": "x", "operations": []}',
            b'{"entity_name": "x", "entity_type": "zone", "operations": []}',
            b'{"entity_name": "x", "entity_type": "collection"}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": {}}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": [], "admin_mode": "yes"}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": ["add"]}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": [{"operation": "set", "attribute": "a", "value": "v"}]}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": [{"attribute": "a", "value": "v"}]}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": [{"operation": "add", "value": "v"}]}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": [{"operation": "add", "attribute": "a"}]}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": [{"operation": "add", "attribute": "a", "value": 1}]}',
            b'{"entity_name": "x", "entity_type": "collection", "operations": [{"operation": "add", "attribute": "a", "value": "v", "units": null}]}',
            # One invalid operation invalidates the whole request.
            b'{"entity_name": "x", "entity_type": "collection", "operations": [{"operation": "add", "attribute": "a", "value": "v"}, {"operation": "set", "attribute": "a", "value": "v"}]}',
        ]
        for invalid_input in invalid_inputs:
            self.assertIsNone(get_atomic_metadata_operations(invalid_input), invalid_input)

    def test_atomic_metadata_operations_policy_category(self):
        """Atomic operations are classified the same way as the equivalent regular operations."""
        request = get_atomic_metadata_operations(
            b'{"entity_name": "/tempZone/home/research-a/x", "entity_type": "collection",'
            b' "operations": [{"operation": "remove", "attribute": "org_status", "value": "LOCKED"},'
            b' {"operation": "add", "attribute": "org_status", "value": "LOCKED"},'
            b' {"operation": "remove", "attribute": "org_revision_scheduled", "value": "x"},'
            b' {"operation": "add", "attribute": "title", "value": "t", "units": "usr_0_s"}]}')
        categories = [get_metadata_policy_category(request.obj_type, request.obj_name, attr, unit)
                      for _, attr, _, unit in request.operations]
        self.assertEqual(categories, [MetadataPolicyCategory.FOLDER_STATUS,
                                      MetadataPolicyCategory.FOLDER_STATUS,
                                      MetadataPolicyCategory.SCHEDULED_ORG_METADATA,
                                      MetadataPolicyCategory.RESEARCH_USER_METADATA])
        # Removing the folder status is allowed in the same way as "imeta rm", adding it is not.
        self.assertIsNone(get_folder_status_modification_error(request.operations[0][0], request.operations[0][3]))
        self.assertIsNotNone(get_folder_status_modification_error(request.operations[1][0], request.operations[1][3]))
        # Regular users may not remove scheduling metadata.
        self.assertFalse(is_scheduled_org_metadata_option_allowed(request.operations[2][0]))

    def test_get_atomic_folder_status_operations_error(self):
        research = "/tempZone/home/research-a/x"
        status_rm = ("rm", "org_status", "SUBMITTED", "")

        # A single folder status change is allowed (its validity is checked by the regular policy).
        self.assertIsNone(get_atomic_folder_status_operations_error(AtomicMetadataRequest("-C", research, [status_rm])))
        self.assertIsNone(get_atomic_folder_status_operations_error(
            AtomicMetadataRequest("-C", "/tempZone/home/deposit-a/x", [status_rm])))

        # Requests without folder status changes are not restricted.
        self.assertIsNone(get_atomic_folder_status_operations_error(AtomicMetadataRequest("-C", research, [])))
        self.assertIsNone(get_atomic_folder_status_operations_error(
            AtomicMetadataRequest("-C", research, [("add", "title", "t", "usr_0_s"), ("rm", "title", "u", "usr_0_s")])))

        # The status attribute outside research and deposit space is not a folder status.
        self.assertIsNone(get_atomic_folder_status_operations_error(
            AtomicMetadataRequest("-C", "/tempZone/home/vault-a/x", [status_rm, ("add", "a", "v", "")])))
        self.assertIsNone(get_atomic_folder_status_operations_error(
            AtomicMetadataRequest("-u", "researcher", [status_rm, ("add", "a", "v", "")])))

        # A folder status change combined with an operation that is denied, which would otherwise
        # unlock a submitted folder while it keeps its status.
        self.assertIsNotNone(get_atomic_folder_status_operations_error(
            AtomicMetadataRequest("-C", research, [status_rm, ("add", "org_status", "x", "")])))
        # The order of the operations does not matter.
        self.assertIsNotNone(get_atomic_folder_status_operations_error(
            AtomicMetadataRequest("-C", research, [("add", "title", "t", "usr_0_s"), status_rm])))
        # Repeating a folder status removal would perform the transition actions twice.
        self.assertIsNotNone(get_atomic_folder_status_operations_error(
            AtomicMetadataRequest("-C", research, [status_rm, status_rm])))

        # Also for requests parsed from the API input.
        request = get_atomic_metadata_operations(
            b'{"entity_name": "/tempZone/home/research-a/x", "entity_type": "collection",'
            b' "operations": [{"operation": "remove", "attribute": "org_status", "value": "SUBMITTED"},'
            b' {"operation": "add", "attribute": "org_status", "value": "x"}]}\x00')
        self.assertIsNotNone(get_atomic_folder_status_operations_error(request))

    def test_get_atomic_acl_operations_logical_path(self):
        valid = b'{"logical_path": "/tempZone/home/research-a/x", "operations": [{"entity_name": "u", "acl": "own"}]}'
        self.assertEqual(get_atomic_acl_operations_logical_path(valid), "/tempZone/home/research-a/x")
        self.assertIsNone(get_atomic_acl_operations_logical_path(b''))
        self.assertIsNone(get_atomic_acl_operations_logical_path(b'not json'))
        self.assertIsNone(get_atomic_acl_operations_logical_path(b'[]'))
        self.assertIsNone(get_atomic_acl_operations_logical_path(b'{"operations": []}'))
        self.assertIsNone(get_atomic_acl_operations_logical_path(b'{"logical_path": 42}'))
        self.assertIsNone(get_atomic_acl_operations_logical_path(b'\xff\xfe'))

    def test_get_touch_logical_path(self):
        self.assertEqual(get_touch_logical_path(b'{"logical_path": "/tempZone/home/research-a/x"}'), "/tempZone/home/research-a/x")
        self.assertIsNone(get_touch_logical_path(b''))
        self.assertIsNone(get_touch_logical_path(b'not json'))
        self.assertIsNone(get_touch_logical_path(b'[]'))
        self.assertIsNone(get_touch_logical_path(b'{"options": {}}'))
        self.assertIsNone(get_touch_logical_path(b'{"logical_path": 42}'))
        self.assertIsNone(get_touch_logical_path(b'\xff\xfe'))

    def test_is_acl_modification_restricted_path(self):
        self.assertTrue(is_acl_modification_restricted_path("/tempZone/home/research-a"))
        self.assertTrue(is_acl_modification_restricted_path("/tempZone/home/research-a/x/y"))
        self.assertTrue(is_acl_modification_restricted_path("/tempZone/home/deposit-a/x"))
        self.assertTrue(is_acl_modification_restricted_path("/tempZone/home//research-a/x"))
        self.assertTrue(is_acl_modification_restricted_path("/tempZone//home/research-a/"))
        self.assertTrue(is_acl_modification_restricted_path("/tempZone/home/rods/../research-a/x"))
        self.assertTrue(is_acl_modification_restricted_path("/tempZone/home/./research-a"))
        self.assertFalse(is_acl_modification_restricted_path("/tempZone/home/vault-a/x"))
        self.assertFalse(is_acl_modification_restricted_path("/tempZone/home/datamanager-a/x"))
        self.assertFalse(is_acl_modification_restricted_path("/tempZone/home/rods/x"))
        # Conservative: denied, because the path as given is in research space.
        self.assertTrue(is_acl_modification_restricted_path("/tempZone/home/research-a/../rods"))

    def test_get_cond_input_keys(self):
        # Stand-in for the condInput (keyValPair_t) structure passed to policy enforcement points.
        def cond_input(*keys):
            return SimpleNamespace(len=len(keys), key=list(keys), value=["v"] * len(keys))

        self.assertEqual(get_cond_input_keys(cond_input()), [])
        self.assertEqual(get_cond_input_keys(cond_input("forceFlag", "metadataIncluded")),
                         ["forceFlag", "metadataIncluded"])

    def test_get_included_metadata_acl_error(self):
        # Regular data object operations are allowed.
        self.assertIsNone(get_included_metadata_acl_error([]))
        self.assertIsNone(get_included_metadata_acl_error(["forceFlag", "destRescName", "dataSize"]))

        # Operations that include metadata or ACLs ("iput --metadata" / "iput --acl") are not.
        self.assertEqual(get_included_metadata_acl_error(["metadataIncluded"]),
                         'Including metadata in data object operations is not allowed')
        self.assertEqual(get_included_metadata_acl_error(["forceFlag", "aclIncluded"]),
                         'Including ACLs in data object operations is not allowed')
        self.assertEqual(get_included_metadata_acl_error(["aclIncluded", "metadataIncluded"]),
                         'Including metadata and ACLs in data object operations is not allowed')

        # Keywords are case sensitive in iRODS, so other spellings are not recognized by the server either.
        self.assertIsNone(get_included_metadata_acl_error(["MetadataIncluded", "aclincluded"]))
