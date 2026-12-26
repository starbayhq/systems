pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Units.js" as Units

ColumnLayout {
    id: apps
    required property var session
    signal reveal(var target)

    readonly property var words: session.strings
    readonly property bool tracking: session.networkAppsEnabled
    readonly property var report: tracking && !session.failed ? session.networkApps : null
    readonly property var rows: report?.available && !report.warming ? report.rows || [] : []
    readonly property bool compact: width < C.Style.space(440)
    readonly property int inset: C.Style.space(compact ? 4 : 9)
    readonly property int gap: C.Style.space(compact ? 6 : 12)
    readonly property int speedWidth: Math.ceil(measure.advanceWidth) + C.Style.space(5)
    readonly property bool stacked: width < 2 * (speedWidth + inset + gap) + C.Style.space(88)
    readonly property int slotsShown: showAll ? 8 : 3
    readonly property int shown: Math.min(slotsShown, rows.length)
    property bool showAll: false
    onTrackingChanged: if (!tracking) showAll = false
    spacing: C.Style.space(6)
    Layout.fillWidth: true
    Layout.minimumWidth: 0

    // Only user interaction moves the viewport. Updates can reorder all apps.
    Timer {
        id: afterLayout
        interval: 0
        onTriggered: if (apps.visible) apps.reveal(apps.tracking ? apps : toggle)
    }
    function summary() {
        if (!tracking) return ""
        if (session.failed || report?.available === false) return words.t("networkApps.unavailable")
        if (session.paused && !shown)
            return words.t("paused") + (report?.partial ? " · " + words.t("networkApps.partial") : "")
        if (!report || report.warming) return words.t("networkApps.warming")
        if (!shown) {
            if (report.partial) return words.t("networkApps.partial")
            return words.t(report.flows ? "networkApps.quiet" : "networkApps.none")
        }
        const total = Math.max(report.total || 0, rows.length)
        let label = total > shown
            ? words.t("networkApps.busiest").arg(Units.number(shown, 0)).arg(Units.number(total, 0))
            : words.tn("networkApps.count", shown).arg(Units.number(shown, 0))
        if (report.partial) label += " · " + words.t("networkApps.partial")
        return session.paused ? words.t("paused") + " · " + label : label
    }
    function speed(value) {
        if (!Number.isFinite(value) || value < 0) return "—"
        if (value > 0 && value < 1) return "<" + Units.friendly(1, "B/s")
        return Units.friendly(value, "B/s")
    }

    component Note: Ink {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        font.pixelSize: C.Style.font.bodySmall
        wrapMode: Text.Wrap
        maximumLineCount: 10
        opacity: .82
    }

    GridLayout {
        Layout.fillWidth: true
        columns: apps.compact ? 1 : 2
        columnSpacing: C.Style.space(12)
        rowSpacing: C.Style.space(3)
        Setting {
            id: toggle
            objectName: "network-apps-toggle"
            checked: apps.tracking
            enabled: checked || (!apps.session.failed && !apps.session.paused && !apps.session.pausePending)
            text: apps.words.t("networkApps.toggle")
            tooltipText: apps.words.t("networkApps.hint")
            onActiveFocusChanged: if (activeFocus) apps.reveal(toggle)
            onClicked: if (enabled) {
                apps.session.networkAppsEnabled = !checked
                afterLayout.restart()
            }
        }
        Note { text: apps.words.t("networkApps.privacy") }
    }

    // Keep this header, all actions and the scope note above the moving rows.
    RowLayout {
        visible: apps.tracking
        Layout.fillWidth: true
        Layout.minimumHeight: C.Style.space(28)
        spacing: apps.gap
        Note {
            objectName: "network-apps-status"
            text: apps.summary()
            opacity: 1
            font.bold: true
        }
        Press {
            id: more
            objectName: "network-apps-more"
            visible: apps.showAll || apps.rows.length > 3
            text: apps.words.t(apps.showAll ? "networkApps.less" : "networkApps.more")
            onActiveFocusChanged: if (activeFocus) apps.reveal(more)
            onClicked: if (visible) {
                apps.showAll = !apps.showAll
                afterLayout.restart()
            }
        }
    }
    Note {
        visible: apps.tracking
        objectName: "network-apps-scope"
        text: apps.words.t("networkApps.scope")
    }

    // Size both speed columns from a representative reading, independent
    // of the units, app names and values that arrive on the next tick.
    TextMetrics {
        id: measure
        font.family: C.Style.font.menuFamily
        font.pixelSize: apps.compact ? C.Style.font.bodySmall : C.Style.font.body
        text: "888.8 MB/s"
    }
    component Speed: Ink {
        Layout.fillWidth: apps.stacked
        Layout.minimumWidth: apps.stacked ? 0 : apps.speedWidth
        Layout.preferredWidth: apps.speedWidth
        horizontalAlignment: Text.AlignRight
        font.pixelSize: measure.font.pixelSize
        font.features: ({ "tnum": 1 })
    }
    component Heading: Speed {
        font.pixelSize: C.Style.font.bodySmall
        opacity: .82
        maximumLineCount: 2
        wrapMode: Text.Wrap
    }
    ColumnLayout {
        visible: apps.tracking && !apps.session.failed && apps.report?.available !== false
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        // Reserve the same number of lines for every sample so a transfer
        // ending cannot move the controls below the table under the pointer.
        readonly property int rowHeight: Math.ceil(measure.height) * (apps.stacked ? 2 : 1) + C.Style.space(10)
        Layout.preferredHeight: heading.implicitHeight + apps.spacing + rowHeight * apps.slotsShown
        spacing: 0
        id: table
        RowLayout {
            id: heading
            visible: apps.shown > 0
            Layout.fillWidth: true
            Layout.leftMargin: apps.inset
            Layout.rightMargin: apps.inset
            Layout.bottomMargin: apps.spacing
            spacing: apps.gap
            Note {
                visible: !apps.stacked
                text: apps.words.t("networkApps.app")
            }
            Heading { id: down; text: apps.words.t("networkApps.download") }
            Heading { id: up; text: apps.words.t("networkApps.upload") }
        }
        Repeater {
            model: apps.shown
            Rectangle {
                id: row
                required property int index
                readonly property var entry: apps.rows[index] || ({})
                Layout.fillWidth: true
                implicitHeight: table.rowHeight
                color: Qt.alpha(C.Color.menu.text, index % 2 === 0 ? .052 : .021)
                GridLayout {
                    anchors.fill: parent
                    anchors.leftMargin: apps.inset
                    anchors.rightMargin: apps.inset
                    columns: apps.stacked ? 2 : 3
                    columnSpacing: apps.gap
                    rowSpacing: 0
                    Ink {
                        id: name
                        objectName: "network-apps-name-" + row.index
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.columnSpan: apps.stacked ? 2 : 1
                        font.pixelSize: measure.font.pixelSize
                        elide: Text.ElideMiddle
                        text: row.entry.name || ""
                    }
                    Speed {
                        objectName: "network-apps-download-" + row.index
                        text: apps.speed(row.entry.download)
                        Accessible.name: [name.text, down.text, text].join(" ")
                    }
                    Speed {
                        objectName: "network-apps-upload-" + row.index
                        text: apps.speed(row.entry.upload)
                        Accessible.name: [name.text, up.text, text].join(" ")
                    }
                }
            }
        }
        Item { Layout.fillHeight: true }
    }
}
