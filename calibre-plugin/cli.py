#!/usr/bin/env python3
# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later

'''
Command line version of the activation part of the plugin's settings window
(config.py), for servers without a desktop, such as Calibre-Web-Automated:

    calibre-debug -r "ACSM Input" -- status

This file is part of a modified copy of the ACSM Input Plugin by Leseratte10,
https://github.com/Leseratte10/acsm-calibre-plugin
'''

from __future__ import print_function

import argparse
import contextlib
import getpass
import os
import shutil
import sys
import tempfile
import traceback
import zipfile

from lxml import etree

from . import libadobe
from . import libadobeAccount
from . import libadobeFulfill


PROG = 'calibre-debug -r "ACSM Input" --'
ACCOUNT_FILES = ("devicesalt", "device.xml", "activation.xml")


class CLIError(Exception):
    pass


def adNS(tag):
    return '{%s}%s' % ('http://ns.adobe.com/adept', tag)


def account_info():
    # type: () -> str|None
    # Describes the authorization in the current account folder. Returns None if
    # there is none, and raises CLIError if there is one that can't be used.
    if not os.path.exists(libadobe.get_activation_xml_path()):
        return None

    try:
        container = etree.parse(libadobe.get_activation_xml_path(), libadobe.safe_xml_parser())
        device = etree.parse(libadobe.get_device_path(), libadobe.safe_xml_parser())

        if container.find(adNS("activationToken")) is None:
            raise CLIError("The authorization is corrupted (activationToken missing).")

        bytebooks = libadobeFulfill.is_bytebooks_account()
        if libadobeFulfill.getDecryptedCert(None, bytebooks) is None:
            raise CLIError("The authorization is corrupted (failed to decrypt pkcs12).")

        vendor = "ByteBooks" if bytebooks else "Adobe"
        username = container.find("./%s/%s" % (adNS("credentials"), adNS("username")))
        if username is None:
            who = "an anonymous %s ID" % vendor
        else:
            who = "%s ID %s" % (vendor, username.text)

        text = "Authorized with %s on device %s." % (who, device.findtext(adNS("deviceName")))
    except CLIError:
        raise
    except Exception as err:
        raise CLIError("The authorization is corrupted: %s" % err)

    if not bytebooks:
        text += ("\nThis is an old Adobe-format authorization. Some stores will refuse it, and the plugin's"
                 "\nauthor says to re-authorize with a ByteBooks ID ('remove', then 'login').")
    return text


def require_no_authorization():
    if os.path.exists(libadobe.get_activation_xml_path()):
        raise CLIError("There is already an authorization. See 'status', and 'remove' it first to replace it.")


@contextlib.contextmanager
def staged_account(account_folder):
    # Points the plugin at an empty folder next to the account folder. The yielded
    # function installs the three files that were created there, so that a failed
    # attempt changes nothing.
    staging = tempfile.mkdtemp(prefix="new_authorization_", dir=os.path.dirname(os.path.abspath(account_folder)))
    state = {"keep": False}

    def install():
        state["keep"] = True    # if this fails, the new files must survive
        files = []
        for name in ACCOUNT_FILES:
            with open(os.path.join(staging, name), "rb") as f:
                files.append((os.path.join(account_folder, name), f.read()))
        libadobe.write_files_atomically(files)
        state["keep"] = False

    libadobe.update_account_path(staging)
    try:
        yield install
    finally:
        libadobe.update_account_path(account_folder)
        if state["keep"]:
            print("The new authorization couldn't be saved. Its files are in " + staging, file=sys.stderr)
        else:
            shutil.rmtree(staging, ignore_errors=True)


def check(result, what):
    success, response = result
    if success is False:
        raise CLIError("%s: %s" % (what, response))


def create_authorization(account_folder, acc_type, mail, passwd, cert_bb=None, cert_adobe=None):
    with staged_account(account_folder) as install:
        libadobe.createDeviceKeyFile()
        libadobeAccount.createDeviceFile(False, 0)
        print("Creating the user ...")
        check(libadobeAccount.createUser(0, cert_bb, cert_adobe), "Couldn't create the user")
        print("Signing in ...")
        check(libadobeAccount.signIn(acc_type, mail, passwd), "Login unsuccessful")
        print("Activating the device ...")
        check(libadobeAccount.activateDevice(0, None), "Couldn't activate the device")
        if libadobeFulfill.getDecryptedCert(None, libadobeFulfill.is_bytebooks_account()) is None:
            raise CLIError("The new authorization can't be decrypted, so it wasn't saved.")
        install()


