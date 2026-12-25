# Jobs of Clean

These are all the places that [Clean](clean.md) looks at. A job takes only
caches, logs and finished crash reports, and only after every check in
[What Clean leaves alone](clean.md#what-clean-leaves-alone). To see the exact
paths on your Mac, run `drift clean --dry-run`. To keep a job, choose it in
`drift clean --exclusions`, which saves the name in the second column.

A test compares this list with the program.

## User essentials

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| Crash reports | `job:crash-reports` | 7 days |

## App caches

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| Apple services cache | `job:apple-services-cache` | 5 minutes |
| Media analysis cache | `job:media-analysis-cache` | 1 day |
| App Store cache | `job:app-store-cache` | 5 minutes |
| Apple Music cache | `job:apple-music-cache` | 5 minutes |
| Apple TV cache | `job:apple-tv-cache` | 5 minutes |
| Podcasts cache | `job:podcasts-cache` | 5 minutes |

## Browsers

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| Safari cache | `job:safari-cache` | 5 minutes |
| Chrome cache | `job:chrome-cache` | 5 minutes |
| Chromium cache | `job:chromium-cache` | 5 minutes |
| Edge cache | `job:edge-cache` | 5 minutes |
| Arc cache | `job:arc-cache` | 5 minutes |
| Dia cache | `job:dia-cache` | 5 minutes |
| Brave cache | `job:brave-cache` | 5 minutes |
| Vivaldi cache | `job:vivaldi-cache` | 5 minutes |
| Helium cache | `job:helium-cache` | 5 minutes |
| Comet cache | `job:comet-cache` | 5 minutes |
| Yandex cache | `job:yandex-cache` | 5 minutes |
| BrowserOS cache | `job:browseros-cache` | 5 minutes |
| QQ Browser cache | `job:qq-browser-cache` | 5 minutes |
| Opera cache | `job:opera-cache` | 5 minutes |
| Firefox cache | `job:firefox-cache` | 5 minutes |
| Zen cache | `job:zen-cache` | 5 minutes |
| Orion cache | `job:orion-cache` | 5 minutes |
| Google updater cache | `job:google-updater-cache` | 1 day |

## Cloud & Office

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| Word cache | `job:word-cache` | 5 minutes |
| Excel cache | `job:excel-cache` | 5 minutes |
| PowerPoint cache | `job:powerpoint-cache` | 5 minutes |
| Outlook cache | `job:outlook-cache` | 5 minutes |
| Dropbox cache | `job:dropbox-cache` | 5 minutes |
| Box cache | `job:box-cache` | 5 minutes |

## Developer tools

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| npm cache | `job:npm-cache` | 5 minutes |
| pnpm metadata cache | `job:pnpm-metadata-cache` | 5 minutes |
| Node build cache | `job:node-build-cache` | 5 minutes |
| pip cache | `job:pip-cache` | 5 minutes |
| Poetry cache | `job:poetry-cache` | 5 minutes |
| Python tool cache | `job:python-tool-cache` | 5 minutes |
| Go build cache | `job:go-build-cache` | 5 minutes |
| Cargo download cache | `job:cargo-download-cache` | 5 minutes |
| Ruby cache | `job:ruby-cache` | 5 minutes |
| PHP Composer cache | `job:php-composer-cache` | 5 minutes |
| Homebrew downloads | `job:homebrew-downloads` | 1 day |
| CocoaPods cache | `job:cocoapods-cache` | 5 minutes |
| Swift package cache | `job:swift-package-cache` | 5 minutes |
| Xcode derived data | `job:xcode-derived-data` | 5 minutes |
| Xcode documentation cache | `job:xcode-documentation-cache` | 5 minutes |
| Simulator cache | `job:simulator-cache` | 5 minutes |
| Android build cache | `job:android-build-cache` | 5 minutes |
| Expo cache | `job:expo-cache` | 5 minutes |
| Zig cache | `job:zig-cache` | 5 minutes |
| Cloud CLI cache | `job:cloud-cli-cache` | 7 days |
| Command line cache | `job:command-line-cache` | 5 minutes |
| JetBrains logs | `job:jetbrains-logs` | 7 days |
| VS Code cache | `job:vs-code-cache` | 5 minutes |
| Cursor cache | `job:cursor-cache` | 5 minutes |
| Windsurf cache | `job:windsurf-cache` | 5 minutes |
| Antigravity cache | `job:antigravity-cache` | 5 minutes |
| Zed cache | `job:zed-cache` | 5 minutes |
| Database client cache | `job:database-client-cache` | 5 minutes |
| Postman cache | `job:postman-cache` | 5 minutes |
| GitHub Desktop cache | `job:github-desktop-cache` | 5 minutes |

## Apps & utilities

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| Slack cache | `job:slack-cache` | 5 minutes |
| Discord cache | `job:discord-cache` | 5 minutes |
| Teams cache | `job:teams-cache` | 5 minutes |
| Claude cache | `job:claude-cache` | 5 minutes |
| Notion cache | `job:notion-cache` | 5 minutes |
| Obsidian cache | `job:obsidian-cache` | 5 minutes |
| Figma cache | `job:figma-cache` | 5 minutes |
| ChatGPT cache | `job:chatgpt-cache` | 5 minutes |
| Zoom cache | `job:zoom-cache` | 5 minutes |
| Telegram cache | `job:telegram-cache` | 5 minutes |
| WhatsApp cache | `job:whatsapp-cache` | 5 minutes |
| WeChat cache | `job:wechat-cache` | 5 minutes |
| Spotify cache | `job:spotify-cache` | 5 minutes |
| VLC cache | `job:vlc-cache` | 5 minutes |
| VLC logs | `job:vlc-logs` | 30 days |
| Steam cache | `job:steam-cache` | 5 minutes |
| Minecraft logs | `job:minecraft-logs` | 7 days |
| Battle.net cache | `job:battle.net-cache` | 5 minutes |
| Sketch cache | `job:sketch-cache` | 5 minutes |
| Adobe media cache | `job:adobe-media-cache` | 5 minutes |
| Final Cut cache | `job:final-cut-cache` | 5 minutes |

## Virtualization

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| UTM cache | `job:utm-cache` | 5 minutes |
| VMware cache | `job:vmware-cache` | 5 minutes |
| Parallels cache | `job:parallels-cache` | 5 minutes |
| Lima download cache | `job:lima-download-cache` | 5 minutes |
| Vagrant temporary files | `job:vagrant-temporary-files` | 5 minutes |

## Other apps

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| Other app caches | `job:other-app-caches` | 5 minutes |
| Other app logs | `job:other-app-logs` | 5 minutes |
| Other app web caches | `job:other-app-web-caches` | 5 minutes |
| Other app crash reports | `job:other-app-crash-reports` | 5 minutes |

## System

| Job | Exclude it with | Waits after the last change |
| --- | --- | --- |
| System crash reports | `job:system-crash-reports` | 7 days |
| Rotated system logs | `job:rotated-system-logs` | 7 days |
