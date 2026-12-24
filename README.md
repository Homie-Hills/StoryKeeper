# StoryKeeper

A local Vintage Story dedicated server dashboard by Homie Hills. Run the game, schedule console events, edit generated mod settings, and keep backups from one browser tab. The Windows download includes the wrapper and its Python runtime. Supply your own game installation and server data.

[Windows releases](https://github.com/Homie-Hills/StoryKeeper/releases) · [Report an issue](https://github.com/Homie-Hills/StoryKeeper/issues)

## First start on Windows x64

1. Install the matching Vintage Story server. Start with a dedicated data directory containing `serverconfig.json`. If you use a server pack, extract it and complete its setup first. Back up the profile and stop any running copy.
2. Extract the StoryKeeper release ZIP into a permanent local folder outside the profile. Run **StoryKeeper.exe**. It opens a private local dashboard in your default browser.
3. Under **Wrapper settings**, paste the server profile path or the parent of a folder named `Profile`. Enter the folder containing `VintagestoryServer.exe`. Choose **Connect profile**.
4. Check **Server settings** for the game address, authentication, whitelist and world name. Choose **Start server**. Watch **Live console** for readiness. The wrapper passes `--dataPath` to the game. It does not run pack scripts, download games or change firewall rules.
5. Stop the server after its first run and select **Rescan** in **Mod settings** to see newly generated files. Closing the browser leaves StoryKeeper running. Open the EXE again to reconnect. To exit completely, stop the game and use **Wrapper settings → Exit StoryKeeper**.

Use one wrapper per profile. Avoid running a pack launcher or game updater on the same profile at the same time. A server listening on `127.0.0.1` accepts only local players. Configure access independently according to your hosting plan.

## Start with Windows

In **Wrapper settings**, select **When Windows starts**, check **Start the game server automatically**, and choose **Save startup settings**. Leave the box clear for the dashboard and scheduler alone. **When I sign in** is available for interactive sessions. **Manually** removes the corresponding task when saved.

- Boot mode uses a Windows Task Scheduler startup trigger with a 45-second delay under your current account at limited privilege. It uses [S4U](https://learn.microsoft.com/en-us/windows/win32/taskschd/principal-logontype). Use local, unencrypted paths. Mapped drives and authenticated network resources may be unavailable. Test terrain downloads and network-dependent mods under the chosen account.
- Windows may require an administrator to register a boot trigger. If refused, exit the wrapper completely and reopen once as administrator under the same account to save the task. Exit again before starting the game with normal privileges. Avoid running untrusted mods with admin rights.
- The task runs the saved executable with the same settings directory. Save the startup settings again if you move it. Check Task Scheduler for `StoryKeeper-...` and test one planned reboot before relying on unattended operation. The wrapper does not store your Windows password. Startup is off by default.

## Daily operation

| Section | What it does |
| --- | --- |
| Overview | Start, stop, gracefully restart, save and back up. CPU and memory refer to the game process. Readiness and save notifications use English server log messages. |
| Live console | Filter output, follow new messages and recall sent commands with the arrow keys. Commands run in Vintage Story. |
| Schedules | Start, stop, save, restart, back up or run up to 20 game commands in order. Run once, at a minute interval or on selected weekdays. Use a separate earlier announcement for a restart warning. |
| Mod manager | Drop trusted ZIPs or browse for them, search the inventory, export a PDF and remove files. Check dependencies and update player copies separately. |
| Mod settings | Search nested settings by key, value and section. Use Changes to review edits. |
| Server settings | Edit serverconfig.json and servermagicnumbers.json when present. World options come from the game and installed mods where available. |
| Backups | Download world and profile backups. Monitor free disk space and keep a separate off-machine copy. |

Schedules follow the **host computer's local time**, independent of the in-game calendar. They run only while StoryKeeper is running. Missed jobs over 90 seconds late are skipped. A conflicting job can be skipped during a backup or restart. The last result is shown beside each schedule. A requested action is a dispatch record. Check console output and backup files for completion.

### Clickable PDF inventories

Choose **Mod manager → Export PDF**. Underlined names open their Vintage Story ModDB project pages. The footer shows how many entries are linked. Files without an ID and mods without a unique public match stay plain text.

StoryKeeper downloads the [public ModDB catalog](https://mods.vintagestory.at/api/mods) on the first export with mod IDs. Matching happens locally using the IDs in `modinfo.json`. No installed mod list, profile name or files are sent. The wrapper keeps a compact index in `moddb-index.json` in its settings directory and refreshes it on export after 24 hours. If the API is unreachable, the export uses the last available index. With no cache, it still generates a readable inventory. Export again when online to refresh the links.

### Editing safely

The file list scans `ModConfig` recursively. JSON and JSON5 objects and arrays generate switches, numbers, text fields and available choices. Simple INI, CFG and CONF assignments also generate controls. Source mode handles structural changes, unusual syntax and other supported text files, including YAML and TOML. Use UTF-8 files up to 12 MiB. Saving JSON5 field edits converts comments and formatting to plain JSON. Use source mode to retain comments.

Save only while stopped. A changed-on-disk check protects against stale edits. StoryKeeper keeps pre-edit copies under `revisions` in the profile's wrapper storage directory. Restore by copying a revision over the corresponding file with the game stopped. Mod-specific rules may still reject values. Creation options do not rewrite an existing save or regenerate explored terrain.

ZIP installs require root-level `modinfo.json` and unique mod IDs. The request limit is 256 MiB. ZIP validation does not establish that a mod is safe. Mods can run code with the host account's privileges. The manager inventories ZIPs and loose DLLs in the profile's Mods folder. Removal moves the selected file into `removed` for recovery. There is no client distribution or automatic dependency installation.

### Backups and recovery

- **Online** uses Vintage Story's [native server commands](https://wiki.vintagestory.at/List_of_server_commands) for world backups (`/genbackup`), saves (`/autosavenow`) and orderly shutdown (`/stop`). World backups are in the profile's `Backups` folder. They do not include mods or config files.
- **Offline** creates an integrity-checked ZIP under wrapper storage. It includes local profile files except logs, caches, links, previous backups and wrapper storage. Saves stored outside the profile and external mod databases need their own backups. There is no automatic expiration.
- **Restore** with the game stopped. Preserve the current data first. Extract a profile ZIP to an empty directory, or copy a backed-up world into a separate test profile's `Saves` using its configured save filename. Check the configured save path, mods, world and player data before switching over.

## Privacy and storage

The dashboard listens on `127.0.0.1:8477` by default and uses a random access key per launch. Keep its link and `session.json` private. Use the browser on the server, for example via Remote Desktop. Do not publicly proxy or forward the dashboard. Protect your game profile and the wrapper directory from other local accounts.

Settings live in `%USERPROFILE%\.storykeeper` on Windows or `~/.storykeeper` elsewhere. The selected profile path determines the subfolder in `instances` containing schedules, backups, revisions and removed mods. The dashboard displays the current storage path. Back up this directory separately. Changing the profile path selects a different set of schedules.

## Run from source

Python 3.12 was used for testing. In an activated virtual environment run the following commands from the repository root.

```sh
python -m pip install -r requirements.txt
python app.py --profile "/path/to/Profile" --game "/path/to/Vintagestory"
```

The optional flags are `--home` for a private settings directory, `--port` for a different dashboard port, `--no-browser` to print the local link, `--background` to suppress it, and `--start` to launch the game on startup. Use a separate home, dashboard port, game port and profile for each instance. An initial game path can also be supplied through `VS_GAME`. Task Scheduler integration is Windows-only.

```sh
python -m pip install pytest pypdf
python -m pytest -q
# Build the standalone ZIP on Windows x64
python -m pip install pyinstaller==6.22.3
python build_windows.py
```

The tests use temporary fixtures. No Windows task is registered. The build produces a ZIP, third-party notices and a SHA-256 checksum under `dist`. The initial build is unsigned. StoryKeeper is an independent project. No game binaries, server profiles or mod archives are distributed here.
