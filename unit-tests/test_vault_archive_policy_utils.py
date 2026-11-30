"""Unit tests for the vault archive policy logic"""

__copyright__ = 'Copyright (c) 2026, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import base64
import sys
from unittest import TestCase

sys.path.append('..')

from vault_archive_policy_utils import parse_vault_archive_args, vault_archive_denial_reason  # noqa: E402

ACTOR = "alice#tempZone"
COLL = "/tempZone/home/vault-foo/package[1700000000]"


def b64(path):
    return base64.b64encode(path.encode()).decode()


def args(coll=COLL, action="archive", actor=ACTOR):
    return f"{actor} {b64(coll)} {action}"


class VaultArchivePolicyUtilsTest(TestCase):

    def check(self, args_str, actor_is_datamanager=True, archival_status=None, archivable=True):
        """Return the denial reason (None if allowed) for an argument string."""
        request = parse_vault_archive_args(args_str, ACTOR)
        return vault_archive_denial_reason(request, actor_is_datamanager, archival_status, archivable)

    def assertAllowed(self, *a, **kw):
        self.assertIsNone(self.check(*a, **kw))

    def assertDenied(self, *a, **kw):
        self.assertIsNotNone(self.check(*a, **kw))

    # Argument parsing

    def test_parse_valid(self):
        request = parse_vault_archive_args(args(action="extract"), ACTOR)
        self.assertEqual(request.zone, "tempZone")
        self.assertEqual(request.vault_group, "vault-foo")
        self.assertEqual(request.coll, COLL)
        self.assertEqual(request.action, "extract")

    def test_parse_valid_package_names(self):
        # Names may contain spaces and other characters (the path is base64-encoded),
        # and get an extra suffix if a package with the same timestamp exists.
        for coll in ["/tempZone/home/vault-foo/my package[1700000000]",
                     "/tempZone/home/vault-foo/package[1700000000][1]",
                     "/tempZone/home/vault-foo/pa'ck\"age[1700000000]",
                     "/tempZone/home/vault-foo/pâckage[1700000000]",
                     "/tempZone/home/vault-foo-bar/package[1700000000]"]:
            self.assertEqual(parse_vault_archive_args(args(coll=coll), ACTOR).coll, coll)

    def test_parse_rejects_wrong_number_of_args(self):
        for a in ["", ACTOR, f"{ACTOR} {b64(COLL)}", args() + " extra", args().replace(" ", "  ", 1), " " + args()]:
            with self.assertRaises(ValueError, msg=a):
                parse_vault_archive_args(a, ACTOR)

    def test_parse_rejects_unsafe_characters(self):
        # Quotes and backslashes change how msiExecCmd splits arguments, and could
        # break out of the string literals that the script passes to irule.
        for action in ['archive"', "archive'", "archive\\", "archive\t", "archive\n", "archive\x00"]:
            with self.assertRaises(ValueError, msg=repr(action)):
                parse_vault_archive_args(args(action=action), ACTOR)

    def test_parse_rejects_quoted_argument_hiding_extra_args(self):
        # msiExecCmd would treat the quoted part as one argument, so a naive split
        # would see different arguments than the script.
        with self.assertRaises(ValueError):
            parse_vault_archive_args(f"{ACTOR} '{b64(COLL)} x' archive", ACTOR)
        with self.assertRaises(ValueError):
            parse_vault_archive_args(f'{ACTOR} {b64(COLL)} "archive*actor=x"', ACTOR)

    def test_parse_rejects_other_actor(self):
        with self.assertRaises(ValueError):
            parse_vault_archive_args(args(actor="bob#tempZone"), ACTOR)

    def test_parse_rejects_invalid_actor(self):
        for actor in ["alice", "alice#", "#tempZone", "alice#tempZone#x"]:
            with self.assertRaises(ValueError, msg=actor):
                parse_vault_archive_args(args(actor=actor), actor)

    def test_parse_rejects_unused_actions(self):
        for action in ["archiving", "archived", "update", "extracting", "bagit", "ARCHIVE", "Extract"]:
            with self.assertRaises(ValueError, msg=action):
                parse_vault_archive_args(args(action=action), ACTOR)

    def test_parse_rejects_invalid_base64(self):
        encoded = b64(COLL)
        for coll_b64 in [COLL, encoded[:-1], encoded + "=", "=" + encoded, encoded.replace("v", "-", 1),
                         encoded.replace("v", "_", 1), "====", "A===", "AA=A",
                         base64.b64encode(b"\xff\xfe/tempZone/home/vault-foo/x[1]").decode()]:
            with self.assertRaises(ValueError, msg=coll_b64):
                parse_vault_archive_args(f"{ACTOR} {coll_b64} archive", ACTOR)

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
                parse_vault_archive_args(args(coll=coll), ACTOR)

    def test_parse_rejects_control_characters_in_path(self):
        for coll in ["/tempZone/home/vault-foo/pack\nage[1700000000]",
                     "/tempZone/home/vault-foo/pack\x00age[1700000000]",
                     "/tempZone/home/vault-foo/package[1700000000]\n"]:
            with self.assertRaises(ValueError, msg=repr(coll)):
                parse_vault_archive_args(args(coll=coll), ACTOR)

    def test_parse_rejects_other_zones(self):
        with self.assertRaises(ValueError):
            parse_vault_archive_args(args(coll="/otherZone/home/vault-foo/package[1700000000]"), ACTOR)

    # api_vault_archive

    def test_archive_allowed(self):
        self.assertAllowed(args(action="archive"))

    def test_archive_denied(self):
        self.assertDenied(args(action="archive"), actor_is_datamanager=False)
        self.assertDenied(args(action="archive"), archivable=False)
        for status in ["archive", "archiving", "archived", "extract", "extracting", "update", "updating",
                       "archival failed", "extraction failed", "update failed"]:
            self.assertIsNotNone(self.check(args(action="archive"), archival_status=status), msg=status)

    # api_vault_extract

    def test_extract_allowed(self):
        self.assertAllowed(args(action="extract"), archival_status="archived")
        # Archivability is only relevant for archiving.
        self.assertAllowed(args(action="extract"), archival_status="archived", archivable=False)

    def test_extract_denied(self):
        self.assertDenied(args(action="extract"), actor_is_datamanager=False, archival_status="archived")
        for status in [None, "", "archive", "archiving", "extract", "extracting", "update", "updating",
                       "archival failed", "extraction failed", "update failed"]:
            self.assertIsNotNone(self.check(args(action="extract"), archival_status=status), msg=status)

    def test_not_datamanager_denied_for_all_actions(self):
        for action, status in [("archive", None), ("extract", "archived")]:
            self.assertIsNotNone(self.check(args(action=action), actor_is_datamanager=False, archival_status=status),
                                 msg=action)
