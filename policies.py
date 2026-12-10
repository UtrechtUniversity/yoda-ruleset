"""iRODS policy implementations."""
from __future__ import annotations

__copyright__ = 'Copyright (c) 2020-2026, Utrecht University'
__license__   = 'GPLv3, see LICENSE'

import base64
import re
from typing import Any, Optional

import genquery
import session_vars

import admin
import datarequest
import datarequest_permission_utils
import folder
import groups
import meta_form
import policies_datapackage_status
import policies_datarequest_status
import policies_deaccession_status
import policies_folder_status
import policies_intake
import replication
import revisions
import vault
import vault_archive_policy_utils
import vault_deaccession_policy_utils
import vault_utils
from policies_utils import *
from util import *


# Policy check functions {{{

# These can be called from anywhere to check the authorization for a certain
# operation. A check function, prefixed with 'can_', will always return either
# policy.succeed() or policy.fail(). If the result is policy.fail(), the reason
# for the failure can be obtained in the 'reason' property of the result object.
# This can be used for reporting authorization failures to clients.

# Authorize I/O operations {{{

# Separate from ACLs, we deny certain operations on collections and data in
# research or deposit folders when paths are locked.

def can_coll_create(ctx: rule.Context, actor: str, coll: str) -> policy.Succeed | policy.Fail:
    """Disallow creating collections in locked folders."""
    log.debug(ctx, f'check coll create <{coll}>')

    if pathutil.info(coll).space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT]:
        if folder.is_locked(ctx, pathutil.dirname(coll)) and not user.is_rodsadmin(ctx, actor):
            return policy.fail('Parent folder is locked')

    if pathutil.info(coll).space is pathutil.Space.INTAKE:
        if policies_intake.is_coll_in_locked_dataset(ctx, user.user_and_zone(ctx), pathutil.chop(coll)[0]):
            return policy.fail('Collection part of a locked dataset')

    return policy.succeed()


def can_coll_delete(ctx: rule.Context, actor: str, coll: str) -> policy.Succeed | policy.Fail:
    """Disallow deleting collections in locked folders and collections containing locked folders."""
    log.debug(ctx, f'check coll delete <{coll}>')

    if re.match(r'^/[^/]+/home/[^/]+$', coll) and not user.is_rodsadmin(ctx, actor):
        return policy.fail('Cannot delete or move collections directly under /home')

    if pathutil.info(coll).space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT]:
        if not user.is_rodsadmin(ctx, actor) and folder.has_locks(ctx, coll):
            return policy.fail('Folder or subfolder is locked')

    if pathutil.info(coll).space is pathutil.Space.INTAKE:
        if policies_intake.coll_in_path_of_locked_dataset(ctx, user.user_and_zone(ctx), coll):
            return policy.fail('Collection part of a locked dataset')

    return policy.succeed()


def can_coll_move(ctx: rule.Context, actor: str, src: str, dst: str) -> policy.Succeed | policy.Fail:
    log.debug(ctx, f'check coll move <{src}> -> <{dst}>')

    return policy.all(can_coll_delete(ctx, actor, src),
                      can_coll_create(ctx, actor, dst))


def can_data_create(ctx: rule.Context, actor: str, path: str) -> policy.Succeed | policy.Fail:
    log.debug(ctx, f'check data create <{path}>')

    if pathutil.info(path).space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT]:
        if folder.is_locked(ctx, pathutil.dirname(path)):
            # Parent coll locked?
            if not user.is_rodsadmin(ctx, actor):
                return policy.fail('Folder is locked')
        elif folder.is_data_locked(ctx, path):
            # If the parent coll is not locked, there might still be a lock on
            # an existing destination data object (though this situation cannot
            # arise through portal actions).
            if not user.is_rodsadmin(ctx, actor):
                return policy.fail('Destination is locked')

    if pathutil.info(path).space is pathutil.Space.INTAKE:
        if policies_intake.is_data_in_locked_dataset(ctx, user.user_and_zone(ctx), path):
            return policy.fail('Data part of a locked dataset')

    return policy.succeed()


def can_data_write(ctx: rule.Context, actor: str, path: str) -> policy.Succeed | policy.Fail:
    log.debug(ctx, f'check data write <{path}>')

    # Disallow writing to locked objects in research and deposit folders.
    if pathutil.info(path).space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT]:
        if folder.is_data_locked(ctx, path) and not user.is_rodsadmin(ctx, actor):
            return policy.fail('Data object is locked')

    # Disallow writing to locked datasets in intake.
    if pathutil.info(path).space is pathutil.Space.INTAKE:
        if policies_intake.is_data_in_locked_dataset(ctx, user.user_and_zone(ctx), path):
            return policy.fail('Data part of a locked dataset')

    return policy.succeed()


def can_data_delete(ctx: rule.Context, actor: str, path: str) -> policy.Succeed | policy.Fail:
    if re.match(r'^/[^/]+/home/[^/]+$', path) and not user.is_rodsadmin(ctx, actor):
        return policy.fail('Cannot delete or move data directly under /home')

    if pathutil.info(path).space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT]:
        if not user.is_rodsadmin(ctx, actor) and folder.is_data_locked(ctx, path):
            return policy.fail('Folder is locked')

    if pathutil.info(path).space is pathutil.Space.INTAKE:
        if policies_intake.is_data_in_locked_dataset(ctx, user.user_and_zone(ctx), path):
            return policy.fail('Data part of a locked dataset')

    return policy.succeed()


def can_data_copy(ctx: rule.Context, actor: str, src: str, dst: str) -> policy.Succeed | policy.Fail:
    log.debug(ctx, f'check data copy <{src}> -> <{dst}>')
    return can_data_create(ctx, actor, dst)


def can_data_move(ctx: rule.Context, actor: str, src: str, dst: str) -> policy.Succeed | policy.Fail:
    log.debug(ctx, f'check data move <{src}> -> <{dst}>')
    return policy.all(can_data_delete(ctx, actor, src),
                      can_data_create(ctx, actor, dst))


# }}}
# Hooking pre peps to the above check functions {{{

# Ideally we would use only dynamic PEPs, as they are more consistent and
# appear to be the preferred (by iRODS) way of implementing policies.
# However dynamic API PEPs, in contrast with their apparently equivalent
# static PEPs, are not triggered by MSIs and therefore cannot be relied upon.
# So we again fall back to static PEPs, and add only a few dynamic PEPs where
# they provide benefits that the static PEPs cannot provide.
#
# The actual static PEPs are currently in the rule language part of the ruleset.
# Most of them 'cut' and call identically named Python functions in this file.

@policy.require()
def py_acPreprocForCollCreate(ctx: rule.Context) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'py_acPreprocForCollCreate')
    # print(jsonutil.dump(session_vars.get_map(ctx.rei)))
    return can_coll_create(ctx, user.user_and_zone(ctx),
                           str(session_vars.get_map(ctx.rei)['collection']['name']))


@policy.require()
def py_acPreprocForRmColl(ctx: rule.Context) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'py_acPreprocForRmColl')
    # print(jsonutil.dump(session_vars.get_map(ctx.rei)))
    return can_coll_delete(ctx, user.user_and_zone(ctx),
                           str(session_vars.get_map(ctx.rei)['collection']['name']))


@policy.require()
def py_acPreprocForDataObjOpen(ctx: rule.Context) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'py_acPreprocForDataObjOpen')
    # data object reads are always allowed.
    # writes are blocked e.g. when the object is locked (unless actor is a rodsadmin).
    if session_vars.get_map(ctx.rei)['data_object']['write_flag'] == 1:
        return can_data_write(ctx, user.user_and_zone(ctx),
                              str(session_vars.get_map(ctx.rei)['data_object']['object_path']))
    else:
        return policy.succeed()


@policy.require()
def py_acDataDeletePolicy(ctx: rule.Context) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'py_acDataDeletePolicy')
    return (policy.succeed()
            if can_data_delete(ctx, user.user_and_zone(ctx),
                               str(session_vars.get_map(ctx.rei)['data_object']['object_path']))
            else ctx.msiDeleteDisallowed())


