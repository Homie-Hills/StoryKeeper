# StoryKeeper

A local Vintage Story dedicated server dashboard by Homie Hills. Manage several servers, schedule console events, install mods, edit settings and keep backups. The Windows download includes the wrapper and its Python runtime. Supply your own game installation.

[Windows releases](https://github.com/Homie-Hills/StoryKeeper/releases) · [Report an issue](https://github.com/Homie-Hills/StoryKeeper/issues)

## First start on Windows x64

1. Install Vintage Story and extract StoryKeeper into a permanent folder. Open **StoryKeeper.exe** to launch the private dashboard.
2. Choose **Servers → Create new server**. Enter a name and a new or empty destination such as `D:\Servers\Pine Valley`. The source defaults to `%APPDATA%\Vintagestory`. Change it if you installed elsewhere. StoryKeeper proposes an available port.
3. Choose **Create server**. Allow about 1 GB per server plus space for worlds and backups. StoryKeeper copies the runtime, libraries, built-in game modules and assets into `Server`. It runs the copied executable with `--genconfig` and uses a [dedicated data path](https://wiki.vintagestory.at/Setting_up_a_Multiplayer_Server#Dedicated_Servers_on_Windows) called `Profile`. Your single-player data stays separate. Game updates do not automatically change these copies.
4. Review **Server settings** and install mods before first launch. New servers start offline with local access only on `127.0.0.1`. Player authentication is enabled. Public advertising and UPnP are off. Hosting for other machines requires separate network and access configuration. StoryKeeper leaves your firewall alone.
5. Choose **Start server**. Watch **Live console** for readiness. Stop the server after first launch and use **Rescan** in **Mod settings** to see newly generated files.

### Existing servers and upgrades

Use **Servers → Connect existing** for a data folder with `serverconfig.json` or its parent containing `Profile`. Select the corresponding game folder or server executable. Finish any pack setup first. StoryKeeper does not execute pack scripts.

Upgrading from 0.1.x? Stop the game and choose **Wrapper settings → Exit StoryKeeper** before opening the new executable. Your existing profile, schedules and backups stay available under the same Windows account. Launching a second copy while the old one is running reopens the old dashboard. Re-save any Windows startup task if you move the executable.

### Port forwarding

**Overview** and **Servers** show the configured game port and both protocols for each profile. Select **Port forwarding** for details. New servers listen only on the host PC. To allow other players, stop the server and review **Server settings → Network & access**. Set **Ip** to the host’s LAN address, keep authentication enabled and check the whitelist before restarting.

LAN play needs no router forwarding. For internet play behind a router, forward the displayed game port (default 42420) over **TCP and UDP** to the same port on the host’s LAN address. Allow the corresponding inbound game traffic through the host firewall. Never forward the StoryKeeper dashboard. StoryKeeper shows saved settings without changing the network or checking internet reachability. See the [Vintage Story dedicated server guide](https://wiki.vintagestory.at/Guide:Dedicated_Server).

### Running several servers

Use **Servers** to create or connect more servers. Each needs its own profile, save and port. Use the cards to start or stop individual servers. The header selector changes the server for the current tab. Other servers and their schedules keep running. The dashboard blocks concurrent launches on the same port or save file. Allocate enough memory for each active world.

The × on a stopped server disconnects it from the dashboard and keeps its files. Disable its schedules and remove it from startup first. Closing a tab leaves StoryKeeper running. To close the wrapper, stop all servers and select **Wrapper settings → Exit StoryKeeper**.

## Start with Windows

In **Wrapper settings**, select **When Windows starts**, check **Start servers automatically**, select the servers and choose **Save startup settings**. Leave the box clear for the dashboard and scheduler alone. **When I sign in** is available for interactive sessions. **Manually** removes the corresponding task when saved.

- Boot mode uses a Windows Task Scheduler startup trigger with a 45-second delay under your current account at limited privilege. It uses [S4U](https://learn.microsoft.com/en-us/windows/win32/taskschd/principal-logontype). Use local, unencrypted paths. Mapped drives and authenticated network resources may be unavailable. Test terrain downloads and network-dependent mods under the chosen account.
- Windows may require an administrator to register a boot trigger. If refused, exit the wrapper completely and reopen once as administrator under the same account to save the task. Exit again before starting the game with normal privileges. Avoid running untrusted mods with admin rights.
- The task runs the saved executable with the same settings directory. Save the startup settings again if you move it. Check Task Scheduler for `StoryKeeper-...` and test one planned reboot before relying on unattended operation. The wrapper does not store your Windows password. Startup is off by default.

## Daily operation

| Section | What it does |
| --- | --- |
| Overview | Start, stop, gracefully restart, save and back up. CPU and memory refer to the game process. Readiness and save notifications use English server log messages. |
| Live console | Filter output, follow new messages and recall sent commands with the arrow keys. Commands run in Vintage Story. |
| Schedules | Start, stop, save, restart, back up or run up to 20 game commands in order. Run once, at a minute interval or on selected weekdays. Use a separate earlier announcement for a restart warning. |
| Mod manager | Paste ModDB links, install dependencies, drop local ZIPs, search, export PDF or plain text links and remove files. |
| Mod settings | Search nested settings by key, value and section. Use Changes to review edits. |
| Server settings | Edit serverconfig.json and servermagicnumbers.json when present. World options come from the game and installed mods where available. |
| Backups | Download world and profile backups. Monitor free disk space and keep a separate off-machine copy. |

Schedules follow the **host computer's local time**, independent of the in-game calendar. They run only while StoryKeeper is running. Missed jobs over 90 seconds late are skipped. A conflicting job can be skipped during a backup or restart. The last result is shown beside each schedule. A requested action is a dispatch record. Check console output and backup files for completion.

### Updating StoryKeeper

StoryKeeper checks the [Homie Hills GitHub releases](https://github.com/Homie-Hills/StoryKeeper/releases) when the wrapper starts. A sidebar notice appears for newer Windows builds, including published previews. **Wrapper settings → Check for updates** refreshes the result. Choose **Update** after stopping all managed servers. A confirmation appears before the download.

The Windows build verifies the ZIP against GitHub's SHA-256 digest. A hidden Windows PowerShell helper replaces the executable in its current folder and relaunches StoryKeeper with the same storage directory and dashboard port. The folder must be writable. A copy of the old executable stays beside the new one with a `.previous.exe` suffix. Extra files such as the README stay unchanged. The helper attempts recovery on a launch failure and records failures in `update-error.txt` in wrapper storage. Use the new dashboard tab after restart. Servers stay stopped until started manually or by a schedule. Source users update through Git.

### Updating installed mods

1. Select the server and open **Mod manager → Update settings**. Launch checks are off by default for each profile. Enable them and choose **Latest stable** or a complete game version such as `1.22.8`. Saving starts a check, and the preference applies each time the wrapper starts, including background startup.
2. **Check now** works on demand, including while the server is running. With launch checks disabled it uses the detected installed game. Latest follows the [stable Vintage Story feed](https://api.vintagestory.at/stable.json). Checking requests project metadata from ModDB, so ModDB can see which projects are checked. The check downloads no mod ZIPs.
3. Review the versions and ModDB links. The installed mod ID and version must appear in the ModDB release history. An update must be newer and explicitly tagged for the target game version. Stable mod installations skip preview releases. If the game on disk differs from the target, installation is blocked. StoryKeeper never upgrades Vintage Story itself.
4. Back up the world and stop the selected server. Select trusted updates and choose **Update selected**. StoryKeeper checks the release again, validates each ZIP, verifies mod IDs and versions, and checks declared minimum dependencies against the resulting set before replacing files. Include required dependency updates together. Install missing dependencies separately. The author supplies the game tag. Test updates on a copy of your world before deployment.

Original ZIPs are retained under `previous-mods` in that server's StoryKeeper storage folder. To roll back, stop the server, remove the replacement files, then add the retained ZIPs through Mod manager. Restore a matching world backup if the updates changed saved data.

### Importing ModDB links

Stop the target server and choose **Mod manager → Paste ModDB links**. Paste one project URL or a list, including Markdown links. For example, try these two projects together.

```text
https://mods.vintagestory.at/theworkingclasses
https://mods.vintagestory.at/show/mod/26142
```

Choose **Check list**. StoryKeeper contacts ModDB for its catalog, individual projects and files. These requests reveal the requested projects to ModDB. Downloads are staged outside the game. Review the versions and links, then click **Install** once for the batch.

- StoryKeeper detects the selected game's version. It prioritizes exact tags, then earlier patches of the same major and minor version. Within each group it prefers stable releases. Amber tags indicate earlier patches. A matching tag cannot guarantee runtime compatibility.
- Dependencies come from each archive's root `modinfo.json`. StoryKeeper follows them recursively, deduplicates IDs and checks minimum versions. The game supplies the built-in game, creative and survival modules. Check optional and undocumented requirements manually.
- Installed IDs are preserved. A missing or ambiguous dependency, incompatible installed version, client-only project or failed ZIP check blocks the batch. Edit the links or resolve the conflict and check again.
- Allow up to 200 projects including dependencies, 256 MiB per archive and 768 MiB per batch. Install trusted projects only. Server changes do not update external pack manifests or player ZIPs.

### Exporting links for another server

Choose **Mod manager → Export links (.txt)** on the source server. Review any unmatched files, then choose **Copy links** or **Download .txt**. Paste the text into **Mod manager → Paste ModDB links** on the target server. The list covers the whole inventory regardless of search filters. It contains one unique ModDB project URL per line. Each import supports up to 200 projects including dependencies.

Links identify projects. The importer selects compatible releases for the target game version, so review the preview if exact versions matter. Keep backups for exact ZIPs, custom mods and settings. Files without a unique match are omitted and reported in the dialog.

### Clickable PDF inventories

Choose **Mod manager → Export PDF**. Underlined names open their Vintage Story ModDB project pages. The footer shows how many entries are linked. Files without an ID and mods without a unique public match stay plain text.

StoryKeeper downloads the [public ModDB catalog](https://mods.vintagestory.at/api/mods) on the first export with mod IDs. Matching happens locally using the IDs in `modinfo.json`. No installed mod list, profile name or files are sent. The wrapper keeps a compact index in `moddb-index.json` in its settings directory and refreshes it on export after 24 hours. If the API is unreachable, the export uses the last available index. With no cache, it still generates a readable inventory. Export again when online to refresh the links.

### Editing safely

The file list scans `ModConfig` recursively. JSON and JSON5 objects and arrays generate switches, numbers, text fields and available choices. Simple INI, CFG and CONF assignments also generate controls. Source mode handles structural changes, unusual syntax and other supported text files, including YAML and TOML. Use UTF-8 files up to 12 MiB. Saving JSON5 field edits converts comments and formatting to plain JSON. Use source mode to retain comments.

Save only while stopped. A changed-on-disk check protects against stale edits. StoryKeeper keeps pre-edit copies under `revisions` in the profile's wrapper storage directory. Restore by copying a revision over the corresponding file with the game stopped. Mod-specific rules may still reject values. Creation options do not rewrite an existing save or regenerate explored terrain.

ZIP installs require root-level `modinfo.json` and unique mod IDs. The request limit is 256 MiB. ZIP validation does not establish that a mod is safe. Mods can run code with the host account's privileges. The manager inventories ZIPs and loose DLLs in the profile's Mods folder. Removal moves the selected file into `removed` for recovery. Automatic dependency checks apply to ModDB imports. Local ZIP uploads remain manual.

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

The optional flags are `--home` for a private settings directory, `--port` for a different dashboard port, `--no-browser` to print the local link, `--background` to suppress it, and `--start` to launch the selected startup servers or the default server. One dashboard can manage multiple profiles. An initial game path can also be supplied through `VS_GAME`. Task Scheduler integration is Windows-only.

```sh
python -m pip install pytest pypdf
python -m pytest -q
# Build the standalone ZIP on Windows x64
python -m pip install pyinstaller==6.22.3
python build_windows.py
```

The tests use temporary fixtures. No Windows task is registered. The build produces a ZIP, third-party notices and a SHA-256 checksum under `dist`. The initial build is unsigned. StoryKeeper is an independent project. No game binaries, server profiles or mod archives are distributed here.
