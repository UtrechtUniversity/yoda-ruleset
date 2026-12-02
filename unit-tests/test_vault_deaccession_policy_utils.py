"""Unit tests for the vault deaccession policy logic"""

__copyright__ = 'Copyright (c) 2026, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import base64
import sys
from unittest import TestCase

sys.path.append('..')

from vault_deaccession_policy_utils import parse_vault_deaccession_args, vault_deaccession_denial_reason  # noqa: E402

ACTOR = "alice#tempZone"
COLL = "/tempZone/home/vault-foo/package[1700000000]"

REQUESTED = "DEACCESSION_REQUESTED"
APPROVED = "DEACCESSION_APPROVED"
COMPLETE = "DEACCESSION_COMPLETE"
ACTIVE = ""  # Cancel or deny (constants.vault_deaccession_state.ACTIVE)


def b64(path):
    return base64.b64encode(path.encode()).decode()


def args(coll=COLL, status=REQUESTED, actor=ACTOR):
    return f"{actor} {b64(coll)} {status}"


class VaultDeaccessionPolicyUtilsTest(TestCase):

    def check(self, args_str, actor_is_datamanager=False, actor_is_admin=False,
              transition_pending=False, transition_legal=True):
        """Return the denial reason (None if allowed) for an argument string."""
        request = parse_vault_deaccession_args(args_str, ACTOR)
        return vault_deaccession_denial_reason(request, actor_is_datamanager, actor_is_admin,
                                               transition_pending, transition_legal)

    def assertAllowed(self, *a, **kw):
        self.assertIsNone(self.check(*a, **kw))

    def assertDenied(self, *a, **kw):
        self.assertIsNotNone(self.check(*a, **kw))

    # Argument parsing

    def test_parse_valid(self):
        request = parse_vault_deaccession_args(args(status=APPROVED), ACTOR)
        self.assertEqual(request.zone, "tempZone")
        self.assertEqual(request.vault_group, "vault-foo")
        self.assertEqual(request.coll, COLL)
        self.assertEqual(request.status, APPROVED)

    def test_parse_valid_statuses(self):
        for status in [REQUESTED, APPROVED, COMPLETE]:
            self.assertEqual(parse_vault_deaccession_args(args(status=status), ACTOR).status, status, msg=status)

    def test_parse_cancel(self):
        # ACTIVE is empty, so a cancellation has no status argument, with or without
        # a trailing space.
        for a in [f"{ACTOR} {b64(COLL)}", f"{ACTOR} {b64(COLL)} "]:
            request = parse_vault_deaccession_args(a, ACTOR)
            self.assertEqual(request.status, ACTIVE, msg=a)
            self.assertEqual(request.coll, COLL, msg=a)

    def test_parse_valid_package_names(self):
        # Names may contain spaces and other characters (the path is base64-encoded),
        # and get an extra suffix if a package with the same timestamp exists.
        for coll in ["/tempZone/home/vault-foo/my package[1700000000]",
                     "/tempZone/home/vault-foo/package[1700000000][1]",
                     "/tempZone/home/vault-foo/pa'ck\"age[1700000000]",
                     "/tempZone/home/vault-foo/pâckage[1700000000]",
                     "/tempZone/home/vault-foo-bar/package[1700000000]"]:
            self.assertEqual(parse_vault_deaccession_args(args(coll=coll), ACTOR).coll, coll)

    def test_parse_rejects_wrong_number_of_args(self):
        for a in ["", ACTOR, ACTOR + " ", args() + " extra", f"{ACTOR} {b64(COLL)}  ",
                  args().replace(" ", "  ", 1), " " + args()]:
            with self.assertRaises(ValueError, msg=a):
                parse_vault_deaccession_args(a, ACTOR)

    def test_parse_rejects_unsafe_characters(self):
        # Quotes and backslashes change how msiExecCmd splits arguments, and could
        # break out of the string literals that the script passes to irule.
        for status in [REQUESTED + '"', REQUESTED + "'", REQUESTED + "\\", REQUESTED + "\t",
                       REQUESTED + "\n", REQUESTED + "\x00"]:
            with self.assertRaises(ValueError, msg=repr(status)):
                parse_vault_deaccession_args(args(status=status), ACTOR)

    def test_parse_rejects_unsafe_characters_in_cancel(self):
        # Without a status argument, the collection is the last argument.
        for suffix in ['"', "'", "\\", "\t", "\n", "\x00"]:
            with self.assertRaises(ValueError, msg=repr(suffix)):
                parse_vault_deaccession_args(f"{ACTOR} {b64(COLL)}{suffix}", ACTOR)

    def test_parse_rejects_quoted_argument_hiding_extra_args(self):
        # msiExecCmd would treat the quoted part as one argument, so a naive split
        # would see different arguments than the script.
        with self.assertRaises(ValueError):
            parse_vault_deaccession_args(f"{ACTOR} '{b64(COLL)} x' {REQUESTED}", ACTOR)
        with self.assertRaises(ValueError):
            parse_vault_deaccession_args(f'{ACTOR} {b64(COLL)} "{REQUESTED}*actor=x"', ACTOR)

    def test_parse_rejects_other_actor(self):
        with self.assertRaises(ValueError):
            parse_vault_deaccession_args(args(actor="bob#tempZone"), ACTOR)
        with self.assertRaises(ValueError):
            parse_vault_deaccession_args(args(actor="rods#tempZone", status=APPROVED), ACTOR)

    def test_parse_rejects_invalid_actor(self):
        for actor in ["alice", "alice#", "#tempZone", "alice#tempZone#x"]:
            with self.assertRaises(ValueError, msg=actor):
                parse_vault_deaccession_args(args(actor=actor), actor)

    def test_parse_rejects_unused_statuses(self):
        for status in ["ACTIVE", "active", "deaccession_requested", "Deaccession_Approved",
                       "DEACCESSION", "DEACCESSION_DENIED", "archive", "PUBLISHED"]:
            with self.assertRaises(ValueError, msg=status):
                parse_vault_deaccession_args(args(status=status), ACTOR)

    def test_parse_rejects_invalid_base64(self):
        encoded = b64(COLL)
        for coll_b64 in [COLL, encoded[:-1], encoded + "=", "=" + encoded, encoded.replace("v", "-", 1),
                         encoded.replace("v", "_", 1), "====", "A===", "AA=A",
                         base64.b64encode(b"\xff\xfe/tempZone/home/vault-foo/x[1]").decode()]:
            with self.assertRaises(ValueError, msg=coll_b64):
                parse_vault_deaccession_args(f"{ACTOR} {coll_b64} {REQUESTED}", ACTOR)

    def test_parse_rejects_paths_that_are_not_vault_data_packages(self):
        for coll in ["",
                     "/",
                     "/tempZone/home",
                     "/tempZone/home/vault-foo",
                     "/tempZone/home/vault-foo/",
                     "/tempZone/home/vault-foo/package",
                     "/tempZone/home/vault-foo/package[1700000000]/",
                     "/tempZone/home/vault-foo/package[1700000000]/original",
                     "/tempZone/home/vault-foo/package[1700000000]/original/x[1]",
                     "/tempZone/home/vault-foo/package[abc]",
                     "/tempZone/home/vault-foo/package[]",
                     "/tempZone/home/vault-foo/../research-foo/package[1700000000]",
                     "/tempZone/home/vault-foo//package[1700000000]",
                     "/tempZone/home/research-foo/package[1700000000]",
                     "/tempZone/home/deposit-foo/package[1700000000]",
                     "/tempZone/home/datamanager-foo/vault-foo/package[1700000000]",
                     "/tempZone/home/rods/package[1700000000]",
                     "/tempZone/home/research-foo/tempZone/home/vault-foo/package[1700000000]",
                     "tempZone/home/vault-foo/package[1700000000]",
                     "/tempZone/trash/home/vault-foo/package[1700000000]"]:
            with self.assertRaises(ValueError, msg=coll):
                parse_vault_deaccession_args(args(coll=coll), ACTOR)

    def test_parse_rejects_control_characters_in_path(self):
        for coll in ["/tempZone/home/vault-foo/pack\nage[1700000000]",
                     "/tempZone/home/vault-foo/pack\x00age[1700000000]",
                     "/tempZone/home/vault-foo/package[1700000000]\n"]:
            with self.assertRaises(ValueError, msg=repr(coll)):
                parse_vault_deaccession_args(args(coll=coll), ACTOR)

    def test_parse_rejects_other_zones(self):
        with self.assertRaises(ValueError):
            parse_vault_deaccession_args(args(coll="/otherZone/home/vault-foo/package[1700000000]"), ACTOR)

    # api_vault_request_deaccession

    def test_request_allowed(self):
        self.assertAllowed(args(status=REQUESTED), actor_is_datamanager=True)

    def test_request_denied(self):
        self.assertDenied(args(status=REQUESTED))
        # Only a data manager may request deaccession, not an admin.
        self.assertDenied(args(status=REQUESTED), actor_is_admin=True)
        self.assertDenied(args(status=REQUESTED), actor_is_datamanager=True, transition_pending=True)
        self.assertDenied(args(status=REQUESTED), actor_is_datamanager=True, transition_legal=False)

    # api_vault_approve_deaccession

    def test_approve_allowed(self):
        self.assertAllowed(args(status=APPROVED), actor_is_admin=True)

    def test_approve_denied(self):
        self.assertDenied(args(status=APPROVED))
        # Only an admin may approve deaccession, not a data manager.
        self.assertDenied(args(status=APPROVED), actor_is_datamanager=True)
        self.assertDenied(args(status=APPROVED), actor_is_admin=True, transition_pending=True)
        self.assertDenied(args(status=APPROVED), actor_is_admin=True, transition_legal=False)

    # vault_complete_deaccession

    def test_complete_allowed(self):
        self.assertAllowed(args(status=COMPLETE), actor_is_admin=True)

    def test_complete_denied(self):
        self.assertDenied(args(status=COMPLETE))
        self.assertDenied(args(status=COMPLETE), actor_is_datamanager=True)
        self.assertDenied(args(status=COMPLETE), actor_is_admin=True, transition_pending=True)
        self.assertDenied(args(status=COMPLETE), actor_is_admin=True, transition_legal=False)

    # api_vault_cancel_deaccession

    def test_cancel_allowed(self):
        for a in [f"{ACTOR} {b64(COLL)}", args(status=ACTIVE)]:
            self.assertAllowed(a, actor_is_datamanager=True)
            self.assertAllowed(a, actor_is_admin=True)

    def test_cancel_denied(self):
        self.assertDenied(args(status=ACTIVE))
        self.assertDenied(args(status=ACTIVE), actor_is_datamanager=True, transition_pending=True)
        self.assertDenied(args(status=ACTIVE), actor_is_admin=True, transition_legal=False)

    def test_no_role_denied_for_all_statuses(self):
        for status in [REQUESTED, APPROVED, COMPLETE, ACTIVE]:
            self.assertIsNotNone(self.check(args(status=status)), msg=status)