@policy.require()
def py_acPreProcForObjRename(ctx: rule.Context, src: str, dst: str) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'py_acPreProcForObjRename')

    # irods/lib/api/include/dataObjInpOut.h
    RENAME_DATA_OBJ = 11
    RENAME_COLL     = 12

    if session_vars.get_map(ctx.rei)['operation_type'] == RENAME_DATA_OBJ:
        return can_data_move(ctx, user.user_and_zone(ctx), src, dst)
    elif session_vars.get_map(ctx.rei)['operation_type'] == RENAME_COLL:
        return can_coll_move(ctx, user.user_and_zone(ctx), src, dst)

    return policy.succeed()


@policy.require()
def py_acPostProcForPut(ctx: rule.Context) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'py_acPostProcForPut')
    # Data object creation cannot be prevented by API dynpeps and static PEPs,
    # due to how MSIs work. Thus, this ugly workaround specifically for MSIs.
    path = str(session_vars.get_map(ctx.rei)['data_object']['object_path'])
    x = can_data_create(ctx, user.user_and_zone(ctx), path)

    if not x:
        data_object.remove(ctx, path, force=True)

    return x


@policy.require()
def py_acPostProcForCopy(ctx: rule.Context) -> policy.Succeed | policy.Fail:
    # See py_acPostProcForPut.
    log.debug(ctx, 'py_acPostProcForCopy')

    path = str(session_vars.get_map(ctx.rei)['data_object']['object_path'])
    x = can_data_create(ctx, user.user_and_zone(ctx), path)

    if not x:
        data_object.remove(ctx, path, force=True)

    return x


# Disabled: caught by acPreprocForCollCreate
# @policy.require()
# def pep_api_coll_create_pre(ctx, instance_name, rs_comm, coll_create_inp):
#     log.debug(ctx, 'pep_api_coll_create_pre')
#     return can_coll_create(ctx, user.user_and_zone(ctx),
#                            str(coll_create_inp.collName))

# Disabled: caught by acPreprocForRmColl
# @policy.require()
# def pep_api_rm_coll_pre(ctx, instance_name, rs_comm, rm_coll_inp, coll_opr_stat):
#     log.debug(ctx, 'pep_api_rm_coll_pre')
#     return can_coll_delete(ctx, user.user_and_zone(ctx),
#                            str(rm_coll_inp.collName))

# Metadata and ACLs included in data object operations {{{

def can_include_metadata_acl(ctx: rule.Context, *cond_inputs: object) -> policy.Succeed | policy.Fail:
    """Check whether a data object operation may include metadata or ACLs (e.g. "iput --metadata").

    The iRODS server applies included metadata and ACLs internally, without triggering the
    policy enforcement points of the metadata and ACL APIs, so this would bypass the Yoda
    metadata and ACL policies. See get_included_metadata_acl_error.

    :param ctx:         Combined type of a callback and rei struct
    :param cond_inputs: condInput structures of the data object operation

    :returns: Policy result indicating whether the operation is allowed
    """
    for cond_input in cond_inputs:
        error = get_included_metadata_acl_error(get_cond_input_keys(cond_input))
        # Only look up the user type if needed, since this is also called for every open.
        if error is not None and not user.is_rodsadmin(ctx):
            return policy.fail(error)

    return policy.succeed()

# }}}


@policy.require()
def pep_api_data_obj_put_pre(ctx, instance_name, rs_comm, data_obj_inp, data_obj_inp_bbuf, portal_opr_out):
    # Matches data object creation/overwrite via iput.
    log.debug(ctx, 'pep_api_data_obj_put_pre')

    cond_input = data_obj_inp.condInput
    for i in range(cond_input.len):
        if str(cond_input.key[i]) == 'filePath':
            return policy.fail('Physical path specification is not allowed for put operations')

    # Prevent bypassing the metadata and ACL policies with "iput --metadata" / "iput --acl".
    x = can_include_metadata_acl(ctx, cond_input)
    if not x:
        return x

    return can_data_create(ctx, user.user_and_zone(ctx),
                           str(data_obj_inp.objPath))


