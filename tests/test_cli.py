#!/usr/bin/python3
# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later

'''Tests for calibre-plugin/cli.py. Nothing here talks to a server.'''

import sys, os
sys.path.append("../calibre-plugin")
sys.path.append("calibre-plugin")


import shutil
import tempfile
import unittest
import zipfile

if sys.version_info[0] >= 3:
    from unittest.mock import patch
    from io import StringIO
else:
    from mock import patch
    from StringIO import StringIO

from acsm_input import cli                  # type: ignore
from acsm_input import libadobe             # type: ignore

ADEPT = "http://ns.adobe.com/adept"
DEVICE_XML = ('<adept:deviceInfo xmlns:adept="%s"><adept:deviceName>server</adept:deviceName>'
              '</adept:deviceInfo>' % ADEPT).encode("ascii")
ACTIVATION_XML = ('<activationInfo xmlns="%s"><credentials><username method="AdobeID">me@example.com</username>'
                  '<pkcs12>UDEy</pkcs12></credentials><activationToken/></activationInfo>' % ADEPT).encode("ascii")


class TestCLI(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.account = os.path.join(self.folder, "account")
        os.mkdir(self.account)
        self.backup = os.path.join(self.folder, "backup.zip")

        patcher = patch("acsm_input.libadobeFulfill.getDecryptedCert", return_value=b"cert")
        self.decrypt = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch("acsm_input.libadobeFulfill.is_bytebooks_account", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(libadobe.update_account_path, self.account)

    def run_cli(self, *argv):
        with patch("sys.stdout", new_callable=StringIO) as out, patch("sys.stderr", new_callable=StringIO) as err:
            code = cli.main(list(argv), self.account, self.folder)
        return code, out.getvalue() + err.getvalue()

    def write_account(self, folder):
        for name, data in [("devicesalt", b"k" * 16), ("device.xml", DEVICE_XML), ("activation.xml", ACTIVATION_XML)]:
            with open(os.path.join(folder, name), "wb") as f:
                f.write(data)

    def make_backup(self, activation=ACTIVATION_XML):
        with zipfile.ZipFile(self.backup, "w") as z:
            z.writestr("devicesalt", b"k" * 16)
            z.writestr("device.xml", DEVICE_XML)
            z.writestr("activation.xml", activation)

    def test_status_without_authorization(self):
        '''status: no authorization'''
        code, output = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("Not authorized", output)

    def test_import_export_remove(self):
        '''import, export and remove a backup'''
        self.make_backup()
        code, output = self.run_cli("import", self.backup)
        self.assertEqual(code, 0, output)
        self.assertIn("ByteBooks ID me@example.com on device server", output)
        self.assertEqual(sorted(os.listdir(self.folder)), ["account", "backup.zip"])

        exported = os.path.join(self.folder, "exported.zip")
        self.assertEqual(self.run_cli("export", exported)[0], 0)
        if os.name == "posix":
            self.assertEqual(os.stat(exported).st_mode & 0o077, 0)
        self.assertEqual(self.run_cli("export", exported)[0], 1)     # doesn't overwrite

        # A failed backup must not delete anything
        self.assertEqual(self.run_cli("remove", "--yes", "--backup", exported)[0], 1)
        self.assertEqual(len(os.listdir(self.account)), 3)

        code, output = self.run_cli("remove", "--yes", "--no-backup")
        self.assertEqual(code, 0, output)
        self.assertEqual(os.listdir(self.account), [])

    def test_import_keeps_existing_authorization(self):
        '''import and login refuse to replace an authorization'''
        self.write_account(self.account)
        self.make_backup()
        for argv in (["import", self.backup], ["anonymous"], ["login", "me@example.com"]):
            code, output = self.run_cli(*argv)
            self.assertEqual(code, 1)
            self.assertIn("already an authorization", output)

    def test_import_unusable_backup(self):
        '''a backup that can't be decrypted or parsed is not installed'''
        self.make_backup()
        self.decrypt.return_value = None
        self.assertEqual(self.run_cli("import", self.backup)[0], 1)
        self.decrypt.return_value = b"cert"
        for bad in (b"<not xml", b'<!DOCTYPE a><a/>'):
            self.make_backup(bad)
            self.assertEqual(self.run_cli("import", self.backup)[0], 1)
        self.assertEqual(os.listdir(self.account), [])
        self.assertEqual(sorted(os.listdir(self.folder)), ["account", "backup.zip"])

    def fake_server(self, activation_result):
        def create_device(random, index):
            with open(libadobe.get_device_path(), "wb") as f:
                f.write(DEVICE_XML)

        def create_user(index, cert_bb, cert_adobe):
            with open(libadobe.get_activation_xml_path(), "wb") as f:
                f.write(ACTIVATION_XML)
            return True, ""

        calls = []
        def sign_in(acc_type, mail, passwd):
            calls.append((acc_type, mail, passwd))
            return True, ""

        replacements = {
            "getAuthMethodsAndCert": lambda: ([["AdobeID"], ["ByteBooks ID"]], "BB", None),
            "createDeviceFile": create_device,
            "createUser": create_user,
            "signIn": sign_in,
            "activateDevice": lambda index, proxy: activation_result,
        }
        for name, function in replacements.items():
            patcher = patch("acsm_input.libadobeAccount." + name, function)
            patcher.start()
            self.addCleanup(patcher.stop)
        return calls

    def test_login(self):
        '''login reads the password from stdin and saves the account files'''
        calls = self.fake_server((True, ""))
        with patch("sys.stdin", StringIO("secret\n")):
            code, output = self.run_cli("login", "me@example.com")
        self.assertEqual(code, 0, output)
        self.assertEqual(calls, [("AdobeID", "me@example.com", "secret")])
        self.assertNotIn("secret", output)
        self.assertEqual(sorted(os.listdir(self.account)), ["activation.xml", "device.xml", "devicesalt"])
        self.assertEqual(os.listdir(self.folder), ["account"])

    def test_failed_login_saves_nothing(self):
        '''a failed activation leaves no files behind'''
        self.fake_server((False, "no activations left"))
        with patch("sys.stdin", StringIO("secret\n")):
            code, output = self.run_cli("login", "me@example.com")
        self.assertEqual(code, 1)
        self.assertIn("no activations left", output)
        self.assertEqual(os.listdir(self.account), [])
        self.assertEqual(os.listdir(self.folder), ["account"])

    @unittest.skipUnless(hasattr(os, "geteuid"), "POSIX only")
    def test_wrong_user(self):
        '''refuses to write as a user that doesn't own the settings folder'''
        with patch("os.geteuid", return_value=os.stat(self.folder).st_uid + 1):
            code, output = self.run_cli("anonymous")
        self.assertEqual(code, 1)
        self.assertIn("-u ", output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
