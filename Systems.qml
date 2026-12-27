pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.Commons as C
import qs.Ui as Ui
import "ui" as Local
import "ui/Product.js" as Product

Ui.BarWidget {
    id: host
    moduleName: Product.desktopId
    implicitWidth: knob.implicitWidth
    implicitHeight: knob.implicitHeight
    property string entry: "overview"
    // Allow for graphics and a battery or a second card on first open.
    // Between opens retain just the number of rows, never their readings.
    property int overviewRows: 6
    property bool requested: false
    readonly property bool locked: bar?.sessionLocked ?? false
    readonly property bool opened: requested && !locked
    readonly property var desk: opened ? mount.item : null
    property string reopen: ""
    property string pendingNotice: ""

    function show(view) {
        if (locked) return
        // Start the next session only after the writer finishes saving.
        if (mount.item?.session.draining) { reopen = view; return }
        if (desk && desk.page === view) close()
        else if (desk) desk.go(view)
        else {
            // A second click can arrive before the previous fade finishes.
            mount.active = false
            entry = view
            mount.active = true
            if (pendingNotice) {
                mount.item.session.announce(pendingNotice)
                pendingNotice = ""
            }
            requested = true
        }
    }
    function open() { if (!opened) show("overview") }
    function close() {
        const rows = mount.item?.session.meters.length
        if (rows) overviewRows = rows
        reopen = ""
        mount.item?.session.retire()
        requested = false
        unload()
    }
    function unload() {
        if (!requested && !mount.item?.session.draining && (locked || !popup.visible)) mount.active = false
    }
    function togglePanel() { opened ? close() : open() }
    onLockedChanged: if (locked) close()

    function hasWindowLauncher() {
        if (!DesktopEntries.applications.values.length) return false
        const app = DesktopEntries.byId(Product.desktopId)
        return !!app && !app.noDisplay && !!app.execString
    }

    C.Translations { id: words; directory: Qt.resolvedUrl("i18n") }
    Local.DriveJob { id: driveJob }
    // Save network totals and any opted-in resource history, then exit.
    // No resident worker or process scans while closed.
    Local.CheckpointJob {
        id: checkpoint
        eligible: !mount.item?.session.draining && (!host.opened || !!host.desk?.session.failed)
        Component.onCompleted: request()
    }
    Local.CheckpointTimer {
        enabled: checkpoint.eligible
        locked: host.locked
        onDue: checkpoint.request()
    }
    Ui.BarIconButton {
        id: knob
        anchors.fill: parent
        bar: host.bar
        tooltipText: words.t("barTip").arg(Product.version(words))
        iconComponent: Local.SignalIcon {
            ink: knob.foreground
            displaySize: knob.visualIconSize
        }
        onPressed: button => button === Qt.RightButton ? host.show("tasks") : host.togglePanel()
    }
    // A page switch changes width and height together. Growing just the
    // height would clip the new footer, including the next navigation target.
    // Restore KeyboardPanel's normal growth for late readings and notices.
    Binding {
        target: popup
        property: "heightLive"
        when: host.desk?.changingPage ?? false
        value: false
    }
    Ui.KeyboardPanel {
        id: popup
        padding: 0
        borderSpec: C.Border.surfaceSpec("menu", "border", C.Color.menu.border, C.Style.space(2))
        owner: host
        anchorItem: knob
        bar: host.bar
        open: host.opened
        yielding: !!driveJob.active
        // KeyboardPanel checks its target as it opens. The loader is
        // already populated before the open binding changes.
        focusTarget: mount.item
        onVisibleChanged: if (!visible) host.unload()
        contentWidth: fittedContentWidth(C.Style.space((mount.item?.page || host.entry) === "overview" ? 464 : 1072))
        contentHeight: fittedContentHeight(mount.item?.implicitHeight || C.Style.space(340))

        Loader {
            id: mount
            anchors.fill: parent
            active: false
            visible: !host.locked
            enabled: host.opened
            focus: true
            sourceComponent: Local.Desk {
                firstPage: host.entry
                initialRows: host.overviewRows
                strings: words
                driveWorker: driveJob
                windowAvailable: host.hasWindowLauncher()
                session.onDeferredNotice: key => host.pendingNotice = key
                session.onDrainingChanged: if (!session.draining) {
                    if (host.reopen) host.show(host.reopen)
                    else host.unload()
                }
                onOpenWindow: {
                    if (!host.opened || !host.hasWindowLauncher()) return
                    C.Util.execArgv(["uwsm-app", "--", "gtk-launch", "--", Product.desktopId + ".desktop"])
                    host.close()
                }
                onDismiss: host.close()
            }
        }
    }
}
