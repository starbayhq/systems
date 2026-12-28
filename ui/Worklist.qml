pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui as Ui
import "Tone.js" as Tone
import "Units.js" as Units

FocusScope {
    id: root
    required property var session
    readonly property var strings: session.strings
    readonly property var query: session.query
    readonly property var result: session.tasks || ({})
    readonly property var rows: result.rows || []
    // A periodic refresh of the same query should not take focus from its controls.
    property int displayedRevision: -1
    // Moving the highlight changes only the detail request. The displayed
    // rows are still safe to navigate until a sort, filter or page change.
    property int selectionRevision: -1
    readonly property bool choosingRow: !resultsReady && selectionRevision === session.revision
        && !!session.tasks && session.ready && !session.failed
    readonly property bool canNavigate: resultsReady || choosingRow
    property var pageMove: null
    property int topRevision: -1
    readonly property bool turningPage: pageMove?.revision === session.revision
    readonly property int lastRow: (turningPage ? Math.min(query.limit, count - pageMove.offset) : rows.length) - 1
    onResultChanged: {
        const changed = displayedRevision !== session.sentRevision
        displayedRevision = session.tasks ? session.sentRevision : -1
        // Scrolling before the reply would flash the old page's first rows.
        if (topRevision >= 0 && topRevision === displayedRevision) {
            topRevision = -1
            table.positionViewAtBeginning()
        }
        if (turningPage) Qt.callLater(pickPageRow, displayedRevision)
        // A task can move between collapsed groups or pages without ever
        // occupying a row in this page. Its local index stays -1 throughout.
        else if (session.followSelection && query.selected
                 && (changed || result.selectedOffset !== undefined || result.selectedParent))
            Qt.callLater(revealSelection)
    }
    // Clearing waiting precedes publication of the new rows.
    readonly property bool resultsReady: !!session.tasks && session.sentRevision === session.revision
        && displayedRevision === session.revision
    property int firstRequested: -1
    onResultsReadyChanged: if (resultsReady && firstRequested >= 0) Qt.callLater(pickFirst)
    readonly property int count: result.count || 0
    readonly property int offset: result.offset || 0
    readonly property int selection: query.selected ? rows.findIndex(row => row.key === query.selected) : -1
    readonly property var selected: selection < 0 ? null : rows[selection]
    readonly property bool apps: query.mode === "apps"
    readonly property bool startup: query.mode === "startup"
    readonly property bool sources: startup || query.mode === "services"
    readonly property bool childrenShown: !!selected?.group && !!rows[selection + 1]?.child
    onSelectionChanged: if (session.followSelection && query.selected) Qt.callLater(revealSelection)
    readonly property bool compact: width < Style.space(540)
    readonly property int gap: Style.space(4)
    readonly property int margin: Style.space(compact ? 4 : 8)
    readonly property int gutter: apps ? Style.space(compact ? 16 : 20) : 0
    readonly property int nameInset: margin + gutter
    readonly property string cpuLabel: strings.t("usage.cpu")
    readonly property string memoryLabel: strings.t("usage.memory")
    readonly property string ioLabel: strings.t("usage.io")
    readonly property string pidLabel: strings.t("work.pid")
    readonly property int rowHeight: Style.space(height < Style.space(380) ? 24 : 28)
    readonly property color ink: Commons.Color.menu.text
    readonly property color accent: Tone.accent(ink, Commons.Color.menu.background, Commons.Color.accent)
    readonly property color selectedFill: Tone.selection(ink, Commons.Color.menu.background, Commons.Color.menu.selectedBackground)
    readonly property color selectedInk: Tone.accent(ink, Qt.tint(Commons.Color.menu.background, selectedFill), Commons.Color.menu.selectedText)
    readonly property int extra: Math.max(0, Math.min(Style.space(32), Math.floor((width - Style.space(620)) / 9)))
    readonly property int userWidth: apps || width < Style.space(620) ? 0 : Style.space(80) + extra
    readonly property int pidWidth: apps ? 0 : Style.space(compact ? 56 : 68) + extra
    readonly property int cpuWidth: Style.space(apps ? (compact ? 70 : 96) : (compact ? 56 : 72)) + extra
    readonly property int memoryWidth: Style.space(apps ? (compact ? 80 : 96) : (compact ? 68 : 84)) + extra
    readonly property int ioWidth: Style.space(compact ? 84 : apps ? 116 : 104) + extra
    readonly property int nameWidth: Math.max(0, width - userWidth - pidWidth - cpuWidth - memoryWidth - ioWidth - gap)

    function focusSearch() {
        inspector.cancel()
        filter.forceActiveFocus()
        filter.selectAll()
    }

    function requestFirst() {
        firstRequested = session.revision
        session.flushQuery()
        pickFirst()
    }

    function pickFirst() {
        if (!resultsReady) return
        const wanted = filter.activeFocus && firstRequested === session.revision
        firstRequested = -1
        if (wanted) {
            if (sources) sourceView.item?.focusFirst()
            else pick(0, false)
        }
    }

    function focusRows() {
        if (sources) sourceView.item?.forceActiveFocus()
        else table.forceActiveFocus()
    }
    function detachSelection() {
        session.followSelection = false
        pageMove = null
    }
    function showProcess(key) {
        if (!resultsReady || inspector.confirming || session.paused || session.pausePending
                || !/^[1-9]\d{0,9}:\d{1,20}$/.test(key)) return
        session.followSelection = true
        refine({mode:"processes", search:"", selected:key})
        table.forceActiveFocus()
    }
    function changeMode(mode) {
        if (mode === query.mode) return
        if ((startup || mode === "startup") && (session.paused || session.pausePending))
            return session.announce("work.resumeTabs")
        const changes = {mode}
        if (sources || mode === "services" || mode === "startup") changes.search = ""
        if (mode === "startup") { changes.scope = ""; changes.scopeName = "" }
        if (mode === "apps" && query.sort === "pid") { changes.sort = "cpu"; changes.asc = false }
        // Loading a different list can otherwise take focus from the tabs.
        const keepFocus = tabs.activeFocus
        refine(changes)
        if (keepFocus) tabs.forceActiveFocus()
    }

    function dismissInput() {
        if (inspector.confirming) {
            inspector.cancel()
        } else if (filter.text.length || query.search) {
            refine({ search: "" })
            focusRows()
        } else {
            return false
        }
        return true
    }

    function refine(changes) {
        firstRequested = -1
        pageMove = null
        inspector.cancel()
        session.change(Object.assign({ offset: 0, selected: "", expanded: "" }, changes))
        topRevision = session.revision
    }

    function page(direction, selectEdge = false) {
        if (!canNavigate && !(selectEdge && turningPage)) return
        const from = turningPage ? pageMove.offset : offset
        const next = Math.max(0, from + direction * query.limit)
        if (next >= count || next === from) return
        inspector.cancel()
        // Turning a page by keyboard clears the key until the edge row arrives.
        if (selectEdge) inspector.reserveSpace()
        session.change({ offset: next, selected: "" })
        pageMove = selectEdge ? { revision: session.revision, offset: next,
                                  index: direction > 0 ? 0 : from - next - 1 } : null
        if (!selectEdge || direction > 0) topRevision = session.revision
        table.forceActiveFocus()
    }

    function pickPageRow(revision) {
        const move = pageMove
        if (!move || revision !== move.revision) return
        pageMove = null
        if (!table.activeFocus || !resultsReady || revision !== displayedRevision
            || offset !== move.offset || query.selected) return
        pick(move.index, false)
    }

    function returnToGroup() {
        if (!resultsReady || !query.expanded) return
        const index = rows.findIndex(row => row.group && row.key === query.expanded)
        if (index >= 0) pick(index, false)
        else if (result.parent?.key === query.expanded) {
            inspector.cancel()
            session.followSelection = true
            session.change({ offset: result.parentOffset, selected: query.expanded })
        }
    }

    function pick(index, toggle) {
        const row = rows[index]
        if (!row || !canNavigate || (toggle && !resultsReady)) return
        if (table.flicking) table.cancelFlick()
        inspector.cancel()
        table.forceActiveFocus()
        session.followSelection = true
        const changes = { selected: row.key }
        if (toggle && row.group)
            changes.expanded = query.expanded === row.key ? "" : row.key
        if (toggle || row.key !== query.selected) {
            session.change(changes)
            if (!toggle) selectionRevision = session.revision
        }
        table.positionViewAtIndex(index, ListView.Contain)
    }

    function revealSelection() {
        if (!resultsReady || !session.followSelection || table.moving || !query.selected) return
        // A confirmation moves focus to Cancel. Keep its row in sight on
        // resize, without taking focus back or paging to a different result.
        if (!table.focus && !(inspector.confirming && selection >= 0)) return
        // A newly selected task can move to another page when a group folds
        // or a live sort changes. Never substitute a different row at its old index.
        if (selection < 0) {
            if (result.detail?.key !== query.selected) return
            if (result.selectedOffset !== undefined && result.selectedOffset !== query.offset)
                session.change({ offset: result.selectedOffset })
            else if (apps && result.selectedParent && result.selectedParent !== query.expanded)
                session.change({ expanded: result.selectedParent })
            return
        }
        if (childrenShown) table.positionViewAtIndex(selection + 1, ListView.Contain)
        table.positionViewAtIndex(selection, ListView.Contain)
    }

    function highlight(index) {
        // Accumulate navigation while the requested page is loading. Resolve
        // the row's identity only after that exact page has been published.
        if (turningPage) pageMove.index = index
        else pick(index, false)
    }

    function move(step, byScreen = false) {
        if ((!canNavigate && !turningPage) || lastRow < 0 || !table.height) return
        // Start at the visible edge after a manual scroll. A live sort can
        // also move a followed task out of view before its queued reveal.
        // Keep navigating from its new index, or wait for its new page.
        if (selection < 0 && session.followSelection && query.selected
                && (result.selectedOffset !== undefined || result.selectedParent)) return
        if (!turningPage && (selection < 0 || (!table.selectionVisible && !session.followSelection))) {
            const fromEnd = byScreen ? step > 0 : step < 0 && !session.followSelection
            const edge = fromEnd ? table.lastFull : table.firstFull
            return pick(Math.max(0, Math.min(lastRow, edge)), false)
        }
        // Page keys move through the visible list even when there are fewer
        // than 50 matches. Cross the data page only after reaching its edge.
        const from = turningPage ? pageMove.index : selection
        if (from + step < 0 || from + step > lastRow) return page(step, true)
        const stride = byScreen ? Math.max(1, Math.floor(table.height / rowHeight) - 1) : 1
        highlight(Math.max(0, Math.min(lastRow, from + step * stride)))
    }

    Keys.onPressed: function(event) {
        if (event.matches(StandardKey.Find) || (!filter.activeFocus && event.text === "/")) {
            focusSearch()
            event.accepted = true
        }
    }

    GridLayout {
        id: tools
        anchors { top: parent.top; left: parent.left; right: parent.right }
        readonly property bool stacked: width < tabs.implicitWidth + Style.space(346)
        columns: stacked ? 2 : 3
        columnSpacing: root.gap
        rowSpacing: root.gap

        Ui.ButtonGroup {
            id: tabs
            objectName: "task-modes"
            Layout.columnSpan: tools.stacked ? 2 : 1
            visible: implicitWidth <= tools.width
            fontFamily: Style.font.menuFamily
            fontSize: root.compact ? Style.font.bodySmall : Style.font.body
            foreground: root.ink
            background: Commons.Color.menu.background
            accent: root.accent
            spacing: root.gap
            options: [
                {value: "apps", label: root.strings.t("work.apps")},
                {value: "processes", label: root.strings.t("work.processes")},
                {value: "services", label: root.strings.t("work.services")},
                {value: "startup", label: root.strings.t("work.startup")}
            ]
            value: root.query.mode
            onChanged: mode => root.changeMode(mode)
        }
        GridLayout {
            visible: !tabs.visible
            Layout.fillWidth: true
            Layout.columnSpan: 2
            columns: 2
            rowSpacing: root.gap
            columnSpacing: root.gap
            Repeater {
                model: tabs.options
                Press {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    chosen: root.query.mode === modelData.value
                    Accessible.checked: chosen
                    text: modelData.label
                    onClicked: root.changeMode(modelData.value)
                }
            }
        }
        Item {
            Layout.fillWidth: true
            Layout.columnSpan: root.startup ? 2 : 1
            Layout.preferredHeight: filter.implicitHeight
            Layout.leftMargin: root.gap
            Layout.rightMargin: root.gap

            Ui.TextField {
                id: filter
                font.family: Style.font.menuFamily
                anchors.fill: parent
                text: root.query.search
                maximumLength: 128
                foreground: root.ink
                accent: root.accent
                clip: true
                trailingPadding: clearFilter.visible ? clearFilter.width : 0
                readonly property string filterHint: root.strings.t(root.startup ? "sources.findStartup"
                    : root.sources ? "sources.findServices" : root.apps ? "work.findApp" : "work.search")
                placeholderText: width < Style.space(224) ? root.strings.t("work.filter") : filterHint
                placeholderTextColor: Util.alpha(root.ink, 0.76)
                Accessible.name: filterHint
                onTextEdited: root.refine({ search: text })
                onActiveFocusChanged: if (!activeFocus) root.firstRequested = -1
                onAccepted: root.requestFirst()
                Keys.onDownPressed: root.requestFirst()
                Keys.onEscapePressed: if (!root.dismissInput()) root.focusRows()
                background: Rectangle {
                    color: Util.alpha(root.ink, 0.04)
                    border.color: filter.activeFocus ? root.accent : Util.alpha(root.ink, 0.45)
                }
            }
            Press {
                id: clearFilter
                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                visible: filter.length > 0
                bordered: false
                text: "×"
                Accessible.name: root.strings.t("work.clear")
                onClicked: root.dismissInput()
            }
        }
        Setting {
            visible: !root.startup
            checked: root.query.mine
            enabled: !root.query.scope
            text: root.strings.t(root.compact ? "work.mineShort" : "work.mine")
            tooltipText: root.compact ? root.strings.t("work.mine") : ""
            onClicked: root.refine({ mine: !checked })
        }
    }

    component Cell: Ink {
        height: root.rowHeight
        horizontalAlignment: Text.AlignRight
        verticalAlignment: Text.AlignVCenter
        rightPadding: root.margin
        leftPadding: root.gap
        font.pixelSize: root.compact ? Style.font.bodySmall : Style.font.body
        font.features: ({ "tnum": 1 })
    }

    component Heading: Rectangle {
        id: heading
        required property string field
        property bool sortable: field !== "user"
        readonly property bool current: root.query.sort === field
        readonly property string label: {
            if (root.apps && field === "cpu" && !root.compact) return root.strings.t("work.processor")
            if (field === "memory") return root.strings.t("memory")
            if (root.apps && field === "io") return root.strings.t(root.compact ? "work.disk" : "usage.io")
            return root.strings.t("work." + field)
        }
        function sort() {
            if (!sortable || !visible || !enabled) return
            // Keep the inspector's task, but stay at the top of the new order
            // when the rows refresh or focus returns to the list.
            root.detachSelection()
            if (table.flicking) table.cancelFlick()
            root.refine({ sort: field, selected: root.query.selected, expanded: root.query.expanded,
                          asc: current ? !root.query.asc : field === "name" || field === "pid" })
        }

        height: root.rowHeight
        activeFocusOnTab: sortable
        color: mouse.containsMouse || activeFocus ? Util.alpha(root.ink, 0.08) : "transparent"
        border.color: activeFocus ? root.accent : "transparent"
        Accessible.role: sortable ? Accessible.Button : Accessible.StaticText
        Accessible.name: current ? label + ", " + root.strings.t(root.query.asc ? "work.ascending" : "work.descending") : label
        Accessible.onPressAction: sort()
        Keys.onReturnPressed: sort()
        Keys.onEnterPressed: sort()
        Keys.onSpacePressed: sort()
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: heading.field === "name" ? root.nameInset : root.gap
            anchors.rightMargin: root.margin
            spacing: root.gap
            // Keep the column label on the same edge as its values when sorting.
            layoutDirection: heading.field === "name" ? Qt.LeftToRight : Qt.RightToLeft
            Ink {
                text: heading.label
                font.bold: heading.current
                font.pixelSize: Style.font.bodySmall
            }
            Ink {
                id: sortMark
                visible: heading.current
                Layout.minimumWidth: implicitWidth
                text: root.query.asc ? "↑" : "↓"
                color: root.accent
                font.bold: true
                font.pixelSize: Style.font.bodySmall
                Accessible.ignored: true
            }
            Item { Layout.fillWidth: true }
        }
        MouseArea {
            id: mouse
            anchors.fill: parent
            enabled: heading.sortable
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: heading.sort()
        }
    }

    RowLayout {
        id: scopeBar
        anchors { top: tools.bottom; topMargin: root.gap * 2; left: parent.left; right: parent.right }
        visible: !!root.query.scope
        height: visible ? implicitHeight : 0
        Ink {
            Layout.fillWidth: true
            text: root.strings.t("scope").arg(root.query.scopeName || "")
            elide: Text.ElideMiddle
        }
        Press {
            text: root.strings.t("clearScope")
            onClicked: root.refine({scope:"", scopeName:"", mine:false})
        }
    }

    Rectangle {
        id: header
        visible: !root.sources
        anchors { top: scopeBar.bottom; topMargin: scopeBar.visible ? root.gap : 0; left: parent.left; right: parent.right }
        height: root.rowHeight
        color: Util.alpha(root.ink, 0.055)
        Row {
            Heading { field: "name"; width: root.nameWidth }
            Heading { field: "user"; visible: width > 0; width: root.userWidth }
            Heading { field: "pid"; visible: width > 0; width: root.pidWidth }
            Heading { field: "cpu"; width: root.cpuWidth }
            Heading { field: "memory"; width: root.memoryWidth }
            Heading { field: "io"; width: root.ioWidth }
        }
    }

    Loader {
        id: sourceView
        active: root.sources
        visible: active
        focus: active
        anchors { top: scopeBar.bottom; bottom: parent.bottom; left: parent.left; right: parent.right }
        sourceComponent: TaskSources {
            focus: true
            session: root.session
            resultsReady: root.resultsReady
            onJump: key => root.showProcess(key)
        }
    }
    ListView {
        id: table
        visible: !root.sources
        anchors { top: header.bottom; left: parent.left; right: parent.right }
        // Give the last visible row a complete hit target above the inspector.
        height: Math.max(0, Math.floor((inspector.y - y) / root.rowHeight) * root.rowHeight)
        snapMode: ListView.SnapToItem
        clip: true
        focus: !root.sources
        activeFocusOnTab: true
        keyNavigationEnabled: false
        boundsBehavior: Flickable.StopAtBounds
        readonly property int firstFull: Math.ceil((contentY - originY) / root.rowHeight)
        readonly property int lastFull: Math.floor((contentY - originY + height) / root.rowHeight) - 1
        readonly property bool selectionVisible: root.selection >= 0
            && root.selection >= firstFull && root.selection <= lastFull
        onMovementStarted: root.detachSelection()
        onActiveFocusChanged: {
            if (!activeFocus) root.pageMove = null
            else if (root.session.followSelection && root.query.selected) Qt.callLater(root.revealSelection)
        }
        onHeightChanged: if (visible && root.session.followSelection && root.query.selected)
            Qt.callLater(root.revealSelection)
        // Changing a numeric model resets the entire view. Only grow or trim
        // the tail when the last page changes size, keeping scrolled rows alive.
        model: ListModel {
            readonly property int size: root.rows.length
            onSizeChanged: {
                if (size < count) {
                    // When *all* visible rows disappear Qt otherwise jumps
                    // to the beginning, exposing an unrelated selection.
                    const pastEnd = size > 0 && !root.session.followSelection && size <= table.firstFull
                    remove(size, count - size)
                    if (pastEnd) table.positionViewAtEnd()
                }
                while (count < size) append({})
            }
        }
        // Recycle cells on jumps and limit how many offscreen readings
        // are formatted on every live reorder.
        reuseItems: true
        cacheBuffer: 2 * root.rowHeight
        currentIndex: -1
        Accessible.role: Accessible.List
        Accessible.name: root.strings.t(root.apps ? "work.apps" : "work.processes")

        Keys.onPressed: function(event) {
            const key = Util.readingKey(event)
            const row = table.selectionVisible ? root.selected : null
            if (key === Qt.Key_Down || key === Qt.Key_Up) root.move(key === Qt.Key_Down ? 1 : -1)
            else if (key === Qt.Key_Home) root.highlight(0)
            else if (key === Qt.Key_End) root.highlight(root.lastRow)
            else if (key === Qt.Key_PageDown || key === Qt.Key_PageUp) root.move(key === Qt.Key_PageDown ? 1 : -1, true)
            else if (key === Qt.Key_Left && (row?.child || (!root.query.selected && root.result.parent))) root.returnToGroup()
            else if (row?.group && (key === Qt.Key_Left || key === Qt.Key_Right)) {
                const expanded = root.query.expanded === row.key
                if ((key === Qt.Key_Right) !== expanded) root.pick(root.selection, true)
                else if (expanded) root.move(1)
            } else if (key === Qt.Key_Return || key === Qt.Key_Enter || key === Qt.Key_Space) {
                if (!root.resultsReady || root.turningPage || event.isAutoRepeat) {
                    event.accepted = true
                    return
                }
                if (!row && root.session.followSelection && root.selection >= 0) root.revealSelection()
                else if (!row) root.move(1)
                else if (key !== Qt.Key_Space && row.windowPid && !row.background && !root.session.paused)
                    root.session.visit(row.windowPid)
                else if (row.group) root.pick(root.selection, true)
            } else if (key === Qt.Key_Delete && !event.isAutoRepeat) {
                if (row) inspector.ask(false)
            } else return
            event.accepted = true
        }

        Controls.ScrollBar.vertical: Controls.ScrollBar {
            anchors.right: parent.right
            policy: table.contentHeight > table.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
            width: root.gap
            onPressedChanged: if (pressed) root.detachSelection()
            padding: 0
            background: Item {}
            contentItem: Rectangle { color: Util.alpha(root.ink, 0.38) }
        }

        delegate: Rectangle {
            id: lineItem
            required property int index
            readonly property var itemRow: root.rows[index] || ({})
            // A new snapshot replaces each row object. Keep unchanged values
            // from reformatting the cells and their screen reader description.
            readonly property real cpu: itemRow.cpu ?? NaN
            readonly property real memory: itemRow.memory ?? NaN
            readonly property real io: itemRow.io ?? NaN
            readonly property int pid: itemRow.pid || 0
            readonly property bool grouped: !!itemRow.group
            readonly property int members: itemRow.members || 0
            readonly property string label: inspector.displayName(itemRow)
            readonly property bool chosen: itemRow.key === root.query.selected
            width: table.width
            height: root.rowHeight
            radius: Style.cornerRadius
            color: chosen ? root.selectedFill : hover.containsMouse ? Util.alpha(root.ink, .04) : "transparent"
            Accessible.role: Accessible.ListItem
            Accessible.name: label
            Accessible.selected: chosen
            Accessible.selectable: true
            Accessible.expandable: grouped
            Accessible.expanded: grouped && root.query.expanded === itemRow.key
            Accessible.description: [
                grouped ? inspector.processCount(members) : pid ? root.pidLabel + " " + pid : "",
                root.cpuLabel + " " + cpuCell.text,
                root.memoryLabel + " " + memoryCell.text,
                root.ioLabel + " " + ioCell.text,
                grouped ? root.strings.t("work.toggle") : ""
            ].filter(value => !!value).join(". ")
            Accessible.onPressAction: root.pick(index, true)
            Row {
                Cell {
                    width: root.nameWidth
                    leftPadding: root.nameInset + (lineItem.itemRow.child ? root.gutter : 0)
                    rightPadding: root.margin + (ownerLabel.visible ? ownerLabel.width + root.gap * 2 : 0)
                    horizontalAlignment: Text.AlignLeft
                    font.bold: lineItem.chosen || lineItem.grouped
                    elide: lineItem.grouped ? Text.ElideMiddle : Text.ElideRight
                    text: lineItem.grouped ? lineItem.label + " (" + Commons.I18n.formatNumber(lineItem.members) + ")"
                                           : lineItem.itemRow.name || ""
                    Ink {
                        id: ownerLabel
                        anchors { right: parent.right; rightMargin: root.margin; verticalCenter: parent.verticalCenter }
                        visible: !!lineItem.itemRow.child && !!lineItem.itemRow.pid
                            && lineItem.itemRow.windowPid === lineItem.itemRow.pid
                            && root.nameWidth >= implicitWidth + Style.space(174)
                        text: root.strings.t("work.windowOwner")
                        font.pixelSize: Style.font.bodySmall
                        opacity: .8
                    }
                    Item {
                        visible: root.apps && (lineItem.grouped || !!lineItem.itemRow.child)
                        anchors { left: parent.left; leftMargin: root.margin }
                        width: root.gutter
                        height: root.rowHeight
                        Ink {
                            visible: lineItem.grouped
                            anchors.centerIn: parent
                            text: "›"
                            rotation: root.query.expanded === lineItem.itemRow.key ? 90
                                : Commons.I18n.rightToLeft ? 180 : 0
                            font.pixelSize: Style.font.heading
                            font.bold: true
                            Accessible.ignored: true
                        }
                        Rectangle {
                            visible: !!lineItem.itemRow.child
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: 1
                            height: root.rows[lineItem.index + 1]?.child ? parent.height : parent.height / 2
                            color: Util.alpha(root.ink, 0.36)
                        }
                        Rectangle {
                            visible: !!lineItem.itemRow.child
                            anchors { left: parent.horizontalCenter; verticalCenter: parent.verticalCenter }
                            width: root.gutter
                            height: 1
                            color: Util.alpha(root.ink, 0.36)
                        }
                    }
                }
                Cell {
                    visible: width > 0
                    width: root.userWidth
                    text: lineItem.itemRow.user || ""
                }
                Cell {
                    visible: width > 0
                    width: root.pidWidth
                    text: visible && lineItem.pid ? Commons.I18n.formatNumber(lineItem.pid) : "–"
                }
                Cell {
                    id: cpuCell
                    width: root.cpuWidth
                    text: Units.pretty(lineItem.cpu, "%", root.compact && lineItem.cpu >= 100 ? 0 : 1)
                }
                Cell {
                    id: memoryCell
                    width: root.memoryWidth
                    text: Units.memory(lineItem.memory)
                }
                Cell {
                    id: ioCell
                    width: root.ioWidth
                    text: Units.friendly(lineItem.io, "B/s")
                }
            }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Util.alpha(root.ink, 0.07) }
            Rectangle { visible: lineItem.chosen; height: parent.height; width: Style.space(3); color: root.selectedInk }
            Rectangle {
                anchors { fill: parent; rightMargin: root.gap }
                visible: lineItem.chosen && table.activeFocus
                color: "transparent"
                border.color: root.selectedInk
                radius: Style.cornerRadius
            }
            MouseArea {
                id: hover
                property string pressedKey
                property var pressedWindow
                property bool pressedArrow
                function overArrow(x) {
                    return lineItem.grouped && (Commons.I18n.rightToLeft ? width - x : x) < root.nameInset
                }
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onPressed: mouse => {
                    root.detachSelection()
                    pressedKey = lineItem.itemRow.key
                    pressedWindow = lineItem.itemRow.windowPid
                    pressedArrow = overArrow(mouse.x)
                }
                onClicked: mouse => {
                    if (pressedKey === lineItem.itemRow.key && pressedArrow === overArrow(mouse.x))
                        root.pick(lineItem.index, pressedArrow)
                }
                onDoubleClicked: mouse => {
                    const r = lineItem.itemRow
                    if (pressedArrow || overArrow(mouse.x) || !root.resultsReady
                            || pressedKey !== r.key || pressedWindow !== r.windowPid || r.key !== root.query.selected) return
                    if (r.windowPid && !r.background && !root.session.paused) root.session.visit(r.windowPid)
                    else if (r.group) root.pick(lineItem.index, true)
                }
            }
        }

        Ink {
            anchors.centerIn: parent
            visible: !root.rows.length
            text: root.strings.t(!root.resultsReady ? "work.loading" : "work.empty")
        }
    }

    Rectangle {
        visible: table.visible && table.activeFocus && !table.selectionVisible
        anchors.fill: table
        color: "transparent"
        border.color: root.accent
        radius: Style.cornerRadius
    }

    WorkInspector {
        id: inspector
        visible: !root.sources
        anchors { left: parent.left; right: parent.right; bottom: pager.top }
        availableHeight: pager.y - header.y - header.height - root.rowHeight * (confirming ? 1 : 2)
        session: root.session
        resultsReady: root.resultsReady
        choosingRow: root.choosingRow
        onReturnToList: table.forceActiveFocus()
        onToggle: root.pick(root.selection, true)
        onShowRelated: key => root.showProcess(key)
        onShowOwner: key => {
            root.session.followSelection = true
            root.session.change({expanded:root.query.selected, selected:key})
            table.forceActiveFocus()
        }
    }

    RowLayout {
        id: pager
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        spacing: root.gap * 2
        visible: !root.sources && (paging || continued)
        height: visible ? Math.max(Style.space(28), implicitHeight) : 0
        readonly property bool continued: !!root.result.parent && (!root.selected || !!root.selected.child)
        readonly property bool paging: root.offset > 0 || root.rows.length < root.count
        Ink {
            Layout.fillWidth: true
            text: pager.continued ? root.strings.t("work.continued").arg(inspector.displayName(root.result.parent))
                : !root.selected && !inspector.confirming ? root.strings.t(root.apps ? "work.appHint" : "work.hint") : ""
            font.pixelSize: Style.font.bodySmall
        }
        Ink {
            text: root.strings.t("work.range")
                .arg(Commons.I18n.formatNumber(root.rows.length ? root.offset + 1 : 0))
                .arg(Commons.I18n.formatNumber(root.offset + root.rows.length))
                .arg(Commons.I18n.formatNumber(root.count))
            font.pixelSize: Style.font.bodySmall
        }
        Press {
            visible: pager.paging
            text: Commons.I18n.rightToLeft ? "→" : "←"
            opacity: enabled ? 1 : 0.48
            enabled: root.offset > 0
            Accessible.name: root.strings.t("work.previous")
            onClicked: root.page(-1)
        }
        Press {
            visible: pager.paging
            text: Commons.I18n.rightToLeft ? "←" : "→"
            opacity: enabled ? 1 : 0.48
            enabled: root.offset + root.query.limit < root.count
            Accessible.name: root.strings.t("work.next")
            onClicked: root.page(1)
        }
    }
}
