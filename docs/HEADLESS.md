# Authorizing on a server (Calibre-Web-Automated)

This copy adds commands for the activation part of the plugin's settings window,
so no desktop Calibre is needed.

## Install

Build the zip with `./bundle_calibre_plugin.sh`, or download the
`calibre-plugins` artifact from this repository's GitHub Actions runs. Add it on
CWA's Calibre plugins admin page. It replaces the upstream ACSM Input, so don't
use CWA's **Update** button for it: that would put the upstream plugin back,
without these commands.

## Run

In the CWA container, as its `abc` user:

```bash
docker exec -it -u abc -e HOME=/config -e CALIBRE_CONFIG_DIRECTORY=/config/.config/calibre calibre-web-automated /app/calibre/calibre-debug -r "ACSM Input" -- status
```

Replace `status` with one of these:

| Command | Does |
|---|---|
| `status` | Shows the current authorization |
| `login EMAIL` | Authorizes with a ByteBooks ID and asks for the password. Uses up one activation |
| `anonymous` | Creates an anonymous authorization |
| `link-anonymous EMAIL` | Links an anonymous authorization to a ByteBooks ID, once |
| `import FILE` | Restores an activation backup ZIP without using up an activation |
| `export FILE` | Saves an activation backup ZIP |
| `remove --backup FILE` | Removes the authorization after saving a backup (`--no-backup` to skip it) |

`FILE` is a path inside the container, such as `/config/acsm-backup.zip`. A backup
holds your private key.

`login`, `anonymous` and `import` refuse to replace an existing authorization.

## Already authorized on a desktop?

Either export the activation data from the plugin's settings window and `import`
that file, or upload a zip of the desktop `plugins` folder on CWA's plugins page.

## Not included

The settings window also has the loan list, eReader authorization, encryption key
export, imports from an installed Digital Editions, and three on/off settings.
These have no command.
