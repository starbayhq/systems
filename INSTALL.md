# Install Systems for Deck

The desktop app and bar widget work independently. You can install either one or both for your account. Systems uses the Omarchy shell modules, Quickshell, Python 3 and the desktop launcher tools supplied by Omarchy. The desktop installer checks its launcher with `desktop-file-validate`. Drive controls also need UDisks2 and the usual desktop permission agent. NVIDIA readings use the installed driver.

## Choose your package

Drive health uses the running UDisks2 service with GIO and JSON-GLib when available. Systems can show storage capacity without these optional health reports.

The **Omarchy bundle** includes both installers. Open a terminal inside the extracted `systems-0.2.0-omarchy` directory and choose the bar widget, the desktop app or both.

If you have the **source archive** or a checkout instead, open a terminal in its root and build the same widget first. Choose a fresh output directory each time.

```sh
/usr/bin/python3 -IBS tools/package.py "$PWD/starbay.systems"
```

## Bar widget

Run this once to install and enable Systems. The installer checks the widget before adding it to the bar.

```sh
/usr/bin/python3 -IBS tools/widget.py "$PWD/starbay.systems"
```

Click the wave for Overview or right-click it for Tasks. Hover over it to check the version. **Open window** appears when you also have the desktop app.

If Systems was installed but the shell wasn’t ready, wait until the bar appears. Run `omarchy-shell shell rescanPlugins`, wait a moment, then run `omarchy plugin enable starbay.systems`.

### Update the widget

For an earlier manual installation, including 0.1.1, run this from the new package.

```sh
/usr/bin/python3 -IBS tools/widget.py --update "$PWD/starbay.systems"
```

The update keeps the widget’s position and enabled state. It prints the path to the previous version. To restore that version, run the same update command with the printed path in place of `"$PWD/starbay.systems"`. If the filesystem can’t exchange the folders atomically, the existing widget stays in place. For a Git checkout or linked widget, use its original installer.

## Desktop app

Use the same command for a first install or an update.

```sh
/usr/bin/python3 -IBS tools/desktop.py "$PWD/starbay.systems"
```

Type **Systems** in Hatchway or the Omarchy launcher. If a previous window is open, press **Ctrl+Q** in that window and reopen it after updating. Launching again focuses an existing window. Use **Ctrl+,** to see its version and eight-character build ID. Compare that ID with the bar tooltip to check that both views use the same package.

### Recover a previous desktop build

An update keeps the current and previous builds. It also keeps older copies still in use, referenced by another local launcher, modified or unverifiable. Add `--keep-all` before the package path to skip cleanup on an update.

To switch the launcher and icon back, run the following command. Reopen the app to see the change. A second rollback switches back again when both builds are intact. This leaves the bar widget, settings and usage history alone.

```sh
/usr/bin/python3 -IBS tools/desktop.py --rollback
```

Older builds may show network history as unavailable if you turned off **Save history** in a newer build. The saved totals remain on disk. Use the newer build to view them or to resume recording. Keep the bar and desktop on the same build when possible.

Use `/usr/bin/python3 -IBS tools/desktop.py --dry-run` to preview which desktop builds would be removed. Replace `--dry-run` with `--cleanup` to remove them. Cleanup needs two verified builds and access to running process information. It skips cleanup if it can’t confirm what to keep.

## Stop using Systems

Run `omarchy plugin disable starbay.systems` to stop the bar widget and its periodic checks. Close the standalone window as well to stop all sampling. To remove a manually installed widget, move `~/.config/omarchy/plugins/starbay.systems` out of the plugins folder. Backups from updates stay in hidden `.systems-*` folders beside it. For the desktop app, remove the following Systems files under `$XDG_DATA_HOME` (normally `~/.local/share`) after closing it.

- `applications/starbay.systems.desktop`
- `icons/hicolor/scalable/apps/starbay.systems.svg`
- `starbay/systems/` including older desktop builds

To erase optional processor, memory and graphics history, open a resource, choose **1h** and select **Clear… → Clear and stop** before uninstalling. The recording preference remains off in `$XDG_STATE_HOME/systems/trends/history.sqlite3`.

Network history stays in `$XDG_STATE_HOME/systems/network-history.json` (normally under `~/.local/state`). Move that file aside if you want to discard the saved totals. Leave other files in the directory alone. They may include your settings and previous installations.
