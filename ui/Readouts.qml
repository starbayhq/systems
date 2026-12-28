pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import qs.Commons as C
import "Overview.js" as Overview
import "Tone.js" as Tone
import "Units.js" as Units

ListView {
    id: rail
    required property var session
    required property string picked
    signal inspect(string key)
    // A theme can enlarge text independently of spacing. Keep room for
    // both the device name and its role before adding a miniature graph.
    implicitWidth: Math.max(C.Style.space(306), C.Style.font.bodySmall * 26 + C.Style.space(20))
    // Reserve the full row height for the bar popup. In a short window use
    // the available space for all readings before resorting to scrolling.
    readonly property int minimumRowSize: Math.max(C.Style.space(44), C.Style.font.subtitle * 3)
    readonly property int preferredRowSize: Math.max(C.Style.space(58), minimumRowSize)
    readonly property int rowSize: Math.min(preferredRowSize,
        Math.max(minimumRowSize, Math.floor(height / Math.max(1, count))))
    readonly property int valueWidth: Math.max(C.Style.space(136), C.Style.font.bodySmall * 11)
    // Keep the cursor and list position while another page is open, without
    // formatting readings for rows the user cannot see.
    readonly property var shownMeters: visible ? session.meters : []
    readonly property var cards: shownMeters.filter(m => m.kind === "gpu")
    readonly property color accent: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
    readonly property color selection: Tone.selection(C.Color.menu.text, C.Color.menu.background, C.Color.menu.selectedBackground)
    readonly property color selectedInk: Tone.accent(C.Color.menu.text, Qt.tint(C.Color.menu.background, selection), C.Color.menu.selectedText)
    readonly property color secondary: Tone.accent(C.Color.menu.text, C.Color.menu.background,
        Qt.tint(C.Color.menu.background, Qt.alpha(C.Color.menu.text, .8)))
    implicitHeight: Math.max(3, count) * preferredRowSize
    clip: true
    property var rowKeys: []
    model: rowKeys.length
    keyNavigationWraps: true
    boundsBehavior: Flickable.StopAtBounds
    activeFocusOnTab: true
    highlightMoveDuration: 0
    Controls.ScrollBar.vertical: Controls.ScrollBar {
        policy: rail.contentHeight > rail.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
    }
    // The keyboard cursor and open resource may differ. Keep the cursor on
    // its resource when a card or battery appears above it during a refresh.
    function syncRows() {
        const meters = session.meters
        if (meters.length === rowKeys.length && meters.every((m, i) => m.key === rowKeys[i])) return
        const cursor = rowKeys[currentIndex]
        const key = activeFocus && cursor ? cursor : picked || cursor
        rowKeys = meters.map(m => m.key)
        // Enter must not open the replacement if the focused resource went away.
        currentIndex = key ? rowKeys.indexOf(key) : rowKeys.length ? 0 : -1
    }
    Connections {
        target: rail.session
        function onMetersChanged() { rail.syncRows() }
    }
    Component.onCompleted: syncRows()
    function alignSelection() {
        if (picked) currentIndex = rowKeys.indexOf(picked)
    }
    onPickedChanged: alignSelection()
    function choose() {
        const key = rowKeys[currentIndex]
        if (key && session.meters[currentIndex]?.key === key) inspect(key)
    }
    Keys.onReturnPressed: choose()
    Keys.onEnterPressed: choose()
    Keys.onSpacePressed: choose()
    delegate: Rectangle {
        id: row
        required property int index
        readonly property var datum: rail.shownMeters[index]
        readonly property string kind: datum?.kind || ""
        readonly property string label: Overview.label(datum, rail.shownMeters, rail.session.strings)
        readonly property string context: kind === "gpu" && !datum.sleeping && rail.cards.length > 1
            ? Overview.gpuRole(datum, rail.session.strings)
            : kind === "network" && datum.session?.started
                ? Overview.value(datum, rail.session.strings, false) : ""
        readonly property bool chosen: rail.picked === datum?.key
        readonly property bool keyed: ListView.isCurrentItem && rail.activeFocus
        // The theme's selection was checked against full-strength text.
        readonly property color secondary: chosen || keyed || hit.containsMouse ? C.Color.menu.text : rail.secondary
        readonly property string subtitle: Overview.subtitle(datum, rail.session.strings)
        width: rail.width
        height: rail.rowSize
        radius: C.Style.cornerRadius
        color: chosen ? rail.selection : Qt.alpha(C.Color.menu.text, hit.containsMouse || keyed ? .04 : 0)
        border.width: keyed ? 1 : 0
        border.color: chosen ? rail.selectedInk : rail.accent
        Accessible.role: Accessible.Button
        Accessible.name: label + " " + subtitle + " " + value.text + " " + context
        Accessible.selectable: true
        Accessible.selected: chosen
        Accessible.onPressAction: if (datum?.key) rail.inspect(datum.key)
        Rectangle {
            width: C.Style.space(3)
            height: parent.height
            color: rail.selectedInk
            visible: row.chosen
        }
        GridLayout {
            id: readings
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.margins: C.Style.space(10)
            readonly property bool showGraph: row.width >= rail.implicitWidth + C.Style.space(94) && row.kind !== "disk"
            columns: showGraph ? 3 : 2
            columnSpacing: C.Style.space(9)
            rowSpacing: C.Style.space(rail.rowSize < rail.preferredRowSize ? 2 : 4)
            Ink {
                Layout.fillWidth: true
                text: row.label
                font.bold: true
            }
            History {
                visible: readings.showGraph
                opacity: Number.isFinite(row.datum?.value) ? 1 : 0
                Layout.rowSpan: 2
                Layout.preferredWidth: C.Style.space(69)
                Layout.preferredHeight: C.Style.space(24)
                miniature: true
                tint: row.chosen ? rail.selectedInk : rail.accent
                span: rail.session.span
                samples: displayed ? rail.session.points : []
                channel: row.datum?.key || ""
            }
            Ink {
                id: value
                Layout.alignment: Qt.AlignRight
                Layout.minimumWidth: readings.showGraph ? rail.valueWidth : 0
                horizontalAlignment: Text.AlignRight
                text: !row.datum ? "" : row.kind === "network" ? Number.isFinite(row.datum.value)
                    ? Units.friendly(row.datum.value, "B/s")
                    : rail.session.strings.t(rail.session.points.length < 2 ? "measure" : "noReading")
                    : Overview.value(row.datum, rail.session.strings, rail.session.points.length < 2)
                font.pixelSize: C.Style.font.subtitle
                font.features: ({ "tnum": 1 })
                font.bold: true
            }
            Ink {
                Layout.fillWidth: true
                Layout.columnSpan: row.context || readings.showGraph ? 1 : 2
                font.pixelSize: C.Style.font.bodySmall
                color: row.secondary
                // Preserve the amount of free space after a long volume name.
                elide: row.kind === "disk" ? Text.ElideLeft : Text.ElideRight
                text: row.subtitle
            }
            Ink {
                Layout.alignment: Qt.AlignRight
                text: row.context
                visible: !!text
                font.pixelSize: C.Style.font.bodySmall
                color: row.secondary
            }
        }
        MouseArea {
            id: hit
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            property string keyAtPress: ""
            onPressed: keyAtPress = row.datum?.key || ""
            onClicked: if (keyAtPress && row.datum?.key === keyAtPress) {
                rail.currentIndex = row.index
                rail.inspect(keyAtPress)
            }
        }
    }
}
