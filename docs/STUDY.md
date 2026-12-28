# Study of the ACSM Input plugin for use with Calibre-Web-Automated

Based on reading upstream commit `b4441b5` and Calibre-Web-Automated (CWA)
commit `6d1218a`. Nothing here has been run.

## How the plugin works

It turns an `.acsm` ticket into an EPUB or PDF while acting as ByteBooks
(formerly Adobe) Digital Editions. The book it produces is still encrypted.

1. `calibre-plugin/__init__.py` registers `.acsm` as a book type and runs on import.
2. A lock lets one ACSM be processed at a time, then the authorization is checked.
3. `libadobeFulfill.fulfill()` sends the signed request to the distributor.
4. The book is downloaded. EPUBs get `META-INF/rights.xml`; `libpdf.py` patches PDFs.
5. Other import plugins run on the result, and the `.acsm` is optionally deleted.

| Area | Files (in `calibre-plugin/`) |
|---|---|
| Protocol, signing, HTTP | `libadobe.py`, `libadobeAccount.py`, `libadobeFulfill.py` |
| Importing an existing authorization | `libadobeImportAccount.py`, `getEncryptionKey*.py`, `keyextract/` |
| Settings window and loans | `config.py`, `prefs.py`, `libadobeLoans.py` |
| Scripts that run without Calibre | `fulfill.py`, `register_ByteBooks_account.py`, `get_key_from_ByteBooks.py` |

## How CWA runs it

CWA already supports this plugin, so no port is needed to get imports working.

- Plugins are zips in `/config/.config/calibre/plugins`, or added on CWA's
  Calibre plugins admin page (`cps/library/plugin_store.py`).
- On ingest, `cps/library/plugin_helper.py` runs the import plugins under
  `calibre-debug`, with a 600 second limit per book.
- CWA never opens Calibre's windows, so the plugin's settings window is not
  available. CWA's docs say to authorize on a desktop Calibre and upload a zip
  of its `plugins` folder.

## The gap: authorizing without a desktop

Now covered by the commands in [HEADLESS.md](HEADLESS.md). The notes below are from before that.

`register_ByteBooks_account.py` already signs in from a terminal and writes
`activation.xml`, `device.xml` and `devicesalt` into the current folder. Upstream's
README says these match the files in `plugins/ACSMInput/account`. So a server-only
setup may need little or no new code. To check:

- Whether it runs inside the CWA container (it needs `lxml` and PyCryptodome).
- Its prompts still say "AdobeID", and CWA's note says "Adobe account". New
  authorizations now need a ByteBooks ID.
- Each authorization uses one of the account's activations. Keep the three files
  in the persistent `/config` volume and back them up.

## Possible changes

| Change | Why |
|---|---|
| A headless setup command that writes straight to the plugin's account folder | Removes the need for a desktop Calibre |
| Report signing failure in `sendFulfillmentNotification` | It returns `None`, which the caller reads as success, although `sign_node` returns `None` on failure |
| Read the title safely in `updateLoanReturnData` | A book without one is not recorded as a loan, so the plugin may not be able to return it |
| Check distributor TLS certificates | They are deliberately not checked today; some stores may then fail |
| Stop `fulfill.py` printing the server reply | It contains the license token |

The first is specific to CWA. The others are general fixes that could go upstream.

## Constraints

- The code is GPL-3.0, so anything distributed from it must be too.
- Upstream CI tests Python 2.7 and 3.5 to 3.15.
- ByteBooks says plugin versions before 0.1.1 stop working after June 2027.
- Neither Adobe nor ByteBooks approves this software; upstream suggests a
  separate account.
