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
        function quit() {
            desk.session.retire()
            if (desk.session.draining) visible = false
            else Qt.quit()
        }
        onClosed: quit()
        Shortcut { sequence: "Ctrl+Q"; onActivated: window.quit() }
        Local.WindowExposure { session: desk.session }
        Local.Desk {
            id: desk
            standalone: true
            anchors.fill: parent
            strings: words
            onDismiss: window.quit()
            session.onDrainingChanged: if (!session.draining) Qt.quit()
        }
    }
}
