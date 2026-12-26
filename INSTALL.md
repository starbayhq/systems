# Install Systems for Deck

The desktop app and bar widget work independently. You can install either one or both for your account. Systems uses the Omarchy shell modules, Quickshell, Python 3 and the desktop launcher tools supplied by Omarchy. The desktop installer checks its launcher with `desktop-file-validate`. Drive controls also need UDisks2 and the usual desktop permission agent. NVIDIA readings use the installed driver.

## Choose your package

Drive health uses the running UDisks2 service with GIO and JSON-GLib when available. Systems can show storage capacity without these optional health reports.

The **Omarchy bundle** includes a ready-to-use widget and a desktop installer. Open a terminal inside the extracted `systems-0.1.6-omarchy` directory. Start with the validation command below.

If you have the **source archive** or a checkout instead, open a terminal in its root and build the same widget first. Choose a fresh output directory each time.

```sh
/usr/bin/python3 -IBS tools/package.py "$PWD/starbay.systems"
```

Check the package before installing it.

```sh
omarchy plugin validate "$PWD/starbay.systems"
```

## Desktop app

```sh
/usr/bin/python3 -IBS tools/desktop.py "$PWD/starbay.systems"
```

Type **Systems** in Hatchway or the Omarchy launcher. If a previous window is open, press **Ctrl+Q** in that window and reopen it after updating. Launching again focuses an existing window.

## Bar widget

For a first install, copy the package into your plugins directory and enable it. These commands leave an existing widget in place.

```sh
plugins="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins"
mkdir -p "$plugins"
if [ ! -e "$plugins/starbay.systems" ] && [ ! -L "$plugins/starbay.systems" ]; then
    cp -RT "$PWD/starbay.systems" "$plugins/starbay.systems" &&
        omarchy plugin enable starbay.systems
fi
```

Click the wave for Overview. Right-click it for Tasks. Hover over it to see the installed version. **Open window** appears when the desktop launcher is available.

### Update a local bar install

For a widget installed by copying the package, stage the new folder beside the plugins directory. The exchange keeps your bar placement and saves the old widget in the printed backup location. This requires GNU `mv` with exchange support and a filesystem that supports atomic exchanges. Keep git-managed plugins under their original installer.

```sh
base="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy"
live="$base/plugins/starbay.systems"
if [ -d "$live" ] && [ ! -L "$live" ] && [ ! -e "$live/.git" ]; then
    backup=$(mktemp -d "$base/.systems-XXXXXXXX") &&
        cp -RT "$PWD/starbay.systems" "$backup/starbay.systems" &&
        omarchy plugin validate "$backup/starbay.systems" &&
        mv --exchange --no-copy -T "$backup/starbay.systems" "$live" &&
        printf 'Previous widget saved in %s\n' "$backup"
fi
```

## Stop using Systems

Run `omarchy plugin disable starbay.systems` to stop the bar widget and its periodic checks. Close the standalone window as well to stop all sampling. To remove a manually installed widget, move its `starbay.systems` directory out of the plugins folder. For the desktop app, remove the following Systems files under `$XDG_DATA_HOME` (normally `~/.local/share`) after closing it.

- `applications/starbay.systems.desktop`
- `icons/hicolor/scalable/apps/starbay.systems.svg`
- `starbay/systems/` including older desktop builds

To erase optional processor, memory and graphics history, open a resource, choose **1h** and select **Clear… → Clear and stop** before uninstalling. The recording preference remains off in `$XDG_STATE_HOME/systems/trends/history.sqlite3`.

Network history stays in `$XDG_STATE_HOME/systems/network-history.json` (normally under `~/.local/state`). Move that file aside if you want to discard the saved totals. Leave other files in the directory alone. They may include your settings and previous installations.
