pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import qs.Commons as C
import "Tone.js" as Tone
import "Units.js" as Units

FocusScope {
    id: root
    objectName: "taskSources"
    required property var session
    required property bool resultsReady
    signal jump(string key)

    readonly property var words: session.strings
    readonly property string mode: session.query.mode
    readonly property bool startup: mode === "startup"
    // Only show service totals and rows for the current search and ownership filter.
    readonly property var report: startup ? session.tasks?.startup
        : mode === "services" && resultsReady ? session.tasks?.services : null
    readonly property string search: (session.query.search || "").trim().toLowerCase()
    readonly property var rows: {
        const items = (startup ? report?.entries : report?.rows) || []
        // Service names and unit identifiers are normalized and searched
        // before the top-32 limit. Only the static sign-in list is local.
        if (!startup) return items
        // A new startup entry may sort above the cursor. Distinguish
        // identical neighbours by their order within the run of duplicates.
        let copy = 0
        const entries = items.map((item, i) => {
            const prev = items[i - 1]
            copy = prev && prev.source === item.source && prev.name === item.name ? copy + 1 : 0
            return {name:item.name, source:item.source, key:"entry:" + item.source + ":" + copy + ":" + item.name}
        })
        if (!search) return entries
        return entries.filter(item => {
            const fields = [item.name, item.source, sourceName(item.source)]
            return fields.some(field => (field || "").toLowerCase().includes(search))
        })
    }
    readonly property int gap: C.Style.space(4)
    readonly property int inset: C.Style.space(10)
    readonly property int endInset: inset + (startup ? 0 : C.Style.space(20))
    readonly property bool stacked: width < C.Style.space(startup ? 460 : 648)
    readonly property int metricsWidth: Math.min(C.Style.space(490), Math.max(C.Style.space(354), width * .5))
    readonly property color ink: C.Color.menu.text
    readonly property color selectedFill: Tone.selection(ink, C.Color.menu.background, C.Color.menu.selectedBackground)
    readonly property color accent: Tone.accent(ink, Qt.tint(C.Color.menu.background, selectedFill), C.Color.menu.selectedText)
    readonly property var metrics: [words.t("usage.cpu"), words.t("usage.memory"), words.t("usage.io")]

    // A service can move or acquire a new leader during the next reading.
    // Follow the exact PID and start tick, never the replacement at its index.
    property string selection: ""
    readonly property int selectedIndex: !selection ? -1 : rows.findIndex(item => item.key === selection)
    readonly property string currentKey: !startup && selectedIndex >= 0 ? selection : ""
    onSelectedIndexChanged: if (selectedIndex >= 0 && list.activeFocus) Qt.callLater(reveal)
    onRowsChanged: if (selection && !rows.some(item => item.key === selection)) selection = ""
    onModeChanged: reset()
    onSearchChanged: reset()

    function sourceName(source) {
        if (source === "xdg" || source === "systemd" || source === "omarchy")
            return words.t("sources." + source)
        return words.t("noValue")
    }

    function note() {
        const notes = []
        if (!startup && report?.rows && report.total > report.rows.length)
            notes.push(words.t("sources.limit").arg(Units.number(report.rows.length, 0))
                .arg(Units.number(report.total, 0)))
        if (report?.partial) notes.push(words.t(startup ? "sources.startupPartial" : "sources.servicesPartial"))
        return notes.join(" ")
    }

    function reset() {
        selection = ""
        if (list) list.positionViewAtBeginning()
    }
    function focusFirst() {
        if (!rows.length) return
        list.positionViewAtBeginning()
        pick(0)
        list.forceActiveFocus()
    }
    function pick(index) {
        if (index < 0 || index >= rows.length) return
        if (list.flicking) list.cancelFlick()
        selection = rows[index].key || ""
        reveal()
    }
    function reveal() {
        if (!list.activeFocus || selectedIndex < 0 || list.moving) return
        list.positionViewAtIndex(selectedIndex, ListView.Contain)
    }
    function visibleRows() {
        // The header scrolls with the list and compact rows can be taller.
        // Inspect only the delegates in view, and only on keyboard navigation.
        const top = list.contentY
        const bottom = top + list.height
        const start = Math.max(0, list.indexAt(inset, top))
        let first = -1, last = -1
        for (let index = start; index < rows.length; ++index) {
            const row = list.itemAtIndex(index)
            if (!row || row.y >= bottom) break
            if (row.y < top || row.y + row.height > bottom) continue
            if (first < 0) first = index
            last = index
        }
        // A short tile may show only part of a single row.
        if (first < 0) first = last = Math.max(start, list.indexAt(inset, (top + bottom) / 2))
        return {first, last}
    }
    function move(direction, page) {
        if (!rows.length) return
        if (list.flicking) list.cancelFlick()
        const range = page || selectedIndex < 0 ? visibleRows() : null
        if (selectedIndex < 0) {
            const fromBottom = page ? direction > 0 : direction < 0
            return pick(fromBottom ? range.last : range.first)
        }
        const step = page ? Math.max(1, range.last - range.first) : 1
        pick(Math.max(0, Math.min(rows.length - 1, selectedIndex + direction * step)))
    }
    function canJump(item) {
        return visible && enabled && mode === "services" && resultsReady && !session.paused && !session.pausePending
            && /^[1-9]\d{0,9}:\d{1,20}$/.test(item?.key || "") && !!item.unit?.endsWith(".service")
    }
    function follow(index, key) {
        const item = rows[index]
        if (canJump(item) && item.key === key) jump(key)
    }

    component Note: Ink {
        font.pixelSize: C.Style.font.bodySmall
        opacity: .82
    }

    // Share the value columns with the wide header. On narrow displays each
    // row has its own labels, leaving the full width available for names.
    component Readings: RowLayout {
        id: readings
        property var row: null
        Layout.minimumWidth: root.stacked ? 0 : root.metricsWidth
        Layout.maximumWidth: root.stacked ? Infinity : root.metricsWidth
        spacing: root.gap
        Repeater {
            model: root.startup ? 0 : root.metrics.length
            ColumnLayout {
                id: field
                required property int index
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredWidth: index === 2 ? 13 : 10
                spacing: 0
                Note {
                    visible: !readings.row || root.stacked
                    objectName: "service-heading-" + field.index
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    text: root.width < C.Style.space(420)
                        ? root.words.t(["work.cpu", "memory", "work.disk"][field.index]) : root.metrics[field.index]
                    Accessible.ignored: true
                }
                Ink {
                    visible: !!readings.row
                    objectName: "service-value-" + field.index
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    text: !readings.row ? "" : field.index === 0 ? readings.row.cpuText
                        : field.index === 1 ? readings.row.memoryText : readings.row.ioText
                    font.pixelSize: root.stacked ? C.Style.font.bodySmall : C.Style.font.body
                    font.features: ({ "tnum": 1 })
                    Accessible.ignored: true
                }
            }
        }
    }

    ListView {
        id: list
        objectName: "taskSourceList"
        anchors.fill: parent
        focus: true
        activeFocusOnTab: true
        keyNavigationEnabled: false
        currentIndex: -1
        // A numeric model jumps back to the top on a count change, even
        // when the selected service is still at the same index.
        model: ListModel {
            readonly property int size: root.rows.length
            onSizeChanged: {
                if (count > size) {
                    // If every visible row disappears, stay near the new end.
                    const pastEnd = size > 0 && list.indexAt(root.inset, list.contentY) >= size
                    remove(size, count - size)
                    if (pastEnd) list.positionViewAtEnd()
                }
                while (count < size) append({})
            }
        }
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Accessible.role: Accessible.List
        Accessible.name: root.words.t(root.startup ? "work.startup" : "work.services")
        onMovementStarted: root.selection = ""
        onActiveFocusChanged: if (activeFocus) {
            if (root.selectedIndex >= 0) root.reveal()
            else root.move(1, false)
        }
        // Stay at the top when reflow makes the scrolling header taller.
        property real previousOrigin: 0
        onOriginYChanged: {
            if (contentY === previousOrigin) positionViewAtBeginning()
            previousOrigin = originY
        }
        onWidthChanged: if (activeFocus && root.selection) Qt.callLater(root.reveal)
        onHeightChanged: if (activeFocus && root.selection) Qt.callLater(root.reveal)
        Keys.onPressed: event => {
            if (event.modifiers !== Qt.NoModifier) return
            const key = event.key
            if (key === Qt.Key_Up || key === Qt.Key_Down)
                root.move(key === Qt.Key_Up ? -1 : 1, false)
            else if (key === Qt.Key_PageUp || key === Qt.Key_PageDown || (root.startup && key === Qt.Key_Space))
                root.move(key === Qt.Key_PageUp ? -1 : 1, true)
            else if (key === Qt.Key_Home) root.focusFirst()
            else if (key === Qt.Key_End) root.pick(root.rows.length - 1)
            else if (!root.startup && [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].includes(key)) {
                if (!event.isAutoRepeat) root.follow(root.selectedIndex, root.currentKey)
            } else return
            event.accepted = true
        }
        Controls.ScrollBar.vertical: Controls.ScrollBar {
            anchors.right: parent.right
            policy: list.contentHeight > list.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
            width: root.gap
            onPressedChanged: if (pressed) root.selection = ""
            padding: 0
            background: Item {}
            contentItem: Rectangle { color: Qt.alpha(root.ink, .38) }
        }

        header: Column {
            width: list.width - root.gap
            spacing: root.gap
            Note {
                width: parent.width
                topPadding: root.gap
                text: root.words.t(root.startup ? "sources.startupInfo" : "sources.servicesInfo")
                wrapMode: Text.WordWrap
                maximumLineCount: 8
            }
            Note {
                width: parent.width
                text: root.note()
                visible: !!text
                wrapMode: Text.WordWrap
                maximumLineCount: 6
            }
            Rectangle {
                visible: !root.stacked && root.rows.length > 0
                width: parent.width
                height: Math.max(C.Style.space(28), headings.implicitHeight + 2 * root.gap)
                color: Qt.alpha(root.ink, .055)
                RowLayout {
                    id: headings
                    anchors { fill: parent; leftMargin: root.inset; rightMargin: root.endInset }
                    Note {
                        Layout.fillWidth: true
                        text: root.words.t("work.name")
                    }
                    Note {
                        visible: root.startup
                        text: root.words.t("sources.source")
                    }
                    Readings {
                        visible: !root.startup
                        Layout.fillWidth: false
                        Layout.preferredWidth: root.metricsWidth
                    }
                }
            }
            Ink {
                visible: !root.rows.length
                width: parent.width
                topPadding: root.gap * 4
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                text: root.words.t(!root.resultsReady ? "loading" : !root.report ? "noValue"
                    : root.search ? "work.empty" : root.startup ? "sources.noStartup" : "sources.noServices")
            }
        }

        delegate: JumpRow {
            id: line
            required property int index
            readonly property var record: root.rows[index] || ({})
            readonly property bool selected: list.activeFocus && root.selectedIndex === index
            // Keep null stable across snapshots. NaN would trigger a fresh
            // format on every update, even when the reading is still missing.
            readonly property var cpu: record.cpu
            readonly property var memory: record.memory
            readonly property var io: record.io
            readonly property int members: record.members || 0
            readonly property string cpuText: root.startup ? "" : Units.pretty(cpu, "%", root.stacked && cpu >= 100 ? 0 : 1)
            readonly property string memoryText: root.startup ? "" : Units.memory(memory)
            readonly property string ioText: root.startup ? "" : Units.friendly(io, "B/s")
            readonly property string count: root.startup ? "" : members === 1
                ? root.words.t("work.oneProcess") : root.words.t("work.processCount").arg(Units.number(members, 0))
            width: list.width - root.gap
            height: details.implicitHeight + root.gap * 3
            // Qt can focus row zero on a model reset even with built-in
            // navigation disabled. The list owns the keyboard selection.
            Keys.enabled: false
            onFocusChanged: if (focus) focus = false
            activeFocusOnTab: false
            stripe: selected ? root.selectedFill : "transparent"
            border.width: selected || activeFocus ? 1 : 0
            border.color: root.accent
            radius: C.Style.cornerRadius
            target: root.canJump(record) ? record.key : ""
            description: root.startup ? title.text + ", " + source.text
                : [title.text, unit.text, count, root.metrics[0] + " " + cpuText,
                    root.metrics[1] + " " + memoryText, root.metrics[2] + " " + ioText].join(", ")
            Accessible.selectable: true
            Accessible.selected: line.selected
            Accessible.description: actionable ? root.words.t("sources.showProcess") : ""
            onFollow: key => root.follow(index, key)
            Rectangle {
                anchors { top: parent.top; bottom: parent.bottom; left: parent.left }
                visible: line.selected
                width: C.Style.space(3)
                color: root.accent
            }
            Rectangle {
                anchors.bottom: parent.bottom
                width: parent.width
                height: 1
                color: Qt.alpha(root.ink, .07)
            }
            GridLayout {
                id: details
                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter
                          leftMargin: root.inset; rightMargin: root.endInset }
                columns: root.stacked ? 1 : 2
                columnSpacing: root.gap * 2
                rowSpacing: root.gap
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    spacing: root.gap
                    Ink {
                        id: title
                        Layout.fillWidth: true
                        text: line.record.name || ""
                        font.bold: !root.startup
                        elide: Text.ElideMiddle
                        Accessible.ignored: true
                    }
                    RowLayout {
                        visible: !root.startup
                        Layout.fillWidth: true
                        spacing: root.gap * 2
                        Note {
                            id: unit
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: line.record.unit || ""
                            elide: Text.ElideMiddle
                            Accessible.ignored: true
                        }
                        Note {
                            text: line.count
                            Accessible.ignored: true
                        }
                    }
                }
                Note {
                    id: source
                    visible: root.startup
                    text: root.startup ? root.sourceName(line.record.source) : ""
                    Accessible.ignored: true
                }
                Readings {
                    visible: !root.startup
                    Layout.fillWidth: root.stacked
                    Layout.preferredWidth: root.stacked ? 1 : root.metricsWidth
                    row: line
                }
            }
        }
    }
    ScrollEdge { viewport: list }
}