def to_text(value):
    # Python 2 returns bytes for command line arguments and typed input
    if isinstance(value, bytes):
        return value.decode(sys.stdin.encoding or "utf-8")
    return value


def read_password():
    # Never taken from the command line, where other users and shell history see it
    if sys.stdin.isatty():
        passwd = getpass.getpass("Password: ")
    else:
        passwd = sys.stdin.readline().rstrip("\r\n")
    return to_text(passwd)


def read_credentials(email):
    mail = to_text(email)
    passwd = read_password()
    if not mail or not passwd:
        raise CLIError("The email address and the password can't be empty.")
    # Both lengths are packed into a single byte in the sign-in request
    if len(mail.encode("utf-8")) > 0xFF or len(passwd.encode("utf-8")) > 0xFF:
        raise CLIError("Email addresses or passwords longer than 255 bytes aren't supported.")
    return mail, passwd


def export_backup(path, force=False):
    # The zip holds the private key, so only its owner may read it
    flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if force else os.O_EXCL)
    flags |= getattr(os, "O_BINARY", 0)
    sources = [libadobe.get_devkey_path(), libadobe.get_device_path(), libadobe.get_activation_xml_path()]
    for source in sources:
        if not os.path.isfile(source):
            raise CLIError("There is no complete authorization to export.")
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as err:
        raise CLIError("Can't create %s: %s (--force overwrites a file)" % (path, err.strerror))
    with os.fdopen(fd, "wb") as f:
        with zipfile.ZipFile(f, "w") as backup:
            for name, source in zip(ACCOUNT_FILES, sources):
                backup.write(source, name)


def import_backup(account_folder, path):
    files = {}
    try:
        with zipfile.ZipFile(path, "r") as backup:
            for name in ACCOUNT_FILES:
                files[name] = backup.read(name)
    except KeyError:
        raise CLIError("Can't find device.xml, activation.xml and devicesalt in this ZIP.")
    except (IOError, OSError, zipfile.BadZipfile) as err:
        raise CLIError("Can't read %s: %s" % (path, err))

    for name in ("device.xml", "activation.xml"):
        try:
            doctype = etree.fromstring(files[name], libadobe.safe_xml_parser()).getroottree().docinfo.doctype
        except etree.XMLSyntaxError:
            raise CLIError("%s in this ZIP isn't valid XML." % name)
        if doctype:
            raise CLIError("%s in this ZIP has an invalid format." % name)

    with staged_account(account_folder) as install:
        libadobe.write_account_files(files["devicesalt"], files["device.xml"], files["activation.xml"])
        libadobeAccount.changeDeviceVersion(0, onlyIfUnknown=True)
        account_info()      # raises if it can't be used
        install()


def cmd_status(args, account_folder):
    print(account_info() or "Not authorized for any ID.")
    print("Account folder: " + account_folder)


def cmd_login(args, account_folder):
    require_no_authorization()
    types, cert_bb, cert_adobe = libadobeAccount.getAuthMethodsAndCert()
    ids, names = types[0], types[1]
    if not ids:
        raise CLIError("The server didn't offer any ID provider.")
    provider = args.provider or ids[0]
    if provider not in ids:
        raise CLIError("Unknown provider. Available: " +
                       ", ".join("%s (%s)" % (i, n) for i, n in zip(ids, names)))
    print("ID provider: %s (%s)" % (names[ids.index(provider)], provider))
    mail, passwd = read_credentials(args.email)
    create_authorization(account_folder, provider, mail, passwd, cert_bb, cert_adobe)
    print(account_info())
    print("Now make a backup with 'export'. It restores this activation without using up another one.")


def cmd_anonymous(args, account_folder):
    require_no_authorization()
    create_authorization(account_folder, "anonymous", "", "")
    print(account_info())
    print("Make a backup with 'export' now. Without it, losing this authorization loses its books.")


