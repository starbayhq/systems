pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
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
    readonly property string rateHint: result.firstSample
        ? strings.t(session.paused ? "work.resumeRates" : "work.firstRates") : ""
    readonly property string coverageNote: result.incomplete ? "work.incomplete"
        : result.groupingIncomplete ? "work.groupingIncomplete"
        : result.windowsLimited ? "work.windowsLimited" : ""
    // A periodic refresh of the same query should not take focus from its controls.
    property int displayedRevision: -1
    // Moving the highlight changes only the detail request. The displayed
    // rows are still safe to navigate until a sort, filter or page change.
    property int selectionRevision: -1
    readonly property bool choosingRow: !resultsReady && selectionRevision === session.revision
        && !!session.tasks && session.ready && !session.failed
    readonly property bool canNavigate: resultsReady || choosingRow
    property var pageMove: null
    // Remember only the link into Processes, never a copy of a service
    // reading. Reapply the current ownership and group filters on return.
    property var serviceOrigin: null
    readonly property bool backToService: !!serviceOrigin && query.mode === "processes"
        && !inspector.confirming && !filter.text.length && !query.search
    property int topRevision: -1
    readonly property bool turningPage: pageMove?.revision === session.revision
    readonly property int requestedOffset: turningPage && !resultsReady ? pageMove.offset : offset
    readonly property int lastRow: (turningPage && !resultsReady
        ? Math.min(query.limit, count - pageMove.offset) : rows.length) - 1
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
    // Down may arrive before a filter or sort has finished. Only move focus
    // for that exact request, and cancel it as soon as the user moves away.
    property var firstRequest: null
    onResultsReadyChanged: if (resultsReady && firstRequest) Qt.callLater(pickFirst)
    Connections {
        target: root.firstRequest?.origin ?? null
        function onActiveFocusChanged() {
            if (!target?.activeFocus) root.firstRequest = null
        }
    }
    readonly property int count: result.count || 0
    readonly property int offset: result.offset || 0
    readonly property int selection: query.selected ? rows.findIndex(row => row.key === query.selected) : -1
    readonly property var selected: selection < 0 ? null : rows[selection]
    readonly property bool canFollow: !sources && !!query.selected && result.detail?.key === query.selected
        && (selection >= 0 || result.selectedOffset !== undefined || !!result.selectedParent)
    readonly property bool following: canFollow && session.followSelection && resultsReady
        && table.focus && !table.moving && !inspector.confirming && result.detail.visible === true
    readonly property bool apps: query.mode === "apps"
    readonly property bool startup: query.mode === "startup"
    readonly property bool sources: startup || query.mode === "services"
    readonly property bool childrenShown: !!selected?.group && !!rows[selection + 1]?.child
    onSelectionChanged: if (session.followSelection && query.selected) Qt.callLater(revealSelection)
    readonly property bool compact: width < Math.max(Style.space(540), Style.font.body * 36)
    readonly property int gap: Style.space(4)
    readonly property int margin: Style.space(compact ? 4 : 8)
    readonly property int gutter: apps ? Style.space(compact ? 16 : 20) : 0
    readonly property int nameInset: margin + gutter
    readonly property string cpuLabel: strings.t("usage.cpu")
    readonly property string memoryLabel: strings.t("usage.memory")
    readonly property string ioLabel: strings.t("usage.io")
    readonly property string pidLabel: strings.t("work.pid")
    readonly property int rowHeight: Math.max(Style.space(height < Style.space(380) ? 24 : 28),
        Math.ceil(figures.height) + 1)
    readonly property color ink: Commons.Color.menu.text
    readonly property color accent: Tone.accent(ink, Commons.Color.menu.background, Commons.Color.accent)
    readonly property color selectedFill: Tone.selection(ink, Commons.Color.menu.background, Commons.Color.menu.selectedBackground)
    readonly property color selectedInk: Tone.accent(ink, Qt.tint(Commons.Color.menu.background, selectedFill), Commons.Color.menu.selectedText)
    readonly property int extra: Math.max(0, Math.min(Style.space(32), Math.floor((width - Style.space(620)) / 9)))
    // Keep the active order visible if a wide window is tiled more narrowly.
    readonly property int userWidth: apps ? 0 : width >= Math.max(Style.space(620), Style.font.body * 38) ? Style.space(80) + extra
        : query.sort === "user" ? Style.space(68) : 0
    readonly property int pidWidth: apps ? 0 : Style.space(compact ? 56 : 68) + extra
    // Measure once per font, not once per task. Keep the columns stationary
    // as rates and partial markers change, leaving room to identify the task.
    TextMetrics {
        id: figures
        font.family: Style.font.menuFamily
        font.pixelSize: root.compact ? Style.font.bodySmall : Style.font.body
        text: "88.8 MB/s*"
    }
    readonly property var metricWidths: {
        const unit = figures.advanceWidth / 10
        const fit = (usual, chars) => Math.max(Style.space(usual) + extra, Math.ceil(chars * unit) + margin + gap)
        const cpu = fit(apps ? (compact ? 70 : 96) : (compact ? 56 : 72), apps ? 7 : 6)
        const memory = fit(apps ? (compact ? 80 : 96) : (compact ? 68 : 84), 8)
        const io = fit(compact ? 84 : apps ? 116 : 104, apps ? 10 : 9)
        const name = Math.max(Style.space(86), Math.min(width * .29, 10 * unit))
        const available = width - userWidth - pidWidth - gap - gutter - name
        const scale = Math.max(0, Math.min(1, available / (cpu + memory + io)))
        return [cpu, memory, io].map(n => Math.floor(scale * n))
    }
    readonly property int cpuWidth: metricWidths[0]
    readonly property int memoryWidth: metricWidths[1]
    readonly property int ioWidth: metricWidths[2]
    readonly property int nameWidth: Math.max(0, width - userWidth - pidWidth - cpuWidth - memoryWidth - ioWidth - gap)

    function focusSearch() {
        firstRequest = null
        inspector.cancel()
        filter.forceActiveFocus()
        filter.selectAll()
    }

    function requestFirst(origin, advance = true) {
        // Down may repeat while the filter or heading still owns focus.
        // Count steps, never keys or identities from the previous results.
        const again = advance && firstRequest?.origin === origin && firstRequest.revision === session.revision
        firstRequest = {origin, revision:session.revision, index:again ? firstRequest.index + 1 : 0}
        session.flushQuery()
        pickFirst()
    }

    function pickFirst() {
        if (!resultsReady) return
        const wanted = firstRequest
        firstRequest = null
        if (!wanted?.origin?.activeFocus || wanted.revision !== session.revision) return
        if (sources) return sourceView.item?.focusFirst(wanted.index)
        if (!count) return
        const index = Math.min(count - 1, wanted.index)
        const pageStart = Math.floor(index / query.limit) * query.limit
        if (pageStart !== offset) requestPage(pageStart, index - pageStart, false)
        else pick(index - pageStart, false)
    }

    function focusRows() {
        if (sources) sourceView.item?.focusRows()
        else table.forceActiveFocus()
    }
    function detachSelection() {
        session.followSelection = false
        pageMove = null
    }
    function showProcess(key, sourceKey = "") {
        if (!resultsReady || inspector.confirming || session.pausePending
                || !/^[1-9]\d{0,9}:\d{1,20}$/.test(key)) return
        if (sourceKey) serviceOrigin = {search:query.search, key:sourceKey}
        session.followSelection = true
        refine({mode:"processes", search:"", selected:key})
        table.forceActiveFocus()
    }
    function changeMode(mode, returning = false) {
        if (mode === query.mode) return
        if ((startup || mode === "startup") && (session.paused || session.pausePending))
            return session.announce("work.resumeTabs")
        const changes = {mode}
        const origin = mode === "services" ? serviceOrigin : null
        serviceOrigin = null
        if (sources || mode === "services" || mode === "startup") changes.search = origin?.search || ""
        if (mode === "startup") { changes.scope = ""; changes.scopeName = "" }
        if (mode === "apps" && ["pid", "user"].includes(query.sort)) { changes.sort = "cpu"; changes.asc = false }
        // Loading a different list can otherwise take focus from the tabs.
        const keepFocus = tabs.activeFocus && !returning
        refine(changes)
        if (origin) sourceView.item?.restore(origin.key, !keepFocus)
        if (keepFocus) tabs.forceActiveFocus()
    }

    function back() {
        if (dismissInput()) return true
        if (!backToService) return false
        changeMode("services", true)
        return true
    }

    function dismissInput() {
        if (inspector.confirming) {
            inspector.cancel()
        } else if (filter.text.length || query.search) {
            clearSearch()
        } else {
            return false
        }
        return true
    }

    function clearSearch() {
        refine({ search: "" })
        focusRows()
    }

    function refine(changes) {
        firstRequest = null
        pageMove = null
        inspector.cancel()
        session.change(Object.assign({ offset: 0, selected: "", expanded: "" }, changes))
        topRevision = session.revision
    }

    function page(direction, selectEdge = false) {
        if (!canNavigate && !turningPage) return
        const from = requestedOffset
        const next = Math.max(0, from + direction * query.limit)
        if (next >= count || next === from) return
        requestPage(next, selectEdge ? 0 : null, selectEdge && direction < 0)
    }

    function requestPage(next, index, fromEnd, lastPage = false) {
        inspector.cancel()
        // Repeated clicks build on the requested offset. A click alone
        // leaves the new page unselected unless a navigation key follows.
        if (index !== null) inspector.reserveSpace()
        session.change({ offset: next, selected: "", lastPage })
        pageMove = {revision:session.revision, offset:next, index, fromEnd, lastPage}
        if (!fromEnd) topRevision = session.revision
        table.forceActiveFocus()
    }

    function pickPageRow(revision) {
        const move = pageMove
        if (!move || revision !== move.revision) return
        pageMove = null
        if (move.index === null || !table.activeFocus || !resultsReady || revision !== displayedRevision
            || !rows.length || query.selected) return
        if (move.lastPage) {
            // A refresh can change which page is last. Carry Up across a
            // new short final page, relative to the actual end of the list.
            if (move.fromEnd && move.index >= rows.length && offset > 0)
                return requestPage(offset - query.limit, move.index - rows.length, true)
        } else if (offset !== move.offset) return
        pick(pageIndex(move, rows.length - 1), false)
    }

    function goToEdge(end) {
        if ((!canNavigate && !turningPage) || !count) return
        const next = end ? Math.floor((count - 1) / query.limit) * query.limit : 0
        if (next === requestedOffset) highlight(end ? lastRow : 0, end)
        else requestPage(next, 0, end, end)
    }

    function returnToGroup() {
        if (!canNavigate || !query.expanded) return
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
        if (!row || !canNavigate) return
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

    function followTask() {
        // Resume following this identity without clearing a sort or filter.
        if (!canFollow || !resultsReady || inspector.confirming || session.pausePending) return
        if (table.flicking) table.cancelFlick()
        session.followSelection = true
        table.forceActiveFocus()
        Qt.callLater(revealSelection)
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

    function pageIndex(move, last) {
        // End and subsequent Up keys stay relative to the actual end,
        // even if a refresh changes the length of the requested page.
        return move.fromEnd ? Math.max(0, last - move.index) : Math.min(last, move.index)
    }

    function highlight(index, fromEnd = false) {
        // Accumulate navigation while the requested page is loading. Resolve
        // the row's identity only after that exact page has been published.
        if (!turningPage) return pick(index, false)
        pageMove.fromEnd = fromEnd
        pageMove.index = fromEnd ? lastRow - index : index
    }

    function move(step, byScreen = false) {
        if ((!canNavigate && !turningPage) || lastRow < 0 || !table.height) return
        // Start at the visible edge after a manual scroll. A live sort can
        // also move a followed task out of view before its queued reveal.
        // Keep navigating from its new index, or wait for its new page.
        if (selection < 0 && session.followSelection && query.selected
                && (result.selectedOffset !== undefined || result.selectedParent)) return
        if (turningPage ? pageMove.index === null
                        : selection < 0 || (!table.selectionVisible && !session.followSelection)) {
            const fromEnd = byScreen ? step > 0 : step < 0 && !session.followSelection
            // A page requested by mouse will open at the top.
            const first = turningPage ? 0 : table.firstFull
            const last = turningPage ? Math.floor(table.height / rowHeight) - 1 : table.lastFull
            return highlight(Math.max(0, Math.min(lastRow, fromEnd ? last : first)))
        }
        // Page keys move through the visible list even when there are fewer
        // than 50 matches. Cross the data page only after reaching its edge.
        const from = turningPage ? pageIndex(pageMove, lastRow) : selection
        if (from + step < 0 || from + step > lastRow) return page(step, true)
        const stride = byScreen ? Math.max(1, Math.floor(table.height / rowHeight) - 1) : 1
        highlight(Math.max(0, Math.min(lastRow, from + step * stride)), turningPage && pageMove.fromEnd)
    }

    Keys.onPressed: function(event) {
        if (event.matches(StandardKey.Find) || (!filter.activeFocus && event.text === "/")) {
            focusSearch()
            event.accepted = true
        } else if (event.key === Qt.Key_L && event.modifiers === Qt.ControlModifier && canFollow) {
            followTask()
            event.accepted = true
        }
    }

    GridLayout {
        id: tools
        anchors { top: parent.top; left: parent.left; right: parent.right }
        readonly property bool stacked: width < tabs.implicitWidth + Style.space(346)
        // In short tiles give the selected row, warning and buttons room
        // together. Ctrl+F cancels the prompt before focusing the filter.
        visible: !inspector.confirming || root.height >= scopeBar.height + root.rowHeight * (stacked ? 11 : 8)
        columns: stacked ? 2 : 3
        columnSpacing: root.gap
        rowSpacing: root.gap

        Ui.ButtonGroup {
            id: tabs
            objectName: "task-modes"
            Layout.columnSpan: tools.stacked ? 2 : 1
            visible: implicitWidth <= tools.width
            fontFamily: Style.font.menuFamily
            fontSize: Math.min(figures.font.pixelSize, Math.max(Style.space(11), Math.floor(tools.width / 23)))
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
                font.pixelSize: figures.font.pixelSize
                verticalPadding: root.height < Style.space(300) ? Style.space(2) : Style.spacing.inputPaddingY
                anchors.fill: parent
                text: root.query.search
                maximumLength: 128
                foreground: root.ink
                accent: root.accent
                clip: true
                trailingPadding: clearFilter.visible ? clearFilter.width : 0
                readonly property string filterHint: root.strings.t(root.startup ? "sources.findStartup"
                    : root.sources ? "sources.findServices" : root.apps ? "work.findApp" : "work.search")
                TextMetrics { id: prompt; font: filter.font; text: filter.filterHint }
                placeholderText: width - leftPadding - rightPadding < prompt.advanceWidth + root.gap
                    ? root.strings.t("work.filter") : filterHint
                placeholderTextColor: Tone.secondary(root.ink, Qt.tint(Commons.Color.menu.background, background.color), .76)
                Accessible.name: filterHint
                onActiveFocusChanged: if (activeFocus) inspector.cancel()
                onTextEdited: root.refine({ search: text })
                onAccepted: root.requestFirst(filter, false)
                Keys.onDownPressed: root.requestFirst(filter)
                Keys.onEscapePressed: if (!root.dismissInput()) root.focusRows()
                background: Rectangle {
                    color: Tone.selection(root.ink, Commons.Color.menu.background, Util.alpha(root.ink, 0.04))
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
                onClicked: root.clearSearch()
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

    component Figure: Cell {
        // At extreme text scales shrink only values that would lose their
        // unit, PID digits or partial-total marker.
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: Math.min(Style.font.caption, Style.space(10))
    }

    component Heading: TaskHeading {
        id: heading
        Keys.onDownPressed: root.requestFirst(heading)
        strings: root.strings
        current: root.query.sort === field
        ascending: root.query.asc
        surface: Qt.tint(Commons.Color.menu.background, header.color)
        height: root.rowHeight
        leftInset: field === "name" ? root.nameInset : root.gap
        rightInset: root.margin
        label: {
            if (root.apps && field === "cpu" && !root.compact) return root.strings.t("work.processor")
            if (field === "memory") return root.strings.t(width < Style.font.bodySmall * 5 ? "work.memory" : "memory")
            if (root.apps && field === "io") return root.strings.t(root.compact ? "work.disk" : "usage.io")
            return root.strings.t("work." + field)
        }
        onOrdered: asc => {
            // Keep the inspector's task, but stay at the top of the new order
            // when the rows refresh or focus returns to the list.
            root.detachSelection()
            if (table.flicking) table.cancelFlick()
            root.refine({ sort: field, selected: root.query.selected, expanded: root.query.expanded, asc })
        }
    }

    RowLayout {
        id: scopeBar
        anchors {
            top: tools.visible ? tools.bottom : parent.top
            topMargin: tools.visible ? root.gap * 2 : 0
            left: parent.left
            right: parent.right
        }
        visible: !!root.query.scope
        height: visible ? implicitHeight : 0
        Ink {
            id: scopeLabel
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.minimumWidth: 0
            readonly property string full: root.strings.t("scope").arg(root.query.scopeName || "")
            TextMetrics { id: scopeWidth; font: scopeLabel.font; text: scopeLabel.full }
            text: width >= Math.ceil(scopeWidth.advanceWidth) ? full : root.query.scopeName || ""
            Accessible.name: full
            Accessible.description: root.query.scope || ""
            elide: Text.ElideMiddle
        }
        Press {
            text: root.strings.t("clearScope")
            Accessible.description: scopeLabel.full
            onClicked: root.refine({scope:"", scopeName:"", mine:false})
        }
    }

    Rectangle {
        id: header
        visible: !root.sources
        anchors { top: scopeBar.bottom; topMargin: scopeBar.visible ? root.gap : 0; left: parent.left; right: parent.right }
        height: root.rowHeight
        color: Tone.selection(root.ink, Commons.Color.menu.background, Util.alpha(root.ink, .055))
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
            rateHint: root.rateHint
            resultsReady: root.resultsReady
            onFirstRowRequested: (origin, advance) => root.requestFirst(origin, advance)
            onJump: (key, sourceKey) => root.showProcess(key, sourceKey)
        }
    }
    TaskListView {
        id: table
        visible: !root.sources
        anchors { top: header.bottom; left: parent.left; right: parent.right }
        // Give the last visible row a complete hit target above the inspector.
        height: Math.max(0, Math.floor((inspector.y - y) / root.rowHeight) * root.rowHeight)
        snapMode: ListView.SnapToItem
        focus: !root.sources
        rowCount: root.rows.length
        pastEnd: size => !root.session.followSelection && size <= table.firstFull
        onManualScroll: root.detachSelection()
        readonly property int firstFull: Math.ceil((contentY - originY) / root.rowHeight)
        readonly property int lastFull: Math.floor((contentY - originY + height) / root.rowHeight) - 1
        readonly property bool selectionVisible: root.selection >= 0
            && root.selection >= firstFull && root.selection <= lastFull
        onActiveFocusChanged: {
            if (!activeFocus) root.pageMove = null
            else if (root.session.followSelection && root.query.selected) Qt.callLater(root.revealSelection)
        }
        onHeightChanged: if (visible && root.session.followSelection && root.query.selected)
            Qt.callLater(root.revealSelection)
        // Recycle cells on jumps and limit how many offscreen readings
        // are formatted on every live reorder.
        reuseItems: true
        cacheBuffer: 2 * root.rowHeight
        Accessible.name: root.strings.t(root.apps ? "work.apps" : "work.processes")

        Keys.onPressed: function(event) {
            const key = Util.readingKey(event)
            const row = table.selectionVisible ? root.selected : null
            // Esc hands focus back before the unfiltered rows arrive.
            if (key === Qt.Key_Down && !root.turningPage && !root.query.selected
                    && (root.firstRequest?.origin === table || root.topRevision === root.session.revision))
                root.requestFirst(table)
            else if (key === Qt.Key_Down || key === Qt.Key_Up) root.move(key === Qt.Key_Down ? 1 : -1)
            else if ((key === Qt.Key_Home || key === Qt.Key_End)
                    && (event.modifiers & ~Qt.KeypadModifier) === Qt.ControlModifier)
                root.goToEdge(key === Qt.Key_End)
            else if (key === Qt.Key_Home) root.highlight(0)
            else if (key === Qt.Key_End) root.highlight(root.lastRow, true)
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
                    root.session.visit(row.windowPid, row.windowId)
                else if (row.group) root.pick(root.selection, true)
            } else if (key === Qt.Key_Delete && !event.isAutoRepeat) {
                if (row) inspector.ask(false)
            } else return
            event.accepted = true
        }

        delegate: Rectangle {
            id: lineItem
            required property int index
            readonly property var itemRow: root.rows[index] || ({})
            // Keep unchanged values, including null, from reformatting
            // the cells and their screen reader description.
            readonly property var cpu: itemRow.cpu
            readonly property var memory: itemRow.memory
            readonly property var io: itemRow.io
            readonly property bool cpuPartial: !!itemRow.cpuPartial
            readonly property bool memoryPartial: !!itemRow.memoryPartial
            readonly property bool ioPartial: !!itemRow.ioPartial
            readonly property int cpuMeasured: itemRow.cpuMeasured || 0
            readonly property int memoryMeasured: itemRow.memoryMeasured || 0
            readonly property int ioMeasured: itemRow.ioMeasured || 0
            readonly property string cpuText: Units.pretty(cpu, "%", root.compact && cpu >= 100 ? 0 : 1)
            readonly property string memoryText: Units.memory(memory)
            readonly property string ioText: Units.friendly(io, "B/s")
            readonly property int pid: itemRow.pid || 0
            readonly property string user: itemRow.user || ""
            readonly property bool grouped: !!itemRow.group
            readonly property int members: itemRow.members || 0
            readonly property string label: inspector.displayName(itemRow)
            readonly property bool chosen: itemRow.key === root.query.selected
            width: table.width
            height: root.rowHeight
            radius: Style.cornerRadius
            color: chosen ? root.selectedFill : hover.containsMouse
                ? Tone.selection(root.ink, Commons.Color.menu.background, Util.alpha(root.ink, .04)) : "transparent"
            Accessible.role: Accessible.ListItem
            Accessible.name: label
            Accessible.selected: chosen
            Accessible.selectable: true
            Accessible.expandable: grouped
            Accessible.expanded: grouped && root.query.expanded === itemRow.key
            Accessible.description: [
                grouped ? inspector.processCount(members) : pid ? root.pidLabel + " " + pid : "",
                !grouped && user ? root.strings.t("work.user") + " " + user : "",
                root.cpuLabel + " " + Units.total(cpuText, cpuPartial, root.strings, cpuMeasured, members),
                root.memoryLabel + " " + Units.total(memoryText, memoryPartial, root.strings, memoryMeasured, members),
                root.ioLabel + " " + Units.total(ioText, ioPartial, root.strings, ioMeasured, members),
                root.rateHint,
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
                    fontSizeMode: lineItem.grouped ? Text.HorizontalFit : Text.FixedSize
                    minimumPixelSize: Math.round(figures.font.pixelSize * .76)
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
                    text: lineItem.user
                }
                Figure {
                    visible: width > 0
                    width: root.pidWidth
                    text: visible && lineItem.pid ? Commons.I18n.formatNumber(lineItem.pid) : "–"
                }
                Figure {
                    width: root.cpuWidth
                    text: Units.total(lineItem.cpuText, lineItem.cpuPartial)
                }
                Figure {
                    width: root.memoryWidth
                    text: Units.total(lineItem.memoryText, lineItem.memoryPartial)
                }
                Figure {
                    width: root.ioWidth
                    text: Units.total(lineItem.ioText, lineItem.ioPartial)
                }
            }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Util.alpha(root.ink, 0.07) }
            Loader {
                anchors.fill: parent
                active: hover.containsMouse && !hover.pressed && root.resultsReady
                    && (!!root.rateHint || lineItem.cpuPartial || lineItem.memoryPartial || lineItem.ioPartial)
                sourceComponent: Ui.PanelToolTip {
                    visible: true
                    width: Math.min(implicitWidth, table.width)
                    text: {
                        if (!lineItem.cpuPartial && !lineItem.memoryPartial && !lineItem.ioPartial)
                            return root.rateHint
                        const note = Units.coverageNote(lineItem, root.strings)
                        return root.rateHint ? root.rateHint + "\n" + note : note
                    }
                }
            }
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
                property var pressedOwner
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
                    pressedOwner = lineItem.itemRow.windowPid
                    pressedWindow = lineItem.itemRow.windowId
                    pressedArrow = overArrow(mouse.x)
                }
                onClicked: mouse => {
                    if (pressedKey === lineItem.itemRow.key && pressedArrow === overArrow(mouse.x))
                        root.pick(lineItem.index, pressedArrow)
                }
                onDoubleClicked: mouse => {
                    const r = lineItem.itemRow
                    if (pressedArrow || overArrow(mouse.x) || !root.resultsReady
                            || pressedKey !== r.key || r.key !== root.query.selected
                            || pressedOwner !== r.windowPid || pressedWindow !== r.windowId) return
                    if (r.windowPid && !r.background && !root.session.paused) root.session.visit(r.windowPid, r.windowId)
                    else if (r.group) root.pick(lineItem.index, true)
                }
            }
        }

        Ink {
            anchors.centerIn: parent
            visible: !root.rows.length
            width: Math.max(0, parent.width - 2 * root.margin)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            text: root.strings.t(!root.resultsReady ? "work.loading" : root.coverageNote
                || (root.query.scope && !root.query.search ? "work.emptyScope" : "work.empty"))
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
        rateHint: root.rateHint
        resultsReady: root.resultsReady
        choosingRow: root.choosingRow
        offerFollow: root.canFollow && !root.session.followSelection
        onFollow: root.followTask()
        onReturnToList: if (!filter.activeFocus) table.forceActiveFocus()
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
        // Avoid resizing a live list just for the first interval. A frozen
        // snapshot can stay on that first sample indefinitely.
        visible: !root.sources && (paging || continued || incomplete || (explainingRates && root.session.paused))
        height: visible ? Math.max(Style.space(28), implicitHeight) : 0
        readonly property bool continued: !!root.result.parent && (!root.selected || !!root.selected.child)
        readonly property bool paging: root.offset > 0 || root.rows.length < root.count
        readonly property bool incomplete: !!root.coverageNote && root.rows.length > 0
        readonly property bool explainingRates: !incomplete && !continued && root.rows.length > 0
            && !root.query.selected && !!root.rateHint
        readonly property bool ready: root.canNavigate || root.turningPage
        Ink {
            objectName: "task-page-note"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            maximumLineCount: pager.incomplete ? 2 : 1
            wrapMode: pager.incomplete ? Text.WordWrap : Text.NoWrap
            text: pager.incomplete ? root.strings.t(root.coverageNote)
                : pager.continued ? root.strings.t("work.continued").arg(inspector.displayName(root.result.parent))
                : pager.explainingRates ? (pager.paging && root.width < Style.font.bodySmall * 31
                    ? root.strings.t(root.session.paused ? "work.resumeShort" : "work.waitShort") : root.rateHint)
                : !root.query.selected && !inspector.confirming ? root.strings.t(root.apps ? "work.appHint" : "work.hint") : ""
            Accessible.name: pager.explainingRates ? root.rateHint : text
            fontSizeMode: pager.explainingRates ? Text.HorizontalFit : Text.FixedSize
            minimumPixelSize: Math.min(Style.font.caption, Style.space(10))
            font.pixelSize: Style.font.bodySmall
        }
        Ink {
            visible: pager.paging || pager.continued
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
            enabled: pager.ready && root.requestedOffset > 0
            Accessible.name: root.strings.t("work.previous")
            onClicked: root.page(-1)
        }
        Press {
            visible: pager.paging
            text: Commons.I18n.rightToLeft ? "←" : "→"
            opacity: enabled ? 1 : 0.48
            enabled: pager.ready && root.requestedOffset + root.query.limit < root.count
            Accessible.name: root.strings.t("work.next")
            onClicked: root.page(1)
        }
    }
}
