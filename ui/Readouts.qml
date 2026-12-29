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
    readonly property bool tight: width < C.Style.font.bodySmall * 23
    // Keep the cursor and list position while another page is open, without
    // formatting readings for rows the user cannot see.
    readonly property var shownMeters: visible ? session.meters : []
    readonly property var cards: shownMeters.filter(m => m.kind === "gpu")
    readonly property color accent: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
    readonly property color selection: Tone.selection(C.Color.menu.text, C.Color.menu.background, C.Color.menu.selectedBackground)
    readonly property color selectedInk: Tone.accent(C.Color.menu.text, Qt.tint(C.Color.menu.background, selection), C.Color.menu.selectedText)
    readonly property color secondary: Tone.secondary(C.Color.menu.text, C.Color.menu.background)
    readonly property color hoverFill: Tone.selection(C.Color.menu.text, C.Color.menu.background,
        Qt.alpha(C.Color.menu.text, .04))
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
    function revealCursor() {
        if (activeFocus && visible && currentIndex >= 0)
            positionViewAtIndex(currentIndex, rowSize > height ? ListView.Beginning : ListView.Contain)
    }
    onActiveFocusChanged: if (activeFocus) Qt.callLater(revealCursor)
    onHeightChanged: if (activeFocus) Qt.callLater(revealCursor)
    onRowSizeChanged: if (activeFocus) Qt.callLater(revealCursor)
    function choose() {
        const key = rowKeys[currentIndex]
        if (!key || session.meters[currentIndex]?.key !== key) return
        // Wheel and scrollbar movement leave the keyboard cursor in place.
        // A clipped row may show only its subtitle. Reveal as much of the
        // row as fits before opening it, starting with the resource name.
        if (!currentItem || currentItem.y < contentY - .5
                || currentItem.y + Math.min(currentItem.height, height) > contentY + height + .5) {
            revealCursor()
            return
        }
        inspect(key)
    }
    Keys.onReturnPressed: event => { if (!event.isAutoRepeat) choose() }
    Keys.onEnterPressed: event => { if (!event.isAutoRepeat) choose() }
    Keys.onSpacePressed: event => { if (!event.isAutoRepeat) choose() }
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
        color: chosen ? rail.selection : hit.containsMouse || keyed ? rail.hoverFill : "transparent"
        border.width: keyed ? 1 : 0
        border.color: chosen ? rail.selectedInk : rail.accent
        Accessible.role: Accessible.Button
        Accessible.name: {
            const words = rail.session.strings
            const speed = kind === "network" || kind === "disk"
            const note = speed ? Overview.subtitle(datum, words, true) : subtitle
            const reading = kind === "disk" ? Overview.value(datum, words, rail.session.points.length < 2, true)
                : kind === "network" && Number.isFinite(datum?.value)
                    ? Overview.speed(datum, datum.key, null, words) : value.text
            return [label, note, reading, context].filter(Boolean).join(" ")
        }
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
                text: rail.tight && row.kind === "gpu"
                    ? Overview.label(row.datum, rail.shownMeters, rail.session.strings, true)
                    : row.label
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
                since: row.datum?.liveSince ?? 0
                samples: displayed ? rail.session.points : []
                channel: row.datum?.key || ""
            }
            Ink {
                id: value
                Layout.alignment: Qt.AlignRight
                Layout.minimumWidth: readings.showGraph ? rail.valueWidth : 0
                horizontalAlignment: Text.AlignRight
                text: !row.datum ? "" : row.kind === "network" ? Number.isFinite(row.datum.value)
                    ? Overview.speed(row.datum, row.datum.key)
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
                // Keep the free space or GPU model number at the end.
                elide: row.kind === "disk" || row.kind === "gpu" ? Text.ElideLeft : Text.ElideRight
                text: row.subtitle
            }
            Ink {
                Layout.alignment: Qt.AlignRight
                text: rail.tight && row.kind === "network" && row.context
                    ? rail.session.strings.t("downloadCompact").arg(Units.friendly(row.datum.session.download, "B"))
                    : row.context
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
