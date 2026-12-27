//@ pragma AppId starbay.systems
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.Commons as C
import "ui" as Local

ShellRoot {
    C.Translations { id: words; directory: Qt.resolvedUrl("i18n") }
    FloatingWindow {
        id: window
        title: ["tasks", "insights"].includes(desk.page)
            ? words.t(desk.page) + " · " + words.t("title") : words.t("title")
        implicitWidth: C.Style.space(1104)
        implicitHeight: C.Style.space(680)
        minimumSize: Qt.size(C.Style.space(440), C.Style.space(380))
        color: C.Color.menu.background
        visible: true
        readonly property bool saving: !!desk.session.historyChange || !!desk.session.trendChange
        property bool quitPending: false
        function quit() {
            // Keep the live session and its window until the writer confirms
            // the change. A rejection can then use the usual notice and controls.
            if (saving) {
                quitPending = true
                return
            }
            desk.session.retire()
            Qt.quit()
        }
        // A queued change can be rejected just after its ticket is cleared.
        onSavingChanged: if (!saving && quitPending) Qt.callLater(() => {
            if (window.quitPending) window.quit()
        })
        Connections {
            target: desk.Window.window
            function onClosing(event) {
                if (window.saving) {
                    event.accepted = false
                    window.quit()
                }
            }
        }
        onClosed: quit()
        Shortcut { sequence: "Ctrl+Q"; autoRepeat: false; onActivated: window.quit() }
        Local.WindowExposure { session: desk.session }
        Local.Desk {
            id: desk
            standalone: true
            enabled: !window.quitPending
            anchors.fill: parent
            strings: words
            onDismiss: window.quit()
            session.onSettingFailed: window.quitPending = false
            session.onFailedChanged: if (session.failed) window.quitPending = false
        }
    }
}
