# Hyprland Display Manager

A graphical monitor manager for [Hyprland](https://hyprland.org), in the style of
GNOME's *Displays* settings. Arrange and configure your displays by dragging them
on a canvas — no config-file editing required.

Built with GTK4 + PyGObject. Works on **any Hyprland**, whether it uses the
classic `hyprland.conf` (Hyprlang) or a Lua-based config (e.g. DMS) — the app
detects which one you have and applies changes accordingly.

## Features

- **Drag & drop canvas:** move each display to place it where you need it. Screens
  "snap" to their neighbours (with alignment guides) and are kept adjacent — so the
  pointer can always cross between monitors (no gaps or overlaps).
- **Per-monitor settings:** click a display to edit *its* settings — resolution,
  refresh rate, scale, orientation, primary display and mirroring — in a grouped
  GNOME-style list.
- **Orientation:** normal, 90°/270° (portrait), 180°, and the four flipped variants.
- **Mirroring:** duplicate one display onto another.
- **Enable/disable** each monitor (with a guard: you can't turn off the last one).
- **Primary display:** pins the chosen screen at `0,0`.
- **Apply with confirmation:** after applying you get 25 s to "Keep changes"; if you
  don't, it reverts automatically (so you never lose the picture).
- **Profiles:** save named arrangements and re-apply them with one click.
- **Restore at login (optional):** a `systemd --user` service that re-applies the
  default profile — it does **not** modify your Hyprland config.
- **Hotplug:** connected/disconnected monitors are detected automatically.

## Requirements

- Hyprland with `hyprctl` in `PATH`.
- Python 3 with PyGObject (GTK 4).

Install the GTK4 Python bindings for your distro:

```bash
# Arch / Omarchy
sudo pacman -S python-gobject gtk4

# Fedora
sudo dnf install python3-gobject gtk4

# Debian / Ubuntu
sudo apt install python3-gi gir1.2-gtk-4.0
```

## Install

```bash
git clone https://github.com/<you>/hypr-display-manager
cd hypr-display-manager
./install.sh
```

This creates a launcher in `~/.local/bin/hypr-display-manager` and a menu entry.

## Flatpak

A Flatpak manifest lives in `packaging/flatpak/`. Build and install it locally:

```bash
flatpak install flathub org.gnome.Sdk//50 org.gnome.Platform//50
flatpak-builder --user --install --force-clean build-dir \
  packaging/flatpak/io.github.eliand2002.HyprDisplayManager.yml
flatpak run io.github.eliand2002.HyprDisplayManager
```

CI builds a `.flatpak` bundle on every push to `main` (see
`.github/workflows/flatpak.yml`).

**Sandbox notes**
- `hyprctl` lives on the host and is invoked through `flatpak-spawn --host` (the
  app ships a `hyprctl` proxy) — granted with `--talk-name=org.freedesktop.Flatpak`.
- It reads/writes your Hyprland config via `--filesystem=xdg-config/hypr` and the
  socket via `--filesystem=xdg-run/hypr`.
- The **Restore at login** switch is disabled inside Flatpak (systemd `--user`
  units can't be managed from the sandbox); add `hypr-display-manager --restore`
  to your compositor's autostart instead.

## Usage

```bash
# GUI
hypr-display-manager
# or directly
./hypr-display-manager

# CLI
hypr-display-manager --list                 # current monitors + profiles
hypr-display-manager --apply "Home"         # apply a saved profile and exit
hypr-display-manager --desks                # per-display virtual desktops (DMS setups)
hypr-display-manager --set-desks "DP-2=5"   # set a display's desktop count (DMS setups)
```

## How it works

State is read with `hyprctl monitors all -j` (portable). Applying changes depends
on your Hyprland config flavour, which the app auto-detects:

- **Classic (`hyprland.conf` / Hyprlang):**
  ```bash
  hyprctl keyword monitor "DP-1,1920x1080@60,0x0,1"
  ```
  Disable: `hyprctl keyword monitor "DP-1,disable"` · Mirror: `...,mirror,DP-2` ·
  Rotate: `...,transform,1`.

- **Lua config (DMS and similar builds):** `hyprctl eval 'hl.monitor({...})'`.

You can force the mode for testing with `HDM_HYPR_CONFIG=classic` (or `lua`).

### Persistence

- **Classic config:** runtime changes persist via the optional *Restore at login*
  service (profile-based). The app never edits your `hyprland.conf`.
- **Lua/DMS config:** "Apply" also syncs geometry into the user's Lua files
  (`user/lid.lua`, `user/outputs.lua`) — each write keeps a `.bak-<date>` backup.
  This integration only activates when those files exist.

## Project layout

```
hypr-display-manager/
├── hdm/
│   ├── backend.py     # read/apply via hyprctl (classic + Lua)
│   ├── canvas.py      # arrangement canvas (drag & drop)
│   ├── layout.py      # adjacency / reflow
│   ├── config_sync.py # Lua/DMS persistence (optional)
│   ├── desks.py       # per-display virtual desktops (optional)
│   ├── window.py      # main window + settings panel
│   ├── profiles.py    # profiles + systemd --user restore
│   └── app.py         # GTK app + CLI
├── main.py
├── hypr-display-manager
├── hypr-display-manager.desktop
└── install.sh
```

## License

MIT — see [LICENSE](LICENSE).

Spanish documentation: [README.es.md](README.es.md).