def cmd_link_anonymous(args, account_folder):
    if account_info() is None:
        raise CLIError("There is no authorization to link.")
    activation = etree.parse(libadobe.get_activation_xml_path(), libadobe.safe_xml_parser())
    if activation.find("./%s/%s" % (adNS("credentials"), adNS("username"))) is not None:
        raise CLIError("This authorization already belongs to an ID.")
    print("This links the anonymous authorization to a ByteBooks ID for good. It only works once per ID,")
    print("and only with an ID that has never been used with any Digital Editions install.")
    confirm(args.yes)
    mail, passwd = read_credentials(args.email)
    check(libadobeAccount.convertAnonAuthToAccount(mail, passwd), "Couldn't link the authorization")
    print(account_info())


def cmd_import(args, account_folder):
    require_no_authorization()
    import_backup(account_folder, args.file)
    print(account_info())


def cmd_export(args, account_folder):
    export_backup(args.file, args.force)
    print("Saved %s. It contains your private key, so keep it safe." % args.file)


def confirm(yes):
    if yes:
        return
    if not sys.stdin.isatty():
        raise CLIError("Add --yes to confirm (there is no terminal to ask on).")
    sys.stdout.write("Type 'yes' to continue: ")
    sys.stdout.flush()
    if sys.stdin.readline().strip() != "yes":
        raise CLIError("Cancelled.")


def cmd_remove(args, account_folder):
    paths = [libadobe.get_devkey_path(), libadobe.get_device_path(), libadobe.get_activation_xml_path()]
    present = [p for p in paths if os.path.exists(p)]
    if not present:
        raise CLIError("There is no authorization to remove.")
    print("This removes the authorization from this computer. Authorizing an ID again uses up")
    print("another activation, and an anonymous authorization is lost for good without a backup.")
    confirm(args.yes)
    if args.backup:
        export_backup(args.backup)      # raises before anything is deleted
        print("Saved " + args.backup)
    for path in present:
        os.remove(path)
    print("Authorization removed.")


def build_parser():
    parser = argparse.ArgumentParser(prog=PROG, description="Manage the ACSM Input authorization.")
    commands = parser.add_subparsers(dest="command", metavar="command")

    def add(name, func, help_text, writes=True):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.set_defaults(func=func, writes=writes)
        return sub

    add("status", cmd_status, "Show the current authorization", writes=False)

    sub = add("login", cmd_login, "Authorize with a ByteBooks ID; asks for the password, or reads it from stdin")
    sub.add_argument("email")
    sub.add_argument("--provider", help="ID provider, by default the server's first one")

    add("anonymous", cmd_anonymous, "Create an anonymous authorization")

    sub = add("link-anonymous", cmd_link_anonymous, "Link an anonymous authorization to a ByteBooks ID")
    sub.add_argument("email")
    sub.add_argument("--yes", action="store_true", help="don't ask for confirmation")

    sub = add("import", cmd_import, "Restore an activation backup (ZIP)")
    sub.add_argument("file")

    sub = add("export", cmd_export, "Save an activation backup (ZIP)")
    sub.add_argument("file")
    sub.add_argument("--force", action="store_true", help="overwrite an existing file")

    sub = add("remove", cmd_remove, "Remove the authorization from this computer")
    group = sub.add_mutually_exclusive_group(required=True)
    group.add_argument("--backup", metavar="FILE", help="save a backup first")
    group.add_argument("--no-backup", action="store_true")
    sub.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    return parser


def check_user(config_folder):
    # Files that "docker exec" creates as root can't be changed by the server's own user later
    if hasattr(os, "geteuid"):
        owner = os.stat(config_folder).st_uid
        if os.geteuid() != owner:
            raise CLIError("The Calibre settings folder %s belongs to user %d, but this runs as user %d.\n"
                           "Run it as the owner (with docker exec: -u %d)." % (config_folder, owner, os.geteuid(), owner))


def main(argv, account_folder, config_folder):
    # type: (list, str, str) -> int
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 2

    libadobe.update_account_path(account_folder)
    try:
        if args.writes:
            check_user(config_folder)
        args.func(args, account_folder)
    except CLIError as err:
        print("Error: %s" % err, file=sys.stderr)
        return 1
    except libadobe.RequestError as err:
        print("Error: Couldn't reach the activation server: %s" % err, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        return 1
    except Exception:
        traceback.print_exc()
        return 1
    return 0
