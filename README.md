# ⚡ STU Media Downloader

A high-performance, cross-platform media downloader combining a robust Python Flask backend (powered by `yt-dlp` and `aria2c` multi-connection acceleration) with a sleek browser extension frontend — available for **Chrome/Edge (Manifest V3)** and **Firefox (Manifest V2)**.

---

## 🌟 Key Features

- ⚡ **3×–5× Multi-Connection Boost:** Multi-segmented acceleration via `aria2c` (up to 16 parallel connections per file).
- 🎬 **Smart Video Detection & Auto-Open:** Detects HTML5 video players on any website and injects an **⚡ Download** overlay badge. Clicking it opens the popup and pre-fills media details automatically.
- 📡 **HLS/M3U8 Stream Interception:** Silently captures `.m3u8` playlists and `.ts` segments from any website (including deep CDN paths). Auto-fills the download input — no manual URL copying needed.
- 🧲 **Torrent & FTP Downloads (NEW in v1.1.0):** Dedicated tab sends magnet links, `.torrent` URLs, `ftp://` paths, and direct HTTPS file links straight to `aria2c` with live speed, percentage, and ETA in the Queue tab.
- 📡 **HLS/M3U8 Stream Interception & Priority System (NEW in v1.1.0):** Intercepts `.m3u8` playlists and `.ts` segments. Smart Priority Ranking prioritizes real `master.m3u8` / `video.m3u8` links first, with multi-threaded `--concurrent-fragments 16` acceleration and auto-referer headers.
- 🖥️ **1-Click Desktop Installers (NEW in v1.1.0):** Interactive 1-click installers and uninstallers for Linux, Windows, and macOS to integrate STU Media Downloader into OS App Menus and Desktop screens.
- ⚡ **Active Queue Restoration & Multi-Browser Sync (NEW in v1.1.0):** `/active-tasks` backend endpoint syncs active downloads across Chrome, Edge, Firefox, and dedicated browser tabs.
- 🛡️ **Robust Post-Processing Error Recovery (NEW in v1.1.0):** Validates output files on disk so downloads that reach 100% are marked completed even if yt-dlp emits non-fatal post-processing warnings.
- ⚙️ **Settings Overlay:** Settings moved from a tab to a slide-down overlay panel triggered by the `⚙️` header icon — eliminating server status lag on popup open.
- 🔄 **Self-Updating Engine:** Automatically checks and applies `yt-dlp` updates on every start.
- 📡 **Real-time Live Progress (SSE):** Server-Sent Events stream live speed, file size, percentage, and ETA.
- 🛑 **Task Cancellation & Cleanup:** Cancel any download with immediate partial-file removal (`.part`, `.ytdl`, `.aria2`).
- 🗄️ **Persistent SQLite History:** Full download records with search, status filters, and pagination.
- 📂 **Native Folder Picker & File Explorer:** One-click OS folder selection and file manager opening.
- 🦊 **Firefox Support:** Separate `extension-firefox/` folder with Manifest V2 for Firefox 109+.

## 🏗️ Architecture & Data Handling

The browser extension is the user interface; downloads are processed by a local Flask backend:

```text
Browser extension
  ├─ Popup: scan, download, queue, history, and settings
  ├─ Content script: detect HTML5 video and show the download badge
  └─ Background: capture eligible HLS/DASH network streams
          │ HTTP API + Server-Sent Events
          ▼
Local Flask backend (127.0.0.1:5000 by default)
  ├─ yt-dlp / aria2c / libtorrent download workers
  ├─ SQLite download history
  └─ Local settings and selected download folder
```

- The extension requests access to all websites so it can inspect video elements and detect media streams. Its `webRequest` permission is used for stream capture.
- The backend listens on the loopback interface. Download requests go from the backend to the media host/CDN; update checks may contact GitHub.
- Download history and settings are stored locally. Downloaded files are saved to the configured folder.
- The Chrome/Edge/Brave and Firefox extensions use separate manifests and browser APIs; load the folder for the browser you use.

---

## 🚀 Quick Start

### 📦 1. Clone/Download & Permanent Location Setup

#### Step A: Get the Application from GitHub
Choose one of the following methods:

- **Option 1: Clone via Git CLI (Recommended for 1-click updates)**
  ```bash
  git clone https://github.com/suneththivanka128/STU_Media_Downloader.git
  ```