@policy.require()
def pep_api_data_obj_create_pre(ctx: rule.Context,
                                instance_name: str,
                                rs_comm: object,
                                data_obj_inp: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_data_obj_create_pre')

    # Catch object creation/overwrite via Davrods and PRC.
    # This should also catch object creation by any other client that isn't so
    # nice as to set the "PUT_OPR" flag, and thereby bypasses the static PUT postproc above.
    # Note that this should only be needed for create actions, not open in general:
    # for overwriting there is still a PRE static PEP that applies - acPreprocForDataObjOpen.

    # Prevent bypassing the metadata and ACL policies with included metadata / ACLs, which
    # are applied when the data object is closed.
    x = can_include_metadata_acl(ctx, data_obj_inp.condInput)
    if not x:
        return x

    return can_data_create(ctx, user.user_and_zone(ctx),
                           str(data_obj_inp.objPath))


@policy.require()
def pep_api_data_obj_create_and_stat_pre(ctx: rule.Context,
                                         instance_name: str,
                                         rs_comm: object,
                                         data_obj_inp: object,
                                         open_stat: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_data_obj_create_and_stat_pre')

    # Not triggered by any of our clients currently, but needed for completeness.

    # Prevent bypassing the metadata and ACL policies with included metadata / ACLs.
    x = can_include_metadata_acl(ctx, data_obj_inp.condInput)
    if not x:
        return x

    return can_data_create(ctx, user.user_and_zone(ctx),
                           str(data_obj_inp.objPath))


@policy.require()
def pep_api_data_obj_copy_pre(ctx, instance_name, rs_comm, data_obj_copy_inp, trans_stat):
    log.debug(ctx, 'pep_api_data_obj_copy_pre')

    cond_input = data_obj_copy_inp.destDataObjInp.condInput
    for i in range(cond_input.len):
        if str(cond_input.key[i]) == 'filePath':
            return policy.fail('Physical path specification is not allowed for put operations')

    # Prevent bypassing the metadata and ACL policies with included metadata / ACLs.
    # Check the source as well, since the server may finalize both replicas.
    x = can_include_metadata_acl(ctx, data_obj_copy_inp.srcDataObjInp.condInput, cond_input)
    if not x:
        return x

    return can_data_create(ctx, user.user_and_zone(ctx),
                           str(data_obj_copy_inp.destDataObjInp.objPath))


# The following PEPs only prevent bypassing the metadata and ACL policies with metadata / ACLs
# included in data object operations, which the server applies when the replica is finalized.
# Other policies for these operations are enforced elsewhere (e.g. acPreprocForDataObjOpen).

@policy.require()
def pep_api_data_obj_open_pre(ctx: rule.Context,
                              instance_name: str,
                              rs_comm: object,
                              data_obj_inp: object) -> policy.Succeed | policy.Fail:
    return can_include_metadata_acl(ctx, data_obj_inp.condInput)


@policy.require()
def pep_api_data_obj_open_and_stat_pre(ctx: rule.Context,
                                       instance_name: str,
                                       rs_comm: object,
                                       data_obj_inp: object,
                                       open_stat: object) -> policy.Succeed | policy.Fail:
    return can_include_metadata_acl(ctx, data_obj_inp.condInput)


@policy.require()
def pep_api_replica_open_pre(ctx: rule.Context,
                             instance_name: str,
                             rs_comm: object,
                             data_obj_inp: object,
                             json_output: object) -> policy.Succeed | policy.Fail:
    return can_include_metadata_acl(ctx, data_obj_inp.condInput)


@policy.require()
def pep_api_data_obj_repl_pre(ctx: rule.Context,
                              instance_name: str,
                              rs_comm: object,
                              data_obj_inp: object,
                              trans_stat: object) -> policy.Succeed | policy.Fail:
    return can_include_metadata_acl(ctx, data_obj_inp.condInput)


@policy.require()
def pep_api_data_obj_phymv_pre(ctx: rule.Context,
                               instance_name: str,
                               rs_comm: object,
                               data_obj_inp: object,
                               trans_stat: object) -> policy.Succeed | policy.Fail:
    # Physical move is implemented using replication.
    return can_include_metadata_acl(ctx, data_obj_inp.condInput)


@policy.require()
def pep_api_bulk_data_obj_put_pre(ctx: rule.Context,
                                  instance_name: str,
                                  rs_comm: object,
                                  bulk_opr_inp: object,
                                  bulk_opr_inp_bbuf: object) -> policy.Succeed | policy.Fail:
    # Bulk upload (e.g. "iput -b") uses the condInput of the bulk request for internal put
    # operations of the individual data objects, which do not trigger the put PEP.
    return can_include_metadata_acl(ctx, bulk_opr_inp.condInput)


@policy.require()
def pep_api_data_obj_rsync_pre(ctx: rule.Context,
                               instance_name: str,
                               rs_comm: object,
                               data_obj_inp: object,
                               out_param_array: object) -> policy.Succeed | policy.Fail:
    # Server-side synchronization (e.g. "irsync i:src i:dest") uses the condInput of the request
    # for an internal copy operation, which does not trigger the copy PEP.
    return can_include_metadata_acl(ctx, data_obj_inp.condInput)


@policy.require()
def pep_api_data_obj_get_pre(ctx: rule.Context,
                             instance_name: str,
                             rs_comm: object,
                             data_obj_inp: object,
                             portal_opr_out: object,
                             data_obj_out_bbuf: object) -> policy.Succeed | policy.Fail:
    # Download (e.g. "iget") opens the replica with the condInput of the request using an internal
    # open operation, which does not trigger the open PEP. The server also applies included
    # metadata and ACLs when a replica that was opened for reading is closed.
    return can_include_metadata_acl(ctx, data_obj_inp.condInput)


@policy.require()
def pep_api_coll_repl_pre(ctx: rule.Context,
                          instance_name: str,
                          rs_comm: object,
                          coll_repl_inp: object,
                          coll_opr_stat: object) -> policy.Succeed | policy.Fail:
    # Collection replication (e.g. "irepl -r") uses the condInput of the request for internal
    # replicate operations of the individual data objects, which do not trigger the replicate PEP.
    return can_include_metadata_acl(ctx, coll_repl_inp.condInput)


# Disabled: caught by acPreProcForObjRename
# @policy.require()
# def pep_api_data_obj_rename_pre(ctx, instance_name, rs_comm, data_obj_rename_inp):
#     log.debug(ctx, 'pep_api_data_obj_rename_pre')

#     # API name says data_obj, but it applies to both data and collections
#     # depending on 'oprType'.

#     # irods/lib/api/include/dataObjInpOut.h
#     RENAME_DATA_OBJ = 11
#     RENAME_COLL     = 12

#     if data_obj_rename_inp.srcDataObjInp.oprType == RENAME_DATA_OBJ:
#         return can_data_move(ctx, user.user_and_zone(ctx),
#                              str(data_obj_rename_inp.srcDataObjInp.objPath),
#                              str(data_obj_rename_inp.destDataObjInp.objPath))
#     elif data_obj_rename_inp.srcDataObjInp.oprType == RENAME_COLL:
#         return can_coll_move(ctx, user.user_and_zone(ctx),
#                              str(data_obj_rename_inp.srcDataObjInp.objPath),
#                              str(data_obj_rename_inp.destDataObjInp.objPath))


@policy.require()
def pep_api_data_obj_trim_pre(ctx: rule.Context,
                              instance_name: str,
                              rs_comm: object,
                              data_obj_inp: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_data_obj_trim_pre')
    return can_data_write(ctx, user.user_and_zone(ctx),
                          str(data_obj_inp.objPath))


@policy.require()
def pep_api_data_obj_truncate_pre(ctx: rule.Context,
                                  instance_name: str,
                                  rs_comm: object,
                                  data_obj_truncate_inp: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_data_obj_truncate_pre')
    return can_data_write(ctx, user.user_and_zone(ctx),
                          str(data_obj_truncate_inp.objPath))


@policy.require()
def pep_api_replica_truncate_pre(ctx: rule.Context,
                                 instance_name: str,
                                 rs_comm: object,
                                 data_obj_inp: object,
                                 json_output: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_replica_truncate_pre')
    return can_data_write(ctx, user.user_and_zone(ctx),
                          str(data_obj_inp.objPath))


@policy.require()
def pep_api_touch_pre(ctx: rule.Context,
                      instance_name: str,
                      rs_comm: object,
                      json_input: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_touch_pre')

    try:
        raw_input = bytes(json_input.get_bytes()) if json_input is not None else b''
    except Exception:
        raw_input = b''

    path = get_touch_logical_path(raw_input)
    if path is None:
        # Deny requests we cannot inspect, rather than letting them through unchecked.
        return policy.fail('Could not parse touch input')

    if not pathutil.is_canonical_logical_path(path):
        # The policy checks are based on the logical path, so non-canonical spellings
        # of a path could be used to bypass them.
        return policy.fail(f'Touch not allowed for non-canonical path <{path}>')

    # Touch can create a new (empty) data object, so only allow it in locations
    # where the user is allowed to create data objects.
    return can_data_create(ctx, user.user_and_zone(ctx), path)


# Disabled: caught by acDataDeletePolicy
# @policy.require()
# def pep_api_data_obj_unlink_pre(ctx, instance_name, rs_comm, data_obj_unlink_inp):
#     log.debug(ctx, 'pep_api_data_obj_unlink_pre')
#     return can_data_delete(ctx, user.user_and_zone(ctx),
#                            str(data_obj_unlink_inp.objPath))

# }}}
# Authorize metadata operations {{{

# Disabled: caught by py_acPreProcForModifyAVUMetadata
# @policy.require()
# def pep_api_mod_avu_metadata_pre(ctx, instance_name, rs_comm, mod_avumetadata_inp):
#     log.debug(ctx, 'pep_api_mod_avu_metadata_pre')
#     return can_meta_modify(ctx, actor, AvuOpr(mod_avumetadata_inp))


def can_meta_modify(ctx: rule.Context,
                    actor: str,
                    option: str,
                    obj_type: str,
                    obj_name: str,
                    attr: str,
                    value: str,
                    unit: str) -> policy.Succeed | policy.Fail:
    """Check whether a metadata modification is allowed.

    This policy applies both to regular metadata modifications (e.g. imeta add/set/rm)
    and to modifications using the atomic metadata operations API.

    :param ctx:      Combined type of a callback and rei struct
    :param actor:    User performing the modification
    :param option:   Metadata operation (add, set, rm, rmw, ...)
    :param obj_type: Type of the entity, as used by imeta (-d, -C, -R, -u)
    :param obj_name: Name of the entity (logical path for data objects and collections)
    :param attr:     Attribute name of the AVU
    :param value:    Value of the AVU
    :param unit:     Unit of the AVU

    :returns: Policy result indicating whether the modification is allowed
    """
    category = get_metadata_policy_category(obj_type, obj_name, attr, unit)

    if category is MetadataPolicyCategory.FOLDER_STATUS:
        # Research or deposit folder status change. Validate.
        error = get_folder_status_modification_error(option, unit)
        if error is not None:
            return policy.fail(error)

        if option in ['rm', 'rmw']:
            # A removal is handled as a transition to FOLDER (no status), which is validated
            # against the current status. Only allow it if it actually removes the current
            # status. Otherwise, the pre-transition actions (e.g. unlocking the folder) would be
            # performed while the catalog removes nothing and the folder keeps its status.
            # This matters in particular for the atomic metadata operations API, which silently
            # succeeds when removing a non-existent AVU. See get_folder_status_removal_error.
            current_status = folder.get_status(ctx, obj_name).value
            error = get_folder_status_removal_error(option, value, current_status)
            if error is not None:
                return policy.fail(error)

            option, value = 'set', ''

        x = policies_folder_status.can_set_folder_status_attr(ctx, actor, obj_name, value)
        if not x:
            return x

        return policies_folder_status.pre_status_transition(ctx, obj_name, x[0], x[1])

    elif category is MetadataPolicyCategory.SCHEDULED_ORG_METADATA:
        # Research or deposit organizational metadata.
        if user.is_rodsadmin(ctx, actor):
            return policy.succeed()

        if not is_scheduled_org_metadata_option_allowed(option):
            return policy.fail('Only "add" operations allowed on attribute')

        # The batch replication and revision jobs process these AVUs with rodsadmin
        # privileges and trust their values. Only allow values in exactly the format that
        # the ruleset itself uses, so that a user cannot block the jobs with a value that
        # cannot be parsed, or inject replication options. See
        # get_scheduled_org_metadata_value_error.
        error = get_scheduled_org_metadata_value_error(attr, value)
        if error is not None:
            return policy.fail(error)

        return policy.succeed()

    elif category is MetadataPolicyCategory.VAULT_STATUS:
        if not user.is_rodsadmin(ctx, actor):
            return policy.fail('No permission to change vault status')

        x = policies_datapackage_status.can_set_datapackage_status_attr(ctx, actor, obj_name, value)
        if not x:
            return x

        return policies_datapackage_status.pre_status_transition(ctx, obj_name, x[0], x[1])

    elif category is MetadataPolicyCategory.RESEARCH_USER_METADATA:
        # Research package metadata, set when saving the metadata form.
        # Allow if object is not locked.

        if (not folder.is_locked(ctx, obj_name)) or user.is_rodsadmin(ctx, actor):
            return policy.succeed()
        else:
            return policy.fail('Folder is locked')

    elif category is MetadataPolicyCategory.DATAREQUEST_STATUS:
        # Check if user is permitted to change the status
        if not user.is_rodsadmin(ctx, actor):
            return policy.fail('No permission to change datarequest status')

        # Datarequest status change. Validate.
        return policies_datarequest_status.can_set_datarequest_status(ctx, obj_name, value)

    else:
        # Allow metadata operations in general if they do not affect reserved
        # attributes.
        return policy.succeed()


# Policy for most AVU changes
@policy.require()
def py_acPreProcForModifyAVUMetadata(ctx: rule.Context,
                                     option: str,
                                     obj_type: str,
                                     obj_name: str,
                                     attr: str,
                                     value: str,
                                     unit: str) -> policy.Succeed | policy.Fail:
    return can_meta_modify(ctx, user.user_and_zone(ctx), option, obj_type, obj_name, attr, value, unit)


# Policy for AVU changes using the atomic metadata operations API
@policy.require()
def pep_api_atomic_apply_metadata_operations_pre(ctx: rule.Context,
                                                 instance_name: str,
                                                 rs_comm: object,
                                                 json_input: object,
                                                 json_output: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_atomic_apply_metadata_operations_pre')

    try:
        raw_input = bytes(json_input.get_bytes()) if json_input is not None else b''
    except Exception:
        raw_input = b''

    request = get_atomic_metadata_operations(raw_input)
    if request is None:
        # Deny requests we cannot inspect, rather than letting them through unchecked.
        return policy.fail('Could not parse atomic metadata operations input')

    if request.obj_type in ['-d', '-C'] and not pathutil.is_canonical_logical_path(request.obj_name):
        # The policy checks are based on the logical path, so non-canonical spellings
        # of a path could be used to bypass them.
        return policy.fail(f'Atomic metadata operations not allowed for non-canonical path <{request.obj_name}>')

    # Checking a folder status change also performs the pre-transition actions (e.g. unlocking
    # the folder), which are committed immediately. Since the operations are checked one by one,
    # a folder status change must be the only operation in the request. Otherwise its actions
    # could take place while the request is denied because of a later operation.
    # See get_atomic_folder_status_operations_error.
    error = get_atomic_folder_status_operations_error(request)
    if error is not None:
        return policy.fail(error)

    # Apply the same policy as for regular metadata modifications to each operation.
    actor = user.user_and_zone(ctx)
    for option, attr, value, unit in request.operations:
        x = can_meta_modify(ctx, actor, option, request.obj_type, request.obj_name, attr, value, unit)
        if not x:
            return x

    return policy.succeed()


# imeta mod
@policy.require()
def py_acPreProcForModifyAVUMetadata_mod(ctx: rule.Context,
                                         option: str,
                                         obj_type: str,
                                         obj_name: str,
                                         a_attr: str,
                                         a_value: str,
                                         a_unit: str,
                                         b_name: str,
                                         b_value: str,
                                         b_unit: str) -> policy.Succeed | policy.Fail:
    actor = user.user_and_zone(ctx)
    if user.is_rodsadmin(ctx, actor):
        return policy.succeed()

    if obj_type not in ['-d', '-C']:
        return policy.succeed()

    if pathutil.info(obj_name).space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT, pathutil.Space.VAULT]:
        return policy.fail('Metadata mod not allowed')

    return policy.succeed()


# imeta cp
@policy.require()
def py_acPreProcForModifyAVUMetadata_cp(ctx: rule.Context, option: str, t_src: str, t_dst: str, src: str, dst: str) -> policy.Succeed | policy.Fail:
    actor = user.user_and_zone(ctx)
    if user.is_rodsadmin(ctx, actor):
        return policy.succeed()

    if t_dst not in ['-d', '-C']:
        return policy.succeed()

    if pathutil.info(dst).space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT, pathutil.Space.VAULT]:
        # Prevent imeta cp. Previously this was blocked by a buggy policy.
        # We now block this explicitly in research & vault because the action is
        # too difficult to reliably validate w.r.t. for example folder status transitions,
        # and no rules make use of this code path.
        return policy.fail('Metadata copy not allowed')

    return policy.succeed()


def post_meta_modify(ctx: rule.Context,
                     option: str,
                     obj_type: str,
                     obj_name: str,
                     attr: str,
                     value: str,
                     unit: str) -> None:
    """Perform post conditions after a metadata modification.

    This is called after an AVU is added (option = 'add'), set (option = 'set')
    or removed (option = 'rm') in the research area or the vault, both for regular
    metadata modifications and for modifications using the atomic metadata operations
    API. Post conditions defined in folder.py and iiVaultTransitions.r are called here.

    :param ctx:      Combined type of a callback and rei struct
    :param option:   Metadata operation (add, set, rm, rmw, ...)
    :param obj_type: Type of the entity, as used by imeta (-d, -C, -R, -u)
    :param obj_name: Name of the entity (logical path for data objects and collections)
    :param attr:     Attribute name of the AVU
    :param value:    Value of the AVU
    :param unit:     Unit of the AVU
    """
    info = pathutil.info(obj_name)

    if attr == constants.IISTATUSATTRNAME and info.space in [pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT]:
        status = constants.research_package_state.FOLDER.value if option in ['rm', 'rmw'] else value
        policies_folder_status.post_status_transition(ctx, obj_name, str(user.user_and_zone(ctx)), status)
    elif info.space is pathutil.Space.VAULT:
        if attr == constants.IIVAULTSTATUSATTRNAME:
            policies_datapackage_status.post_status_transition(ctx, obj_name, str(user.user_and_zone(ctx)), value)
        if attr == constants.IIDEACCESSIONSTATUSATTRNAME:
            status = constants.vault_deaccession_state.ACTIVE.value if option in ['rm', 'rmw'] else value
            policies_deaccession_status.post_status_transition(ctx, obj_name, status)
        if attr.startswith(constants.UUORGMETADATAPREFIX) and attr != constants.IIARCHIVEATTRNAME:
            vault.update_archive(ctx, obj_name, attr)
    # Send emails after datarequest status transition if appropriate
    elif attr == datarequest.DATAREQUESTSTATUSATTRNAME and info.space is pathutil.Space.DATAREQUEST:
        policies_datarequest_status.post_status_transition(ctx, obj_name, value)


# This PEP is called after an AVU is added (option = 'add'), set (option =
# 'set') or removed (option = 'rm') in the research area or the vault.
@rule.make()
def py_acPostProcForModifyAVUMetadata(ctx: rule.Context,
                                      option: str,
                                      obj_type: str,
                                      obj_name: str,
                                      attr: str,
                                      value: str,
                                      unit: str) -> None:
    post_meta_modify(ctx, option, obj_type, obj_name, attr, value, unit)


# This PEP is called after the operations of a request to the atomic metadata operations
# API have been applied successfully. Post conditions are performed for each operation in
# order, in the same way as for the equivalent regular metadata modification.
@rule.make()
def pep_api_atomic_apply_metadata_operations_post(ctx: rule.Context,
                                                  instance_name: str,
                                                  rs_comm: object,
                                                  json_input: object,
                                                  json_output: object) -> None:
    log.debug(ctx, 'pep_api_atomic_apply_metadata_operations_post')

    try:
        raw_input = bytes(json_input.get_bytes()) if json_input is not None else b''
    except Exception:
        raw_input = b''

    request = get_atomic_metadata_operations(raw_input)
    if request is None:
        # Should not happen, since the pre-PEP denies requests that cannot be parsed.
        log.write(ctx, 'pep_api_atomic_apply_metadata_operations_post: could not parse atomic metadata operations input')
        return

    # Perform post conditions for all operations, even if one of them fails, since all
    # operations have already been applied. Report the first error afterwards.
    first_error = None
    for index, (option, attr, value, unit) in enumerate(request.operations):
        try:
            post_meta_modify(ctx, option, request.obj_type, request.obj_name, attr, value, unit)
        except Exception as e:
            log.write(ctx, f'pep_api_atomic_apply_metadata_operations_post: post conditions failed for operation {index} on <{request.obj_name}>: {e}')
            if first_error is None:
                first_error = e

    if first_error is not None:
        raise first_error
# }}}


# Authorize access control operations {{{

# ichmod
@policy.require()
def pep_api_mod_access_control_pre(ctx: rule.Context,
                                   instance_name: str,
                                   rs_comm: object,
                                   mod_access_control_inp: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_mod_access_control_pre')
    actor = user.user_and_zone(ctx)
    if user.is_rodsadmin(ctx, actor):
        return policy.succeed()

    path = str(mod_access_control_inp.path)
    if is_acl_modification_restricted_path(path):
        # Prevent ichmod in research and deposit space by normal users.
        return policy.fail(f'ACL modification not allowed for path <{path}>')

    return policy.succeed()


@policy.require()
def pep_api_atomic_apply_acl_operations_pre(ctx: rule.Context,
                                            instance_name: str,
                                            rs_comm: object,
                                            json_input: object,
                                            json_output: object) -> policy.Succeed | policy.Fail:
    log.debug(ctx, 'pep_api_atomic_apply_acl_operations_pre')
    actor = user.user_and_zone(ctx)
    if user.is_rodsadmin(ctx, actor):
        return policy.succeed()

    try:
        raw_input = bytes(json_input.get_bytes()) if json_input is not None else b''
    except Exception:
        raw_input = b''

    path = get_atomic_acl_operations_logical_path(raw_input)
    if path is None:
        # Deny requests we cannot inspect, rather than letting them through unchecked.
        return policy.fail('Could not parse atomic ACL operations input')

    if is_acl_modification_restricted_path(path):
        # Prevent ACL changes in research and deposit space by normal users.
        return policy.fail(f'Atomic ACL operations not allowed for path <{path}>')

    return policy.succeed()

# }}}


# ExecCmd {{{
@policy.require()
def py_acPreProcForExecCmd(ctx: rule.Context,
                           cmd: str,
                           args: str,
                           addr: str,
                           hint: str) -> policy.Succeed | policy.Fail:
    actor = user.user_and_zone(ctx)

    # No restrictions for rodsadmin and priv group.
    if user.is_rodsadmin(ctx, actor):
        return policy.succeed()

    if not (hint == addr == ''):
        return policy.fail('Disallowed hint/addr in execcmd')

    # This script copies data as rodsadmin. Only allow the copies that the vault and
    # deposit modules schedule for the actor.
    if cmd == vault_utils.COPY_TO_RESEARCH_SCRIPT:
        return can_execcmd_copy_to_research(ctx, actor, args)

    # This script changes ACLs as rodsadmin. Only allow the changes that the data
    # request module needs.
    if cmd == datarequest_permission_utils.TEMP_PERMISSION_SCRIPT:
        if config.enable_datarequest:
            return can_execcmd_datarequest_temp_permission(ctx, actor, args)
        else:
            return policy.fail("Cannot run DR module temp permission script because DR module has been disabled.")

    # This script changes the deaccession status of vault data packages as
    # rodsadmin. Only allow the requests that the vault deaccession module makes.
    if cmd == vault_deaccession_policy_utils.VAULT_DEACCESSION_SCRIPT:
        return can_execcmd_vault_deaccession(ctx, actor, args)

    # This script schedules archiving or unarchiving of vault data packages as
    # rodsadmin. Only allow the requests that the vault archive module makes.
    if cmd == vault_archive_policy_utils.VAULT_ARCHIVE_SCRIPT:
        if config.enable_data_package_archive:
            return can_execcmd_vault_archive(ctx, actor, args)
        else:
            return policy.fail("Cannot run vault archive script because data package archiving has been disabled.")

    # This script removes empty orphan vaults as rodsadmin.
    if cmd == vault_utils.REMOVE_EMPTY_ORPHAN_VAULT_SCRIPT:
        return can_execcmd_remove_empty_orphan_vault(ctx, actor, args)

    # Allow 'admin-*' scripts, if first arg is the actor username&zone.
    if cmd.startswith('admin-'):
        if args == str(actor) or args.startswith(str(actor) + ' '):
            return policy.succeed()
        else:
            return policy.fail('Actor not given as first arg to admin- execcmd')

    return policy.fail('No execcmd privileges for this command')


def can_execcmd_copy_to_research(ctx: rule.Context,
                                 actor: user.User,
                                 args: str) -> policy.Succeed | policy.Fail:
    """Check a copy-to-research request via msiExecCmd.

    Looks up the facts that need iRODS and passes them to the logic in
    vault_utils. This runs as the actor, so the lookups match those in
    api_vault_copy_to_research and api_deposit_copy_data_package.

    :param ctx:   Combined type of a callback and rei struct
    :param actor: User running msiExecCmd
    :param args:  Arguments passed to msiExecCmd

    :returns: Policy result
    """
    try:
        request = vault_utils.parse_copy_to_research_args(args, str(actor))
    except ValueError as e:
        return policy.fail(f'Invalid copy-to-research request: {e}')

    try:
        _, _, origin_group, _ = pathutil.info(request.origin)
        _, _, target_group, _ = pathutil.info(request.target)
        target_parent, _ = pathutil.chop(request.target)
        origin_category = groups.group_category(ctx, origin_group)

        target_exists = collection.exists(ctx, request.target)
        target_parent_exists = collection.exists(ctx, target_parent)
        facts = vault_utils.CopyToResearchFacts(
            origin_readable=collection.exists(ctx, request.origin),
            actor_is_origin_datamanager=(origin_category != ''
                                         and groups.user_is_datamanager(ctx, origin_category, str(actor))),
            target_group_role=groups.user_role(ctx, str(actor), target_group),
            target_exists=target_exists,
            target_parent_exists=target_parent_exists,
            target_locked=target_exists and meta_form.get_coll_lock_count(ctx, request.target) > 0,
            target_parent_locked=target_parent_exists and meta_form.get_coll_lock_count(ctx, target_parent) > 0,
            target_has_data=target_exists and not collection.is_empty(ctx, request.target))
    except Exception as e:
        return policy.fail(f'Could not check copy-to-research request: {e}')

    reason = vault_utils.copy_to_research_denial_reason(request, str(actor), facts)
    if reason is None:
        return policy.succeed()
    else:
        return policy.fail(f'Copy to research not allowed: {reason}')


def can_execcmd_datarequest_temp_permission(ctx: rule.Context,
                                            actor: user.User,
                                            args: str) -> policy.Succeed | policy.Fail:
    """Check a temporary data request permission change via msiExecCmd.

    Looks up the facts that need iRODS and passes them to the logic in
    datarequest_permission_utils. This runs as the actor, so the role lookups
    are the same as those in the data request API functions.

    :param ctx:   Combined type of a callback and rei struct
    :param actor: User running msiExecCmd
    :param args:  Arguments passed to msiExecCmd

    :returns: Policy result
    """
    try:
        request = datarequest_permission_utils.parse_temp_permission_args(args, str(actor))
    except ValueError as e:
        return policy.fail(f'Invalid data request permission change: {e}')

    try:
        status = datarequest.status_get(ctx, request.request_id).value
        roles = datarequest.datarequest_roles_get(ctx, request.request_id)
        target = user.from_str(ctx, request.target)
        target_is_dac_member = user.is_member_of(ctx, datarequest.GROUP_DAC, target)
        target_is_owner = datarequest.datarequest_owner_get(ctx, request.request_id) == target.name
    except Exception as e:
        return policy.fail(f'Could not check data request permission change: {e}')

    reason = datarequest_permission_utils.temp_permission_denial_reason(
        request, roles, status, target_is_dac_member, target_is_owner)
    if reason is not None:
        return policy.fail(f'Data request permission change not allowed: {reason}')

    return policy.succeed()


def can_execcmd_vault_deaccession(ctx: rule.Context,
                                  actor: user.User,
                                  args: str) -> policy.Succeed | policy.Fail:
    """Check a vault data package deaccession request via msiExecCmd.

    Looks up the facts that need iRODS and passes them to the logic in
    vault_deaccession_policy_utils. This runs as the actor, so the lookups are the
    same as those in request_deaccession_status_transition.

    :param ctx:   Combined type of a callback and rei struct
    :param actor: User running msiExecCmd
    :param args:  Arguments passed to msiExecCmd

    :returns: Policy result
    """
    import vault_deaccession

    try:
        request = vault_deaccession_policy_utils.parse_vault_deaccession_args(args, str(actor))
    except ValueError as e:
        return policy.fail(f'Invalid vault deaccession request: {e}')

    try:
        category = groups.group_category(ctx, request.vault_group)
        actor_is_datamanager = groups.user_is_datamanager(ctx, category, str(actor))
        actor_is_admin = admin.is_admin(ctx, actor.name)
        transition_pending = vault_deaccession.is_transition_pending(
            ctx, collection.id_from_name(ctx, request.coll))
        current_status = vault_deaccession.vault_deaccession_status(ctx, request.coll)
        transition_legal = policies_deaccession_status.can_transition_deaccession_status(
            ctx, request.coll, current_status, constants.vault_deaccession_state(request.status))
    except Exception as e:
        return policy.fail(f'Could not check vault deaccession request: {e}')

    reason = vault_deaccession_policy_utils.vault_deaccession_denial_reason(
        request, actor_is_datamanager, actor_is_admin, transition_pending, transition_legal)
    if reason is not None:
        return policy.fail(f'Vault deaccession request not allowed: {reason}')

    return policy.succeed()


def can_execcmd_vault_archive(ctx: rule.Context,
                              actor: user.User,
                              args: str) -> policy.Succeed | policy.Fail:
    """Check a vault data package archive or unarchive request via msiExecCmd.

    Looks up the facts that need iRODS and passes them to the logic in
    vault_archive_policy_utils. This runs as the actor, so the lookups are the
    same as those in api_vault_archive and api_vault_extract.

    :param ctx:   Combined type of a callback and rei struct
    :param actor: User running msiExecCmd
    :param args:  Arguments passed to msiExecCmd

    :returns: Policy result
    """
    # Only imported when data package archiving is enabled (see __init__.py).
    import vault_archive

    try:
        request = vault_archive_policy_utils.parse_vault_archive_args(args, str(actor))
    except ValueError as e:
        return policy.fail(f'Invalid vault archive request: {e}')

    try:
        category = groups.group_category(ctx, request.vault_group)
        actor_is_datamanager = groups.user_is_datamanager(ctx, category, str(actor))
        archival_status = vault_archive.vault_archival_status(ctx, request.coll) or None
        archivable = (request.action == vault_archive_policy_utils.ACTION_ARCHIVE
                      and vault_archive.vault_archivable(ctx, request.coll))
    except Exception as e:
        return policy.fail(f'Could not check vault archive request: {e}')

    reason = vault_archive_policy_utils.vault_archive_denial_reason(
        request, actor_is_datamanager, archival_status, archivable)
    if reason is not None:
        return policy.fail(f'Vault archive request not allowed: {reason}')

    return policy.succeed()


def can_execcmd_remove_empty_orphan_vault(ctx: rule.Context,
                                          actor: user.User,
                                          args: str) -> policy.Succeed | policy.Fail:
    """Check whether an actor may remove an empty orphan vault via msiExecCmd.

    Unlike uuGroupPolicyCanGroupRemove, this cannot check for group manager
    status, since the research group is already removed. It checks rodsadmin
    status or priv-group-add membership instead, along with the vault name,
    group and base group existence, and whether the vault collection is empty.

    :param ctx:   Combined type of a callback and rei struct
    :param actor: User running msiExecCmd
    :param args:  Arguments passed to msiExecCmd

    :returns: Policy result
    """
    try:
        request = vault_utils.parse_remove_empty_orphan_vault_args(args, str(actor))
    except ValueError as e:
        return policy.fail(f'Invalid remove-empty-orphan-vault request: {e}')

    try:
        actor_is_rodsadmin = user.is_rodsadmin(ctx, actor)
        actor_has_priv_group_add = user.is_member_of(ctx, "priv-group-add", actor)
        vault_name_valid = request.vault.startswith("vault-") and yoda_names.is_valid_groupname(request.vault)
        vault_group_exists = group.exists(ctx, request.vault)
        base_group_exists = request.vault != ctx.uuGetBaseGroup(request.vault, '')['arguments'][1]
        vault_coll_empty = collection.is_empty(ctx, f"/{user.zone(ctx)}/home/{request.vault}")

        facts = vault_utils.RemoveEmptyOrphanVaultFacts(
            actor_is_rodsadmin=actor_is_rodsadmin,
            actor_has_priv_group_add=actor_has_priv_group_add,
            vault_name_valid=vault_name_valid,
            vault_group_exists=vault_group_exists,
            base_group_exists=base_group_exists,
            vault_coll_empty=vault_coll_empty)
    except Exception as e:
        return policy.fail(f'Removing empty orphan vault failed: {e}')

    reason = vault_utils.remove_empty_orphan_vault_denial_reason(facts)
    if reason is None:
        return policy.succeed()
    else:
        return policy.fail(f'Remove empty orphan vault not allowed: {reason}')


@rule.make()
def pep_resource_modified_post(ctx: rule.Context,
                               instance_name: str,
                               _ctx: rule.Context,
                               out: str) -> None:
    if not should_resource_trigger_policies(config, instance_name):
        return

    path = _ctx.map()['logical_path']
    zone = _ctx.map()['user_rods_zone']
    username = _ctx.map()['user_user_name']
    info = pathutil.info(path)

    if not should_resource_be_replication_exempt(config, instance_name):
        for resource in config.resource_replica:
            replication.replicate_asynchronously(ctx, path, instance_name, resource)

    try:
        # Import metadata if a metadata JSON file was changed.
        # Example matches:
        # "/tempZone/home/research-any/possible/path/to/yoda-metadata.json"
        # "/tempZone/home/deposit-any/deposit[123]/yoda-metadata.json"
        # "/tempZone/home/vault-any/possible/path/to/yoda-metadata[123][1].json"
        # "/tempZone/home/datamanager-category/vault-path/to/yoda-metadata.json"
        prefix, suffix = map(re.escape, pathutil.chopext(constants.IIJSONMETADATA))
        if ((info.space in (pathutil.Space.RESEARCH, pathutil.Space.DEPOSIT, pathutil.Space.DATAMANAGER)
                and pathutil.basename(info.subpath) == constants.IIJSONMETADATA)
            or (info.space is pathutil.Space.VAULT
                # Vault jsons have a [timestamp] in the file name.
                and re.match(rf'{prefix}\[[^/]+\]\.{suffix}$', pathutil.basename(info.subpath)))):
            # Path is a metadata file, ingest.
            log.write(ctx, f'metadata JSON <{path}> modified by {username}, ingesting')
            ctx.rule_meta_modified_post(path, username, zone)
        elif (info.space is pathutil.Space.DATAREQUEST
              and pathutil.basename(info.subpath) == datarequest.DATAREQUEST + datarequest.JSON_EXT):
            request_id = pathutil.dirname(info.subpath)
            log.write(ctx, f'datarequest JSON <{path}> modified by {username}, ingesting')
            datarequest.datarequest_sync_avus(ctx, request_id)

    except Exception as e:
        # The rules on metadata are run synchronously and could fail.
        # Log errors, but continue with revisions.
        log.write(ctx, 'rule_meta_modified_post failed: ' + str(e))

    revisions.resource_modified_post_revision(ctx, instance_name, zone, path)

    if config.enable_async_checksum:
        # Base64 encode the path.
        encoded_path = base64.b64encode(path.encode()).decode()
        # Calculate and verify checksum of data object.
        ctx.delayExec(
            f"<PLUSET>{config.async_checksum_delay_time}s</PLUSET><INST_NAME>irods_rule_engine_plugin-irods_rule_language-instance</INST_NAME>",
            f"rule_verify_checksum('{encoded_path}')",
            "")


@rule.make()
def py_acPostProcForObjRename(ctx: rule.Context, src: str, dst: str) -> None:
    # Update ACLs to give correct group ownership when an object is moved into
    # a different research- or grp- collection.
    info = pathutil.info(dst)
    if info.space is pathutil.Space.RESEARCH or info.group.startswith(constants.IIGRPPREFIX):
        if len(info.subpath) and info.group != pathutil.info(src).group:
            ctx.uuEnforceGroupAcl(dst)


@rule.make(inputs=[0, 1, 2, 3, 4, 5, 6], outputs=[2])
def pep_resource_resolve_hierarchy_pre(ctx: rule.Context,
                                       resource: str,
                                       _ctx: rule.Context,
                                       out: str,
                                       operation: str,
                                       host: str,
                                       parser: str,
                                       vote: str) -> str | None:
    if not config.arb_enabled or operation != "CREATE":
        return None

    arb_data = arb_data_manager.ARBDataManager()
    arb_status = arb_data.get(ctx, resource)

    if arb_status == constants.arb_status.FULL:
        return "read=1.0;write=0.0"
    else:
        return "read=1.0;write=1.0"


# Pre-authentication PEPs {{{

# Keep track of whether the pre-authentication checks have already
# passed for this session. In that case, we don't have to check
# again.
auth_session_checks_passed = False


# This PEP is invoked for the legacy native authentication API (#703, AUTH_REQUEST_AN),
# which a client calls to obtain a challenge before it sends its response (#704).
# Clients that use this API include Davrods (via clientLoginWithPassword), go-irodsclient
# and GoCommands (for native authentication, and after obtaining a temporary password with
# PAM authentication), python-irodsclient if legacy authentication has been forced, and
# clients built against iRODS versions older than 4.3. It is not invoked for authentication
# using the authentication framework (#110000).
#
# The request does not contain a user name. The related pep_api_auth_response_pre PEP in
# uuPolicies.r verifies that the user in the response matches the proxy user.
@policy.require()
def pep_api_auth_request_pre(ctx: rule.Context,
                             instance_name: str,
                             comm: dict,
                             request: object) -> policy.Succeed | policy.Fail:
    return check_and_log_auth_session(ctx, 'p1')


# This PEP is invoked for the authentication framework API (#110000, AUTHENTICATION_APN),
# which is the default authentication API of iCommands and other clients built against
# iRODS 4.3 or later, and of python-irodsclient for iRODS 4.3 or later. It is invoked once
# for each step of the authentication flow, for all authentication schemes (e.g. native,
# pam_password), and also for the anonymous user. A consumer also calls this API on the
# provider over a server-to-server connection to forward PAM password checks.
@policy.require()
def pep_api_authenticate_pre(ctx: rule.Context,
                             instance_name: str,
                             comm: dict,
                             request: object,
                             response: object) -> policy.Succeed | policy.Fail:
    # Verify that proxy user matches auth user. We want to check this
    # for every request. Therefore we run this check before the session checks,
    # which only run until they have passed once.
    proxy_user_data = session_vars.get_map(ctx.rei)['proxy_user']
    startup_proxyuser = proxy_user_data['user_name']
    startup_proxyzone = proxy_user_data['irods_zone']
    (auth_user, auth_zone, auth_scheme, auth_operation) = get_auth_request_data(request)
    if ((startup_proxyuser != auth_user or startup_proxyzone != auth_zone)
            and not is_forwarded_pam_auth_request(proxy_user_data, auth_scheme, auth_operation)):
        error_message = 'pep_api_authenticate_pre:' \
                        f' startup_proxy[{startup_proxyuser}#{startup_proxyzone}]' \
                        f' does not match auth_user[{auth_user}#{auth_zone}]' \
                        f' DENIED (AN 110000)'
        log.write(ctx, error_message)
        return policy.fail('startup_proxy must match authenticating user')

    return check_and_log_auth_session(ctx, 'p2')


def check_and_log_auth_session(ctx: rule.Context, pep_label: str) -> policy.Succeed | policy.Fail:
    """Run the checks that apply to every new session, regardless of which
       authentication API the client uses, and logs it if it succeeds.

    :param ctx:       Combined type of a callback and rei struct
    :param pep_label: Label of the calling PEP, for log messages

    :returns: Policy result
    """
    global auth_session_checks_passed

    if auth_session_checks_passed:
        return policy.succeed()

    session_map = session_vars.get_map(ctx.rei)
    refusal_reason = get_session_refusal_reason(ctx, session_map)
    if refusal_reason is not None:
        log.write(ctx, refusal_reason)
        return policy.fail(refusal_reason)

    auth_session_checks_passed = True

    (user_name, zone_name) = user.user_and_zone(ctx)
    client_address = session_map['connection']['client_address']
    client_desc = format_client_description(session_map['connection']['option'])
    log.write(ctx, f'{{{user_name}#{zone_name}}} Agent process started from {client_address} [{pep_label}] ({client_desc})',
              print_module=False)

    return policy.succeed()


def get_auth_request_data(request: object) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """Get the user that authenticates from an authentication framework (API 110000) request,
       as well as the authentication scheme and operation.

    :param request: JSON request sent by the client, in the format passed by the PREP

    :returns: Tuple of user name, zone name, authentication scheme and authentication operation.
              These are all None if we cannot determine the user name and zone name. Scheme and
              operation can also be None individually if we cannot determine them.
    """
    try:
        request_json = jsonutil.fast_parse(bytes(request.get_bytes()).decode('utf-8'))
        user_name = request_json['user_name']
        zone_name = request_json['zone_name']
        scheme = request_json.get('scheme')
        operation = request_json.get('next_operation')
    except (jsonutil.ParseError, ValueError, KeyError, TypeError, AttributeError):
        return (None, None, None, None)

    if not isinstance(user_name, str) or not isinstance(zone_name, str):
        return (None, None, None, None)

    if not isinstance(scheme, str):
        scheme = None
    if not isinstance(operation, str):
        operation = None

    return user_name, zone_name, scheme, operation


# }}}


@rule.make(inputs=[0, 1, 2, 3, 4], outputs=[])
def pep_database_gen_query_pre(ctx: rule.Context,
                               dbtype: str,
                               _ctx: rule.Context,
                               results: str,
                               genquery_inp: object,
                               genquery_out: object) -> None:
    if not is_safe_genquery_inp(genquery_inp):
        # We can't use log here, because the REI is not (always) available.
        print("Refused unsafe query: " + str(genquery_inp))
        ctx.msiOprDisallowed()


@policy.require()
def pep_api_phy_path_reg_pre(ctx: rule.Context,
                             instance_name: str,
                             rs_comm: object,
                             data_object: object) -> policy.Succeed | policy.Fail:
    # This policy blocks mounting and unmounting collections on the zone,
    # e.g. mounting structured tar files or physical volumes using
    # "imcoll -m". It also blocks creation of collection soft links.
    # This is disabled as part of application hardening, since these operations are
    # not used in any legitimate feature and involve potential security risks.
    log.debug(ctx, f'check phy_path_reg_pre for <{data_object.objPath}>')
    return policy.fail('Mounting, soft linking or unmounting collections on the server is not allowed.')


def pep_api_exec_rule_expression_pre(rule_args, callback, rei):
    """prevents direct Python rule execution via EXEC_RULE_EXPRESSION_AN 1206"""
    proxy_user = rei.rsComm.proxyUser.userName
    proxy_zone = rei.rsComm.proxyUser.rodsZone
    for ut in genquery.Query(callback, 'USER_TYPE', conditions=f"USER_NAME = '{proxy_user}' and USER_ZONE = '{proxy_zone}'"):
        user_type = ut
    if user_type != "rodsadmin":
        debugging_string = 'pep_api_exec_rule_expression_pre:' \
                           f' prevented [{proxy_user}#{proxy_zone}({user_type})]' \
                           f' from calling rcExecRuleExpression (AN 1206)'
        callback.writeLine('serverLog', debugging_string)
        callback.msiExit('-169000', 'rcExecRuleExpression is not allowed')  # SYS_NOT_ALLOWED


def pep_api_sub_struct_file_get_pre(rule_args, callback, rei):
    """prevents manual get of a subfile via SUB_STRUCT_FILE_GET_AN 657"""
    client_user = rei.rsComm.clientUser.userName
    client_zone = rei.rsComm.clientUser.rodsZone
    subfile = rule_args[2].subFilePath
    debugging_string = f'pep_api_sub_struct_file_get_pre:' \
        f' prevented [{client_user}#{client_zone}]' \
        f' from getting a subfile[{subfile}]'
    callback.writeLine('serverLog', debugging_string)
    callback.msiExit('-169000', 'getting a subfile is not allowed')  # SYS_NOT_ALLOWED


def pep_api_sub_struct_file_put_pre(rule_args, callback, rei):
    """prevents manual put of a subfile via SUB_STRUCT_FILE_PUT_AN 658"""
    client_user = rei.rsComm.clientUser.userName
    client_zone = rei.rsComm.clientUser.rodsZone
    subfile = rule_args[2].subFilePath
    debugging_string = f'pep_api_sub_struct_file_put_pre:' \
        f' prevented [{client_user}#{client_zone}]' \
        f' from putting a subfile[{subfile}]'
    callback.writeLine('serverLog', debugging_string)
    callback.msiExit('-169000', 'putting a subfile is not allowed')  # SYS_NOT_ALLOWED


def pep_api_bulk_data_obj_reg_pre(rule_args, callback, rei):
    """prevents bulk registration via BULK_DATA_OBJ_REG_AN 688"""
    client_user = rei.rsComm.clientUser.userName
    client_zone = rei.rsComm.clientUser.rodsZone
    debugging_string = f'pep_api_bulk_data_obj_reg_pre:' \
        f' prevented [{client_user}#{client_zone}]' \
        f' from bulk registering files'
    callback.writeLine('serverLog', debugging_string)
    callback.msiExit('-169000', 'rcBulkDataObjReg is not allowed')  # SYS_NOT_ALLOWED


def pep_database_reg_user_re_pre(rule_args, callback, rei):
    """prevents custom groupadmin payload via USER_ADMIN_AN 714"""
    api_index = str(rei.rsComm.apiInx)
    user_type = str(rule_args[3].userType)
    if api_index == "714" and user_type == "rodsadmin":
        callback.msiExit('-169000', 'Custom groupadmin payload not allowed.')  # SYS_NOT_ALLOWED


@policy.require()
def pep_api_struct_file_ext_and_reg_pre(ctx: rule.Context,
                                        instance_name: str,
                                        rs_comm: object,
                                        inp: object) -> policy.Succeed | policy.Fail:
    # This policy blocks extracting tar files using ibun -x
    return policy.fail('Extracting structured files is not allowed')


@policy.require()
def pep_api_sync_mounted_coll_pre(ctx: rule.Context,
                                  instance_name: str,
                                  rs_comm: object,
                                  data_object: object) -> policy.Succeed | policy.Fail:
    # This policy blocks synchronizing mounted collections on the zone,
    # e.g. synchronizing mounted tar files using
    # "imcoll -s".
    # This is disabled as part of application hardening, since this these operations are
    # not used in any legitimate feature and involve potential security risks.
    log.debug(ctx, f'check sync_mounted_coll_pre for <{data_object.objPath}>')
    return policy.fail("Synchronizing mounted collections on the server is not allowed.")


# Structured file (tar/zip) APIs {{{
# Hardening: the structured file APIs below are only allowed when the proxy user is a
# rodsadmin in the local zone. This covers server-to-server connections (iRODS forwards
# some of these calls internally to the server hosting the resource) and rodsadmin clients,
# and denies direct calls by regular users.
#
# Structured file APIs that are blocked unconditionally are handled by separate PEPs:
# struct_file_ext_and_reg, sub_struct_file_get and sub_struct_file_put.

def _require_privileged_proxy_user(ctx: rule.Context, api_name: str) -> policy.Succeed | policy.Fail:
    proxy_user_data = session_vars.get_map(ctx.rei).get('proxy_user', {})
    if is_privileged_proxy_user(proxy_user_data):
        return policy.succeed()

    return policy.fail(f'{api_name} is not allowed')


@policy.require()
def pep_api_struct_file_extract_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Struct file extract')


@policy.require()
def pep_api_struct_file_sync_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Struct file sync')


@policy.require()
def pep_api_struct_file_bundle_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    # Note: this also blocks "ibun -c" for regular users.
    return _require_privileged_proxy_user(ctx, 'Struct file bundle')


@policy.require()
def pep_api_unbun_and_reg_phy_bunfile_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Unbundle and register physical bundle file')


@policy.require()
def pep_api_sub_struct_file_create_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file create')


@policy.require()
def pep_api_sub_struct_file_open_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file open')


@policy.require()
def pep_api_sub_struct_file_read_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file read')


@policy.require()
def pep_api_sub_struct_file_write_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file write')


@policy.require()
def pep_api_sub_struct_file_close_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file close')


@policy.require()
def pep_api_sub_struct_file_lseek_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file lseek')


@policy.require()
def pep_api_sub_struct_file_stat_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file stat')


@policy.require()
def pep_api_sub_struct_file_truncate_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file truncate')


@policy.require()
def pep_api_sub_struct_file_rename_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file rename')


@policy.require()
def pep_api_sub_struct_file_unlink_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file unlink')


@policy.require()
def pep_api_sub_struct_file_mkdir_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file mkdir')


@policy.require()
def pep_api_sub_struct_file_rmdir_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file rmdir')


@policy.require()
def pep_api_sub_struct_file_opendir_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file opendir')


@policy.require()
def pep_api_sub_struct_file_readdir_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file readdir')


@policy.require()
def pep_api_sub_struct_file_closedir_pre(ctx: rule.Context, *args: Any) -> policy.Succeed | policy.Fail:
    return _require_privileged_proxy_user(ctx, 'Sub struct file closedir')

# }}}


pep_api_authenticate_post_checked_config = False


@policy.require()
def pep_api_authenticate_post(ctx: rule.Context,
                              *args: Any) -> policy.Succeed | policy.Fail:
    global pep_api_authenticate_post_checked_config

    if not pep_api_authenticate_post_checked_config:
        configuration_errors = config.get_configuration_errors()
        if len(configuration_errors) > 0:
            log.write(ctx, "The ruleset configuration file has errors: " + str(configuration_errors))
        pep_api_authenticate_post_checked_config = True

    return policy.succeed()
# }}}
# }}}
