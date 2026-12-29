pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Units.js" as Units

ColumnLayout {
    id: apps
    required property var session
    required property var words
    required property string channel
    signal revealButton(Item button)

    readonly property bool expanded: session.showGpuApps
    // A reply for the previous card can arrive after the user switches cards.
    readonly property var report: expanded && session.gpuReport?.key === channel ? session.gpuReport : null
    readonly property var rows: report?.data?.rows || []
    readonly property bool activity: rows.some(row => Number.isFinite(row.activity))
    readonly property bool compact: width < C.Style.space(420)
    readonly property real columnWidth: Math.min(C.Style.space(134), width * (activity ? .28 : .39))
    readonly property int inset: C.Style.space(compact ? 4 : 9)
    Layout.fillWidth: true
    spacing: C.Style.space(6)

    // The toggle can be at the bottom of the viewport. Reveal the first
    // result on opening without pulling the user back on later refreshes.
    property bool revealNext: false
    onExpandedChanged: if (!expanded) revealNext = false
    onReportChanged: if (report && revealNext) {
        revealNext = false
        firstLayout.restart()
    }
    Timer {
        id: firstLayout
        interval: 0
        onTriggered: if (apps.visible && apps.expanded) apps.revealButton(apps)
    }

    function summary() {
        if (!expanded) return ""
        if (!report) return words.t(session.paused ? "paused" : "gpu.checking")
        const data = report.data
        if (!data) return words.t("gpu.unavailable")
        const notes = []
        if (data.total > rows.length)
            notes.push(words.t("gpu.shortened").arg(Units.number(rows.length, 0)).arg(Units.number(data.total, 0)))
        if (data.otherUsers) notes.push(words.t("gpu.otherUsers"))
        if (data.queryFailed) notes.push(words.t("gpu.queryFailed"))
        if (data.partial || rows.some(row => row.partial))
            notes.push(words.t(rows.length ? "gpu.partial" : "gpu.unavailable"))
        if (!rows.length && !notes.length) return words.t("gpu.empty")
        if (rows.some(row => !Number.isFinite(row.memory) || (activity && !Number.isFinite(row.activity))))
            notes.push(words.t("gpu.gaps"))
        if (activity) notes.push(words.t("gpu.activityNote"))
        return notes.join(" ")
    }

    Press {
        id: toggle
        text: apps.words.t("gpu.apps")
        chosen: apps.expanded
        enabled: !apps.session.paused || chosen
        opacity: enabled ? 1 : 0.48
        Accessible.checkable: true
        Accessible.checked: chosen
        onActiveFocusChanged: if (activeFocus) apps.revealButton(toggle)
        onClicked: if (enabled) {
            apps.revealNext = !apps.expanded
            apps.session.showGpuApps = !apps.expanded
        }
    }

    component Heading: Ink {
        Layout.preferredWidth: apps.columnWidth
        font.pixelSize: C.Style.font.bodySmall
        opacity: 0.8
        horizontalAlignment: Text.AlignRight
        wrapMode: Text.WordWrap
        maximumLineCount: 2
    }

    component Reading: Ink {
        Layout.preferredWidth: apps.columnWidth
        horizontalAlignment: Text.AlignRight
        font.pixelSize: apps.compact ? C.Style.font.bodySmall : C.Style.font.body
        font.features: ({ "tnum": 1 })
    }

    RowLayout {
        visible: apps.rows.length > 0
        Layout.fillWidth: true
        Layout.leftMargin: apps.inset
        Layout.rightMargin: apps.inset
        spacing: apps.spacing
        Heading {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignLeft
            text: apps.words.t("gpu.appName")
        }
        Heading { id: memoryHeading; text: apps.words.t("gpu.memory") }
        Heading { id: peakHeading; visible: apps.activity; text: apps.words.t("gpu.peak") }
    }
    ColumnLayout {
        visible: apps.rows.length > 0
        Layout.fillWidth: true
        spacing: 0
        Repeater {
            model: apps.rows.length
            Rectangle {
                id: row
                required property int index
                readonly property var entry: apps.rows[index] || ({})
                readonly property string name: entry.name || ""
                Layout.fillWidth: true
                implicitHeight: cells.implicitHeight + C.Style.space(9)
                color: Qt.alpha(C.Color.menu.text, index % 2 === 0 ? .052 : .021)
                RowLayout {
                    id: cells
                    anchors.fill: parent
                    anchors.leftMargin: apps.inset
                    anchors.rightMargin: apps.inset
                    spacing: apps.spacing
                    Ink {
                        Layout.fillWidth: true
                        font.pixelSize: apps.compact ? C.Style.font.bodySmall : C.Style.font.body
                        elide: Text.ElideMiddle
                        text: row.entry.members > 1 ? row.name + " (" + Units.number(row.entry.members, 0) + ")" : row.name
                        Accessible.name: row.name + " " + (row.entry.members > 1
                            ? apps.words.t("work.processCount").arg(Units.number(row.entry.members, 0))
                            : apps.words.t("work.oneProcess"))
                    }
                    Reading {
                        readonly property bool known: Number.isFinite(row.entry.memory)
                        readonly property string sizeText: Units.memory(row.entry.memory, row.entry.partial)
                        text: known && row.entry.partial ? "≥ " + sizeText : sizeText
                        Accessible.name: row.name + " " + memoryHeading.text + " " + (!known ? apps.words.t("noReading")
                            : row.entry.partial ? apps.words.t("gpu.minimum").arg(sizeText) : sizeText)
                    }
                    Reading {
                        visible: apps.activity
                        text: Units.pretty(row.entry.activity, "%", 0)
                        Accessible.name: row.name + " " + peakHeading.text + " "
                            + (Number.isFinite(row.entry.activity) ? text : apps.words.t("noReading"))
                    }
                }
            }
        }
    }
    Ink {
        visible: !!text
        Layout.fillWidth: true
        text: apps.summary()
        font.pixelSize: C.Style.font.bodySmall
        opacity: 0.82
        wrapMode: Text.WordWrap
        maximumLineCount: 20
    }
}