- **Option 2: Download ZIP Package**
  1. Go to [GitHub Releases / Code Page](https://github.com/suneththivanka128/STU_Media_Downloader).
  2. Click **Code ➔ Download ZIP**.
  3. Extract the `.zip` archive on your system.

#### Step B: Move to a Permanent System Location (Recommended)
Before running the desktop shortcut installers, move the project folder to a permanent directory so system shortcuts and extension paths remain intact even if your temporary/Downloads folder is cleared:

- 🐧 **Linux:** Move to `~/.local/share/` or home folder:
  ```bash
  mv STU_Media_Downloader ~/.local/share/
  cd ~/.local/share/STU_Media_Downloader
  ```

- 🪟 **Windows:** Move to `C:\STU_Media_Downloader` or `%LOCALAPPDATA%`:
  ```cmd
  move STU_Media_Downloader C:\STU_Media_Downloader
  cd C:\STU_Media_Downloader
  ```

- 🍎 **macOS:** Move to `~/Applications/`:
  ```bash
  mv STU_Media_Downloader ~/Applications/
  cd ~/Applications/STU_Media_Downloader
  ```

#### Step C: Run 1-Click Desktop Shortcut Installer
Once the folder is in its permanent location, run the installer to link STU Media Downloader to your OS Application Menu and Desktop screen:

- 🐧 **Linux:** `./Linux_install_shortcut.sh`
- 🪟 **Windows:** Double-click `Windows_install_shortcut.bat`
- 🍎 **macOS:** Double-click `macOS_install_shortcut.command`

*(All installers provide an interactive prompt to choose whether to install shortcuts to Application/Start Menu, Desktop Screen, or Both).*

---

### 🖥️ 2. Launch the Backend Server

| Platform | Command / Action |
|---|---|
| 🐧 **Linux** — install shortcut | `./Linux_install_shortcut.sh` |
| 🐧 **Linux** — remove shortcut | `./Linux_uninstall_shortcut.sh` |
| 🐧 **Linux** — terminal launch | `./Linux_start_downloader.sh` |
| 🐧 **Linux** — silent background | `./Linux_start_background.sh` |
| 🐧 **Linux** — stop | `./Linux_stop_downloader.sh` |
| 🍎 **macOS** — install shortcut | Double-click `macOS_install_shortcut.command` |
| 🍎 **macOS** — remove shortcut | Double-click `macOS_uninstall_shortcut.command` |
| 🍎 **macOS** — launch | Double-click `macOS_start_downloader.command` |
| 🍎 **macOS** — stop | Double-click `macOS_stop_downloader.command` |
| 🪟 **Windows** — install shortcut | Double-click `Windows_install_shortcut.bat` |
| 🪟 **Windows** — remove shortcut | Double-click `Windows_uninstall_shortcut.bat` |
| 🪟 **Windows** — standard launch | Double-click `Windows_start_downloader.bat` |
| 🪟 **Windows** — silent background | Double-click `Windows_start_hidden.vbs` |
| 🪟 **Windows** — stop | Double-click `Windows_stop_downloader.bat` |
| 🧩 **In Extension** | Click `⚙️` → **🛑 Stop Server** |

---

### 🧩 3. Install the Browser Extension

#### 🌐 Chrome / Edge / Brave (Manifest V3)

1. Open `chrome://extensions` (or `edge://extensions`).
2. Enable **Developer mode** (top-right toggle).
3. Click **Load unpacked** → select the **`extension/`** folder.
4. Pin **STU Media Downloader** to your toolbar.

#### 🦊 Firefox (Manifest V2)

> Firefox requires a **separate folder** because it uses Manifest V2 with `background.scripts` instead of `service_worker`, and `browserAction` instead of `action`.

1. Open `about:debugging#/runtime/this-firefox`.
2. Click **Load Temporary Add-on…**
3. Navigate to the **`extension-firefox/`** folder and select `manifest.json`.
4. The extension will load. *(Note: Temporary add-ons are removed on browser restart — use `web-ext` for persistent installs.)*

##### Permanent Firefox Install via `web-ext`

```bash
npm install -g web-ext
cd extension-firefox/
web-ext run           # launch Firefox with the extension loaded
web-ext build         # creates a .zip for submission to addons.mozilla.org
```

#### Key Differences Between Extension Versions

| Feature | Chrome/Edge (`extension/`) | Firefox (`extension-firefox/`) |
|---|---|---|
| Manifest version | **V3** | **V2** |
| Background | `service_worker` | `scripts: ["background.js"]` |
| Toolbar action | `chrome.action` | `chrome.browserAction` |
| Popup open API | `chrome.action.openPopup` | `browser.browserAction.openPopup` (opens in a tab if unavailable or rejected) |
| Per-tab badge | `setBadgeText({ tabId })` | Global badge (MV2 limitation) |
| URL check | `chrome-extension://` | `moz-extension://` |
| Min browser version | Chrome 88+ | Firefox 109+ |

### Permissions

The extension uses `storage` for preferences and per-tab stream state, `tabs`/`activeTab` to work with the current page, and `webRequest` plus `<all_urls>` access to detect media requests across sites. Clipboard permissions support the paste controls. Review these permissions and install the extension only from a source you trust.

---

## 🧭 How to Use

### Standard Sites (YouTube, Vimeo, Twitter/X, etc.)
1. Browse to any video. Click the **⚡ Download** badge on the player — popup opens with media pre-loaded.
2. Or click the extension icon → **🌐 Current Tab** to scan manually.
3. Choose format (MP4/MKV/MP3/WebM), quality, and connection count → **🚀 Start Download**.
4. Watch live progress in the **⚡ Queue** tab. Finished downloads appear in **📜 History**.

### HLS Streaming Sites (vixeo.io, Lulustream, etc.)
1. **Reload the page** after installing the extension.
2. **Press ▶️ Play** on the video.
3. Wait **2–3 seconds** for the stream to be captured.
4. Click the extension icon — the M3U8 URL is auto-filled.
5. Click **📡 Download HLS Stream**.

> If the stream hasn't been captured yet, the extension shows step-by-step instructions automatically.

### 🧲 Torrent & FTP Downloads (New!)
1. Click the **🧲 Torrent & FTP** tab.
2. Paste a **magnet link**, `.torrent` URL, `ftp://` path, or any direct HTTPS file link.
3. The extension auto-detects the type and shows a preview card.
4. Optionally enter a custom name → click **🧲 Start Download**.
5. Download is handed to `aria2c` — live progress appears in the **⚡ Queue** tab.

| Input Type | Example |
|---|---|
| Magnet link | `magnet:?xt=urn:btih:...&dn=Ubuntu+22.04` |
| Torrent file | `https://example.com/file.torrent` |
| FTP | `ftp://ftp.example.com/pub/file.iso` |
| Direct HTTP | `https://releases.ubuntu.com/22.04/ubuntu-22.04-live.iso` |

### ⚙️ Settings Panel (New!)
- Click the **⚙️** icon in the popup header (next to ⤢) to open the settings overlay.
- Configure: simultaneous downloads, connection threads, default format/quality, download folder.
- Server status indicator is now **inside** the settings panel — no longer blocks popup open.

### Troubleshooting

- **Backend appears offline:** Start the backend with the platform launcher, then check `http://127.0.0.1:5000/health`. If you changed the server port, confirm the extension uses the same port.
- **Video badge does not appear:** Confirm the badge is enabled in Settings, reload the extension, then refresh the media page.
- **HLS stream is not detected:** Reload the page, start playback, wait a few seconds, and check that HLS detection is enabled and no site rule disables it.
- **Firefox extension disappears after restart:** Temporary add-ons are removed by Firefox on restart; use the documented `web-ext` workflow for development or package the add-on for permanent installation.
- **Downloads fail during merging or acceleration:** Check that the required download tools are available. `ffmpeg` is recommended for merging/conversion, and `aria2c` for multi-connection acceleration.

---

## 📁 Project Structure

```
STU_Media_Downloader/
├── Linux_start_downloader.sh       # Linux launcher (with auto-update)
├── Linux_start_background.sh       # Linux silent background launcher
├── Linux_stop_downloader.sh        # Linux stop script
├── Linux_install_shortcut.sh       # Install Linux application-menu/desktop shortcuts
├── Linux_uninstall_shortcut.sh     # Remove Linux shortcuts
├── Windows_start_downloader.bat    # Windows launcher
├── Windows_start_hidden.vbs        # Windows 1-click invisible background launcher
├── Windows_stop_downloader.bat     # Windows stop script
├── Windows_install_shortcut.bat    # Install Windows shortcuts
├── Windows_uninstall_shortcut.bat  # Remove Windows shortcuts
├── macOS_start_downloader.command  # macOS launcher
├── macOS_stop_downloader.command   # macOS stop script
├── macOS_install_shortcut.command # Install macOS shortcuts
├── macOS_uninstall_shortcut.command # Remove macOS shortcuts
├── LICENSE
│
├── backend/
│   ├── app.py                     # Flask server, download engine, SSE, aria2c endpoints
│   ├── requirements.txt           # Python dependencies
│   ├── bin/                       # Self-healed binaries (yt-dlp, aria2c)
│   ├── Downloads/                 # Default media output directory
│   └── tests/
│       └── test_backend.py        # Backend pytest suite (22 tests)
│
├── extension/                     # ── Chrome / Edge / Brave (Manifest V3) ──
│   ├── manifest.json              #   MV3 config: service_worker, action, host_permissions
│   ├── background.js              #   Service worker: HLS interceptor + popup auto-open
│   ├── content.js                 #   In-page video detection & overlay badge injection
│   ├── content.css                #   Overlay badge & toast styling
│   ├── popup.html                 #   4-tab popup UI (Media, Queue, History, Torrent & FTP)
│   ├── popup.css                  #   Dark glassmorphic UI + settings overlay + torrent tab
│   ├── popup.js                   #   Frontend logic, SSE, HLS, settings overlay, torrent
│   └── icons/                     #   Extension icons (16px, 48px, 128px)
│
├── extension-firefox/             # ── Firefox (Manifest V2) ──
│   ├── manifest.json              #   MV2 config: scripts[], browser_action, gecko ID
│   ├── background.js              #   Persistent background: browserAction shim, MV2 APIs
│   ├── content.js                 #   Same as Chrome (compatible)
│   ├── content.css                #   Same as Chrome (compatible)
│   ├── popup.html                 #   Same as Chrome (compatible)
│   ├── popup.css                  #   Same as Chrome (compatible)
│   ├── popup.js                   #   Firefox popup logic + MV2 badge API + safe renderer (v1.2.3)
│   └── icons/                     #   Same icons (compatible)
│
└── README.md
```

The Linux `.desktop` shortcut is generated and installed by the shortcut installer; it is not a source file at the repository root.

---

## 🔌 API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Server health, tool status, `ytdlp_update` info |
| `GET` | `/info?url=<URL>` | Extract media metadata (title, thumbnail, formats) |
| `POST` | `/download` | Enqueue a `yt-dlp` + `aria2c` accelerated download |
| `POST` | `/aria2-download` | **NEW** — Direct `aria2c` download (torrent/FTP/HTTP) |
| `POST` | `/cancel/<task_id>` | Cancel active download, remove partial files |
| `GET` | `/progress-stream/<task_id>` | SSE live speed, percent, ETA stream |
| `GET` | `/active-tasks` | List active and queued download tasks |
| `GET` | `/history` | Paginated history with search & status filter |
| `DELETE` | `/history/<id>` | Delete a history entry |
| `POST` | `/history/clear` | Clear all history |
| `GET/POST` | `/settings` | Read or update user preferences |
| `GET` | `/app-version` | App version, dev status, repository metadata |
| `GET/POST` | `/check-app-update` | Check GitHub for app updates |
| `POST` | `/apply-app-update` | Pull latest changes (git installs only) |
| `GET/POST` | `/check-updates` | On-demand `yt-dlp -U` update |
| `POST` | `/dismiss-update-notification` | Dismiss the engine update notification |
| `POST` | `/shutdown` | Cleanly stop the backend server |
| `POST` | `/open-folder` | Open enclosing folder in OS file manager |
| `GET/POST` | `/pick-folder` | Native OS folder picker dialog |
| `GET` | `/clipboard` | Cross-platform clipboard read (Wayland/X11/macOS/Windows) |

---

## 🧪 Running Tests

The platform launchers create `backend/venv` and install the Python dependencies on first run. For a manual development setup:

```bash
python3 -m venv backend/venv
./backend/venv/bin/python -m pip install -r backend/requirements.txt
./backend/venv/bin/python -m pytest backend/tests/test_backend.py -v
```

On Windows, use `python -m venv backend\venv`, then `backend\venv\Scripts\python -m pip install -r backend\requirements.txt` and `backend\venv\Scripts\python -m pytest backend\tests\test_backend.py -v`.

The 22 backend tests cover health endpoints, database operations, path-traversal security, task cancellation and queue behavior, settings persistence, server shutdown, app update checks, folder picker, clipboard reading, and history filters. The browser extension currently relies on manual smoke testing; test the Chrome/Edge and Firefox builds separately because their manifests and background APIs differ.

---

## 📋 Changelog

### v1.2.3 — Firefox Popup Media Handoff

- **🦊 Same-window popup:** Clicking the detected-media badge opens the Firefox browser-action popup instead of a separate tab.
- **🎬 Reliable media handoff:** The detected media URL is sent to the background script, persisted, and loaded into the popup for automatic scanning.
- **⚙️ Firefox MV2 startup resilience:** Settings storage reads use callbacks, and settings-load errors no longer prevent detected-media initialization.

### v1.2.2 — Queue Reliability & Popup UX — Chrome & Firefox

- **⚡ Reliable concurrent-download limits:** Changing the limit keeps already-active downloads counted and holds queued tasks until slots are available.
- **🛑 Queue cancellation cleanup:** Cancelled tasks disappear from the active queue and queue counts update correctly; queued cancellations remain in history.
- **🦊 Firefox current-tab fix:** Active tab lookup uses Firefox-compatible callbacks; invalid site rules fall back to default settings instead of stopping the scan.
- **🧰 Simpler popup controls:** Advanced options are collapsed by default, keeping the primary download flow focused.
- **⚙️ More reliable backend lifecycle:** Finished-task records are bounded, shutdown is blocked while work is queued or running, and regression tests cover these cases.
- **🧪 Validation:** Backend test suite passes with 22 tests.

### v1.2.1 — Security Fixes (innerHTML → Safe DOM API) — Chrome & Firefox
**Released:** September 2026

#### 🔒 Security & Compatibility Fixes (Both `extension/` and `extension-firefox/`)

- **🛡️ XSS-Safe Toast Notifications (`content.js:25`):**
  - Replaced `toast.innerHTML` template literal (which accepted raw `pageTitle` & `mediaUrl` from untrusted web pages) with safe `textContent` + `document.createElement()` DOM construction — prevents HTML injection from malicious page titles/URLs.

- **🔒 Safe HTML Rendering via `setHtml()` helper (`popup.js`):**
  - Added `setHtml(el, html)` utility using `DOMParser` (inert document) to render HTML templates without executing scripts.
  - Replaced direct `.innerHTML = \`...\`` assignments with `setHtml()` in queue cards, stream list cards, and history cards.

- **🛡️ Escaped History Card Values (`popup.js`):**
  - Applied `escapeHtml()` to all dynamic history values: `item.status`, `item.downloaded_at`, `item.file_format`, `item.quality`, `item.id` — prevents stored XSS from malicious download metadata.

- **🔒 Button State Preservation without `innerHTML` (`popup.js`):**
  - Replaced `btnBrowseFolder.innerHTML` save/restore pattern with `childNodes` cloning via `replaceChildren()` — avoids re-parsing HTML when restoring button state.

- **⚙️ Firefox-Only: MV2 Badge API Fix (`extension-firefox/popup.js`):**
  - Replaced `chrome.action = chrome.browserAction` global shim with `const badgeApi = chrome.browserAction || chrome.action` — eliminates AMO validator `chrome.action.setBadgeText` warnings without changing behaviour. *(Chrome MV3 unaffected — uses `chrome.action` directly.)*

- **📦 Version bump:** Both `extension/manifest.json` and `extension-firefox/manifest.json` updated `1.2.0` → `1.2.1`.

---

### v1.2.0 — Extended History Filters, Fixed Popup Dimensions & Open-Source Credits
**Released:** September 2026

#### ✨ Major Features & Improvements

- **📜 Extended Download History Filters:**
  - Expanded filter options in Extension popup UI & Backend `/history` endpoint for:
    - Media Types: `🎬 Video`, `🎵 Audio`, `🧲 Torrent`, `📡 FTP`, `🔗 Direct`
    - Task Status: `✅ Completed`, `❌ Failed`, `⏸ Cancelled`

- **🎛️ Fixed Compact Popup Height & UX Polish:**
  - Fixed popup dimensions (`420px x 580px`) with flex column container and internal scroll.
  - Tab switching (`Media` ➔ `Torrent & FTP` ➔ `Queue` ➔ `History`) no longer resizes or jumps the browser popup window.

- **⚡ Dynamic Server Health & Error Resilience:**
  - Auto-pings `/health` dynamically on update checks, settings opening, folder browsing, and history loading to eliminate false "Backend offline" messages.
  - Added null-checks around DOM status element references to prevent uncaught runtime TypeErrors.

- **ℹ️ About & Open-Source Credits:**
  - Added dedicated **ℹ️ About & Open Source** subtab under Settings overlay crediting core open-source engines and libraries (`yt-dlp`, `libtorrent`, `aria2c`, `FFmpeg`, `Python & Flask`, `SQLAlchemy & SQLite`).
  - Added an acknowledgment & gratitude statement for open-source contributors.

- **🚫 Empty Input Validation & Feedback:**
  - Added glowing border and `@keyframes shake-error` animation when clicking Download or Scan buttons with empty inputs.

- **🧪 Pytest Suite Expansion:**
  - Expanded Pytest suite to 17 unit tests covering all backend endpoints and filtering logic.

---

### v1.1.0 — Torrent & FTP Engine, HLS Stream Acceleration, 1-Click Installers
**Released:** September 2026

#### ✨ Major Features & Improvements

- **🧲 Torrent & FTP Engine:** Direct `aria2c` multi-connection integration:
  - `magnet:?xt=...` BitTorrent magnet links, `.torrent` URLs, `ftp://` / `sftp://`, and direct HTTPS links
  - Fixed live speed, percentage, file size (`downloaded / total`), and remaining time tracking
  - Process tracking for task cancellation and partial file cleanup

- **📡 HLS (m3u8) Stream Interception & Priority System:**
  - **Stream Priority Ranking (`getStreamPriority`):** Real `master.m3u8` / `video.m3u8` playlist links take Highest Priority (Priority 3), preventing lower-quality or fallback `.ts` constructed links from overwriting valid playlists
  - **Auto-Referer Fallback:** Automatically passes `--referer "https://domain/"` for protected HLS stream hosts (e.g. `vidsonic.net`, `vixeo.io`)
  - **Multi-Threaded HLS Acceleration:** `--concurrent-fragments 16` enables up to 10x faster HLS video downloads

- **🖥️ 1-Click Cross-Platform Desktop Installers:**
  - Interactive bash, batch, and command installers with prompts `[1-4]` (App Menu, Desktop, Both, Cancel):
  - 🐧 Linux: `Linux_install_shortcut.sh`, `Linux_uninstall_shortcut.sh`
  - 🪟 Windows: `Windows_install_shortcut.bat`, `Windows_uninstall_shortcut.bat`
  - 🍎 macOS: `macOS_install_shortcut.command`, `macOS_uninstall_shortcut.command`

- **⚡ Active Queue Restoration & Multi-Browser Sync:**
  - `/active-tasks` backend endpoint restores live active/queued download cards upon opening popup or switching tabs
  - Multi-browser sync across Chrome, Edge, Firefox, and dedicated tab dashboards

- **🛡️ Robust Post-Processing Error Recovery:**
  - Validates completed output files on disk (`> 0 bytes`) so downloads that reach 100% are marked **Completed** even if `yt-dlp` emits non-fatal post-processing warnings (e.g. JSON metadata parse errors)

- **🎨 CSS Responsive UI & Linter Fixes:**
  - Dedicated tab view with max-width container and wide options grid
  - Fixed VS Code CSS syntax linter errors in `popup.css`

---

### v1.0.2 — Settings Overlay & Firefox Support
**Released:** September 2026

#### ✨ New Features

- **🧲 Torrent & FTP Tab:** New 4th extension tab sends any link to `aria2c` directly:
  - `magnet:?xt=...` — BitTorrent magnet links (with `--seed-time=0` auto-set)
  - `https://...*.torrent` — `.torrent` metainfo file URLs
  - `ftp://` / `sftp://` — FTP server file downloads
  - `https://...` direct — any HTTPS file link (bypasses `yt-dlp`)
  - Auto-detects link type → shows color-coded badge (🧲 green / 📡 cyan / 🔗 amber)
  - Info card parses magnet `dn=` param to show torrent name & tracker count
  - Download queued → auto-switches to **Queue** tab with live SSE progress

- **⚙️ Settings Overlay Panel:** Settings moved from a navigation tab to a slide-down overlay triggered by the `⚙️` header icon:
  - **Eliminates popup-open lag** — server health check is now lazy (only runs when `⚙️` is clicked)
  - Server status indicator (Online/Offline dot) moved inside the settings panel
  - Close by clicking `✕`, clicking `⚙️` again, or clicking outside the panel
  - All settings preserved (concurrent downloads, threads, format, quality, folder)

- **🦊 Firefox Support:** New `extension-firefox/` folder with Manifest V2 for Firefox 109+:
  - `background.scripts: ["background.js"]` instead of `service_worker`
  - `browser_action` instead of `action`
  - `browser_specific_settings.gecko` with extension ID and `strict_min_version: "109.0"`
  - `webRequestBlocking` permission for MV2 compatibility
  - `chrome.action` → `chrome.browserAction` shim in `popup.js` and `background.js`
  - `moz-extension://` URL check added alongside `chrome-extension://`
  - Graceful degradation for `openPopup()` (not available in Firefox MV2)

- **`/aria2-download` Backend Endpoint:** New Flask route handles direct `aria2c` downloads:
  - 16 parallel connections, 1M min-split, `--no-conf` for clean operation
  - Torrent: `--seed-time=0` + `--bt-stop-timeout=10` (download only, no seeding)
  - Real-time aria2c progress parsed from output (`[#xxxx NNN/NNN(%%)]`)
  - Integrated with existing `task_id` / SSE progress system and SQLite history

#### 🔧 Improvements
- Extension header cleaned up: removed Online/Offline status dot (was causing UI lag)
- Tab bar: replaced **Settings** tab with **🧲 Torrent & FTP** tab
- `popup.js` `DOMContentLoaded`: health check is now fire-and-forget (`catch(() => {})`) instead of blocking `await`
- `popup.html`: settings panel uses `visibility: hidden` + `opacity` transition for smooth fade-in/out

---

### v1.0.1 — HLS/M3U8 Stream Support
**Released:** September 2026

#### ✨ New Features
- **HLS Stream Auto-Detection:** `background.js` intercepts `.m3u8` and `.ts` network requests from any website using `<all_urls>`.
- **Smart HLS URL Construction:** Captured `.ts` segment URLs automatically converted to master playlist URLs.
- **Per-Tab Stream Storage:** Detected streams stored per browser tab — prevents cross-tab pollution.
- **HLS Preview Card:** Dedicated "📡 HLS Stream" card in the popup with site hostname and pulsing green badge.
- **HLS Badge on Icon:** Extension icon shows green "HLS" badge when a stream is captured.

#### 🐛 Bug Fixes
- **Deep CDN Path Interception:** Fixed by switching from pattern-based URL matching to `<all_urls>` + JS filter.
- **HLS Filename Conflict:** Timestamp-based filenames (`HLS_Stream_20260923_181234.mp4`) prevent silent skips.
- **False HLS Wait Message:** "Play video first" instruction now only shown after a scan actually fails.
- **Tab Mismatch:** Fixed with per-tab storage and same-hostname validation.
- **`--no-overwrites`:** Added flag to prevent yt-dlp from silently skipping same-named files.

---

### v1.0.0 — Initial Release
**Released:** September 2026

- Multi-connection accelerated downloading via `aria2c` (up to 16 parallel connections).
- Chrome Extension with overlay badge detection for HTML5 video players.
- Real-time SSE progress streaming (speed, ETA, percentage).
- Self-updating `yt-dlp` engine with in-extension notifications.
- Persistent SQLite download history with search, filter, and pagination.
- Native OS folder picker and file explorer integration.
- Cross-platform launchers (Linux, macOS, Windows) with background mode.
- Browser TLS impersonation via `curl-cffi`.
- Settings persistence (directory, concurrency, format, quality).

---

## 📜 License

MIT License. Designed and developed for fast, seamless cross-platform media downloading.
