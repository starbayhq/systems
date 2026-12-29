pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Tone.js" as Tone
import "Units.js" as Units

FocusScope {
    id: root
    objectName: "taskSources"
    required property var session
    required property bool resultsReady
    required property string rateHint
    signal jump(string key, string sourceKey)
    signal firstRowRequested(Item origin, bool advance)

    readonly property var words: session.strings
    readonly property string mode: session.query.mode
    readonly property bool startup: mode === "startup"
    // Only show rows for the current search and ownership filter.
    readonly property var report: !resultsReady ? null : startup ? session.tasks?.startup
        : mode === "services" ? session.tasks?.services : null
    readonly property string search: (session.query.search || "").trim().toLowerCase()
    readonly property var rows: {
        const items = (startup ? report?.entries : report?.rows) || []
        if (!startup) return items
        // A new startup entry may sort above the cursor. Distinguish
        // identical neighbours by their order within the run of duplicates.
        let copy = 0
        return items.map((item, i) => {
            const prev = items[i - 1]
            copy = prev && prev.source === item.source && prev.name === item.name ? copy + 1 : 0
            return {name:item.name, source:item.source, key:"entry:" + item.source + ":" + copy + ":" + item.name}
        })
    }
    readonly property int gap: C.Style.space(4)
    readonly property int inset: C.Style.space(10)
    readonly property int endInset: inset + (startup ? 0 : C.Style.space(20))
    readonly property bool stacked: width < Math.max(C.Style.space(startup ? 460 : 648),
        C.Style.font.body * (startup ? 27 : 39))
    // Match the column weights used by the headings and values. The last
    // column must fit a speed with its unit and an optional partial marker.
    TextMetrics {
        id: rateWidth
        font.family: C.Style.font.menuFamily
        font.pixelSize: root.stacked ? C.Style.font.bodySmall : C.Style.font.body
        text: "88.8 MB/s*"
    }
    TextMetrics {
        id: countWidth
        font.family: C.Style.font.menuFamily
        font.pixelSize: Math.min(C.Style.font.caption, C.Style.space(10))
        text: Units.number(88888, 0) + "/" + Units.number(88888, 0)
    }
    readonly property int metricsWidth: Math.max(0, Math.min(width - inset - endInset - 3 * gap - C.Style.space(88),
        Math.max(C.Style.space(230), Math.ceil(Math.max(rateWidth.advanceWidth / 13,
            (countWidth.advanceWidth + 2) / 10) * 33) + 4 * gap,
            Math.min(C.Style.space(490), Math.floor(width * .54)))))
    readonly property color ink: C.Color.menu.text
    readonly property color selectedFill: Tone.selection(ink, C.Color.menu.background, C.Color.menu.selectedBackground)
    readonly property color barFill: Tone.selection(ink, C.Color.menu.background, Qt.alpha(ink, .055))
    readonly property color barSurface: Qt.tint(C.Color.menu.background, barFill)
    readonly property color accent: Tone.accent(ink, Qt.tint(C.Color.menu.background, selectedFill), C.Color.menu.selectedText)
    readonly property var metrics: [words.t("usage.cpu"), words.t("usage.memory"), words.t("usage.io")]
    readonly property string sortField: session.query.serviceSort || "cpu"
    readonly property bool ascending: !!session.query.serviceAsc
    readonly property string metric: sortField === "name" ? "cpu" : sortField
    function inspectHint(measured) {
        if (session.pausePending) return words.t("loading")
        if (!measured) return words.t("sources.inspectProcess")
        if (sortField === "memory") return words.t("sources.inspectMemory")
        if (sortField === "io") return words.t("sources.inspectDisk")
        return words.t("sources.servicesInfo")
    }
    readonly property string serviceHint: inspectHint(list.activeFocus && selectedIndex >= 0
        ? Number.isFinite(rows[selectedIndex]?.[metric]) : rows.some(row => Number.isFinite(row[metric])))

    // Both ends of the link can change. A process can move to a different
    // unit, and a unit can acquire a new leader while the pointer is down.
    function rowKey(item) {
        if (!item?.key) return ""
        return startup ? item.key : item.key + "/" + (item.serviceId ?? item.unit)
    }
    property string selection: ""
    readonly property int selectedIndex: !selection ? -1 : rows.findIndex(item => rowKey(item) === selection)
    readonly property string currentKey: !startup && selectedIndex >= 0 ? rows[selectedIndex]?.key || "" : ""
    onSelectedIndexChanged: if (selectedIndex >= 0 && list.activeFocus) Qt.callLater(reveal)
    onRowsChanged: if (resultsReady && selection && !rows.some(item => rowKey(item) === selection)) selection = ""
    onModeChanged: reset()
    onSearchChanged: reset()

    function sourceName(source) {
        if (source === "xdg" || source === "systemd" || source === "omarchy")
            return words.t("sources." + source)
        return words.t("noValue")
    }

    function note() {
        const notes = []
        if (report?.total > rows.length)
            notes.push(words.t(startup ? "sources.startupLimit" : "sources.limit")
                .arg(Units.number(rows.length, 0)).arg(Units.number(report.total, 0)))
        if (report?.incomplete && (rows.length || search))
            notes.push(words.t("sources.incomplete"))
        if (!startup && rows.length && rateHint) notes.push(rateHint)
        if (report?.partial) {
            const marked = !startup && rows.some(row => row.cpuPartial || row.memoryPartial || row.ioPartial)
            if (marked || (!report.incomplete && !rateHint))
                notes.push(words.t(startup ? "sources.startupPartial" : marked ? "sources.measured" : "sources.servicesPartial"))
        }
        return notes.join(" ")
    }

    function reset() {
        selection = ""
        if (list) list.positionViewAtBeginning()
    }
    function focusRows() {
        // Clearing a service search hands focus back before the helper
        // has returned the full list. Don't pick from the old matches.
        if (list.activeFocus && !resultsReady) firstRowRequested(list, false)
        else list.forceActiveFocus()
    }
    function restore(key, takeFocus) {
        // Returning from Processes must not choose an unrelated first row.
        selection = key
        if (takeFocus) list.forceActiveFocus()
    }
    function focusFirst(skip = 0) {
        if (!rows.length) return
        list.positionViewAtBeginning()
        pick(Math.min(skip, rows.length - 1))
        list.forceActiveFocus()
    }
    function pick(index) {
        if (index < 0 || index >= rows.length) return
        if (list.flicking) list.cancelFlick()
        selection = rowKey(rows[index])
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
        return visible && enabled && mode === "services" && resultsReady && !session.pausePending
            && /^[1-9]\d{0,9}:\d{1,20}$/.test(item?.key || "") && !!item.unit?.endsWith(".service")
    }
    function follow(index, key) {
        const item = rows[index]
        if (canJump(item) && rowKey(item) === key) jump(item.key, key)
    }

    component Note: Ink {
        font.pixelSize: C.Style.font.bodySmall
        color: Tone.secondary(root.ink, C.Color.menu.background, .82)
    }

    component ServiceHeading: TaskHeading {
        id: heading
        strings: root.words
        current: root.sortField === field
        ascending: root.ascending
        surface: root.barSurface
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        onOrdered: asc => {
            if (list.flicking) list.cancelFlick()
            root.reset()
            root.session.change({serviceSort:field, serviceAsc:asc})
        }
        Keys.onDownPressed: root.firstRowRequested(heading, true)
    }

    // Use the same geometry for the fixed sort controls and the live values.
    component MetricColumns: RowLayout {
        Layout.minimumWidth: root.metricsWidth
        Layout.maximumWidth: root.metricsWidth
        Layout.preferredWidth: root.metricsWidth
        spacing: root.gap * 2
    }
    Column {
        id: serviceHeader
        width: root.width - root.gap
        visible: !root.startup
        spacing: root.gap
        Note {
            visible: root.height >= C.Style.space(180)
            width: parent.width
            topPadding: root.gap
            text: root.serviceHint
            wrapMode: Text.WordWrap
            maximumLineCount: 3
        }
        Rectangle {
            width: parent.width
            height: columns.implicitHeight
            color: root.barFill
            RowLayout {
                id: columns
                anchors { fill: parent; leftMargin: root.inset; rightMargin: root.endInset }
                spacing: root.gap * 2
                ServiceHeading {
                    field: "name"
                    label: root.words.t("work.name")
                }
                MetricColumns {
                    Repeater {
                        model: ["cpu", "memory", "io"]
                        ServiceHeading {
                            required property int index
                            required property string modelData
                            objectName: "service-heading-" + index
                            field: modelData
                            label: root.stacked ? root.words.t(["work.cpu", "work.memory", "work.disk"][index])
                                                : root.metrics[index]
                            Layout.preferredWidth: index === 2 ? 13 : 10
                        }
                    }
                }
            }
        }
    }

    TaskListView {
        id: list
        objectName: "taskSourceList"
        anchors { top: root.startup ? parent.top : serviceHeader.bottom
                  left: parent.left; right: parent.right; bottom: parent.bottom }
        focus: true
        rowCount: root.rows.length
        // Detach the empty model before Qt cancels pending delegates.
        detachEmpty: true
        pastEnd: size => list.indexAt(root.inset, list.contentY) >= size
        onManualScroll: root.selection = ""
        Accessible.name: root.words.t(root.startup ? "work.startup" : "work.services")
        onActiveFocusChanged: if (activeFocus) {
            if (root.selectedIndex >= 0) root.reveal()
            // Tab can move here before a sort completes. Returning from
            // Processes instead has a specific identity to restore.
            else if (!root.resultsReady && !root.selection) root.firstRowRequested(list, false)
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
            const key = event.key
            if (event.modifiers & ~Qt.KeypadModifier) return
            if (key === Qt.Key_Down && !root.resultsReady && !root.selection)
                root.firstRowRequested(list, true)
            else if (key === Qt.Key_Up || key === Qt.Key_Down)
                root.move(key === Qt.Key_Up ? -1 : 1, false)
            else if (key === Qt.Key_PageUp || key === Qt.Key_PageDown || (root.startup && key === Qt.Key_Space))
                root.move(key === Qt.Key_PageUp ? -1 : 1, true)
            else if (key === Qt.Key_Home) root.focusFirst()
            else if (key === Qt.Key_End) root.pick(root.rows.length - 1)
            else if (!root.startup && [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].includes(key)) {
                if (!event.isAutoRepeat) root.follow(root.selectedIndex, root.selection)
            } else return
            event.accepted = true
        }

        header: Column {
            width: list.width - root.gap
            spacing: root.gap
            Note {
                width: parent.width
                topPadding: root.gap
                visible: root.startup
                text: root.words.t("sources.startupInfo")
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
                visible: root.startup && !root.stacked && root.rows.length > 0
                width: parent.width
                height: Math.max(C.Style.space(28), headings.implicitHeight + 2 * root.gap)
                color: root.barFill
                RowLayout {
                    id: headings
                    anchors { fill: parent; leftMargin: root.inset; rightMargin: root.endInset }
                    Note {
                        Layout.fillWidth: true
                        color: Tone.secondary(root.ink, root.barSurface, .82)
                        text: root.words.t("work.name")
                    }
                    Note {
                        color: Tone.secondary(root.ink, root.barSurface, .82)
                        text: root.words.t("sources.source")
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
                    : root.search ? "work.empty" : root.startup ? "sources.noStartup"
                    : root.report.incomplete ? "sources.unavailable" : "sources.noServices")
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
            readonly property bool cpuPartial: !!record.cpuPartial
            readonly property bool memoryPartial: !!record.memoryPartial
            readonly property bool ioPartial: !!record.ioPartial
            readonly property int cpuMeasured: record.cpuMeasured || 0
            readonly property int memoryMeasured: record.memoryMeasured || 0
            readonly property int ioMeasured: record.ioMeasured || 0
            readonly property int members: record.members || 0
            readonly property bool hasCoverage: cpuMeasured > 0 || memoryMeasured > 0 || ioMeasured > 0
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
            target: root.canJump(record) ? root.rowKey(record) : ""
            description: root.startup ? title.text + ", " + source.text
                : [title.text, unit.text, count,
                    root.metrics[0] + " " + Units.total(cpuText, cpuPartial, root.words, cpuMeasured, members),
                    root.metrics[1] + " " + Units.total(memoryText, memoryPartial, root.words, memoryMeasured, members),
                    root.metrics[2] + " " + Units.total(ioText, ioPartial, root.words, ioMeasured, members)].join(", ")
            Accessible.selectable: true
            Accessible.selected: line.selected
            Accessible.description: actionable ? root.inspectHint(Number.isFinite(record[root.metric])) : ""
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
                columns: root.startup && root.stacked ? 1 : 2
                columnSpacing: root.gap * 2
                rowSpacing: root.gap
                Ink {
                    id: title
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.minimumWidth: 0
                    text: line.record.name || ""
                    font.bold: !root.startup
                    elide: Text.ElideMiddle
                    Accessible.ignored: true
                }
                Note {
                    id: source
                    visible: root.startup
                    text: root.startup ? root.sourceName(line.record.source) : ""
                    Accessible.ignored: true
                }
                MetricColumns {
                    visible: !root.startup
                    Layout.rowSpan: root.stacked || line.hasCoverage ? 1 : 2
                    Repeater {
                        model: root.startup ? 0 : root.metrics.length
                        Ink {
                            required property int index
                            objectName: "service-value-" + index
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.preferredWidth: index === 2 ? 13 : 10
                            horizontalAlignment: Text.AlignRight
                            text: index === 0 ? Units.total(line.cpuText, line.cpuPartial)
                                : index === 1 ? Units.total(line.memoryText, line.memoryPartial)
                                : Units.total(line.ioText, line.ioPartial)
                            font.pixelSize: root.stacked ? C.Style.font.bodySmall : C.Style.font.body
                            fontSizeMode: Text.HorizontalFit
                            minimumPixelSize: Math.min(C.Style.font.caption, C.Style.space(10))
                            font.features: ({ "tnum": 1 })
                            Accessible.ignored: true
                        }
                    }
                }
                // Align each fraction with the reading it qualifies. The
                // denominator also supplies the process count for the row.
                Item {
                    visible: !root.startup
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.columnSpan: root.stacked || line.hasCoverage ? 2 : 1
                    implicitHeight: memberLabel.implicitHeight
                    Note {
                        id: unit
                        color: line.secondary
                        width: Math.max(0, (line.hasCoverage ? fractions.x + fractions.unused : memberLabel.x) - root.gap * 2)
                        text: line.record.unit || ""
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Math.ceil(C.Style.font.bodySmall * .75)
                        elide: Text.ElideMiddle
                        Accessible.ignored: true
                    }
                    Note {
                        id: memberLabel
                        visible: !line.hasCoverage
                        anchors.right: parent.right
                        text: line.count
                        color: line.secondary
                        Accessible.ignored: true
                    }
                    MetricColumns {
                        id: fractions
                        visible: line.hasCoverage
                        anchors.right: parent.right
                        width: root.metricsWidth
                        readonly property var first: counts.count ? counts.itemAt(0) : null
                        readonly property real unused: first ? Math.max(0, first.width - first.implicitWidth) : 0
                        Repeater {
                            id: counts
                            model: line.hasCoverage ? 3 : 0
                            Note {
                                required property int index
                                objectName: "service-coverage-" + index
                                readonly property int measured: index === 0 ? line.cpuMeasured
                                    : index === 1 ? line.memoryMeasured : line.ioMeasured
                                text: measured ? Units.number(measured, 0) + "/" + Units.number(line.members, 0) : ""
                                color: line.secondary
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: index === 2 ? 13 : 10
                                horizontalAlignment: Text.AlignRight
                                fontSizeMode: Text.HorizontalFit
                                minimumPixelSize: countWidth.font.pixelSize
                                font.features: ({ "tnum": 1 })
                                Accessible.ignored: true
                            }
                        }
                    }
                }
            }
        }
    }
    ScrollEdge { viewport: list }
    // As in Processes, keep keyboard focus visible after a selection
    // disappears. Enter must wait for the user to choose another row.
    Rectangle {
        objectName: "sourceFocus"
        visible: list.activeFocus && root.selectedIndex < 0
        anchors.fill: list
        color: "transparent"
        border.color: root.accent
        radius: C.Style.cornerRadius
    }
}
