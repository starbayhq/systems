pragma ComponentBehavior: Bound
import QtQuick
import QtTest as Testing
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local

// Run only in benchmark_listing's private shell, on synthetic tasks.
ShellRoot {
    id: test
    C.Translations { id: words; directory: Qt.resolvedUrl("plugin/i18n") }
    Testing.TestEvent { id: events }
    FloatingWindow {
        visible: true
        implicitWidth: 920
        implicitHeight: 560
        Local.Desk {
            id: desk
            anchors.fill: parent
            strings: words
            firstPage: "tasks"
            standalone: true
        }
    }

    readonly property int count: Number(Quickshell.env("SYSTEMS_BENCH_TASKS"))
    readonly property bool stress: Quickshell.env("SYSTEMS_BENCH_STRESS") === "1"
    readonly property string search: "worker-93"
    readonly property string groupKey: "app:1000:tool0"
    property int rounds: Number(Quickshell.env("SYSTEMS_BENCH_ROUNDS"))
    property var work
    property var table
    property var steps: []
    property var action
    property string pending: ""
    property double sent
    property int serial
    property int previousSamples: 0
    property int groups
    property int previousScan
    property double scanStarted

    function find(item, match) {
        if (!item.visible) return null
        if (match(item)) return item
        for (const child of item.children) {
            const found = find(child, match)
            if (found) return found
        }
        return null
    }
    function fail() {
        console.log("TASK_FRAME_FAIL")
        Qt.quit()
    }
    function click(item, x) {
        if (!item?.enabled) return fail()
        sent = Date.now()
        events.mouseClick(item, x ?? item.width / 2, item.height / 2, Qt.LeftButton, 0, 0)
    }
    Timer {
        id: letters
        repeat: true
        onTriggered: {
            const key = test.pending[0].toUpperCase().charCodeAt(0)
            test.pending = test.pending.slice(1)
            test.sent = Date.now()
            events.keyClick(key, Qt.NoModifier, 0)
            if (test.pending) return
            stop()
            // Schedule relative to the actual last key, even on a slow display.
            if (test.stress && test.action.pace_ms === 90) desk.session.intervalMs = 60
        }
    }
    Connections {
        target: desk.session
        function onTasksChanged() {
            const s = desk.session
            if (s.tasks && s.sentRevision !== s.revision) test.fail()
        }
        function onWaitingChanged() {
            const op = test.action, s = desk.session
            if (!test.stress || !s.waiting) return
            const now = Date.now()
            if (s.sentOp === "tick") {
                if (op?.in_flight) {
                    op.interval_ms = now - test.scanStarted
                    duringScan.start()
                } else if (op?.pace_ms === 90 && !test.pending) op.scan_ms = now - test.sent
                test.scanStarted = now
            } else if (s.sentOp === "view" && (op?.in_flight || (op?.pace_ms === 90 && !test.pending)))
                op.view_ms = now - test.sent
        }
    }
    // Let the request reach the helper before sending input. The normal
    // one-second stress timer must start each scan without assistance.
    Timer {
        id: duringScan
        interval: 20
        onTriggered: {
            const s = desk.session, op = test.action
            if (!s.waiting || s.sentOp !== "tick" || !test.work.resultsReady) return test.fail()
            if (op.action === "search") {
                test.sent = Date.now()
                events.keyClick(Qt.Key_3, Qt.NoModifier, 0)
            } else if (op.field) {
                // Sorting puts 102:3 off page. The old action must retire
                // immediately and Down must not select from the old order.
                const end = test.find(test.work, item => item instanceof Local.Press && item.text === words.t("work.end"))
                if (!end?.enabled || s.tasks.detail?.key !== "102:3") return test.fail()
                test.click(test.find(test.work, item => item.field === op.field && item.sortable))
                events.keyClick(Qt.Key_Down, Qt.NoModifier, 0)
                if (end.enabled || s.query.selected !== "102:3") return test.fail()
            } else if (op.action === "expand") {
                test.groups = s.tasks.count
                test.click(test.table.itemAtIndex(0), test.work.margin + test.work.gutter / 2)
            } else {
                test.sent = Date.now()
                events.keyClick(Qt.Key_Left, Qt.NoModifier, 0)
            }
            op.scan_ms = test.scanStarted - test.sent
            if (s.revision === s.sentRevision || test.work.canNavigate) return test.fail()
        }
    }
    Timer {
        id: next
        running: true
        interval: 100
        onTriggered: test.advance()
    }
    function advance() {
        const s = desk.session
        if (s.failed) return fail()
        if (!work) work = find(desk, item => item instanceof Local.Worklist)
        if (!work?.resultsReady || s.waiting || !s.ready) return next.restart()
        const op = steps[0]
        const apps = op?.action === "expand" || op?.action === "collapse"
        if (apps !== work.apps) {
            if (apps) work.changeMode("apps")
            else work.refine({mode:"processes", sort:"pid", asc:true, limit:50})
            return next.restart()
        }
        if (!table) {
            table = find(work, item => item instanceof ListView)
            if (!table || s.tasks.count !== count) return fail()
            if (!stress) s.togglePause()
            return next.restart()
        }
        if (!steps.length) {
            // A faster query must not come from starving the sampler.
            if (stress && s.points.length <= previousSamples) return fail()
            previousSamples = s.points.length
            if (!rounds) {
                console.log("TASK_FRAMES_DONE")
                return Qt.quit()
            }
            --rounds
            for (const field of ["memory", "cpu", "name", "pid"]) steps.push({action:"sort", field})
            for (const offset of [50, 100, 150, 100, 50, 0]) steps.push({action:"page", offset})
            for (const pace_ms of [25, 60, 90, 125]) {
                steps.push({action:"search", pace_ms})
                steps.push({action:"clear"})
            }
            if (stress) steps.push({action:"search", in_flight:true}, {action:"clear"},
                                   {action:"sort", field:"memory", in_flight:true},
                                   {action:"expand", in_flight:true}, {action:"collapse", in_flight:true})
        }
        // Publish the prefix or the old selection before arming the probe.
        if (op?.in_flight && op.action === "search" && !s.query.search) {
            work.refine({search:search.slice(0, -1)})
            work.focusSearch()
            events.keyClick(Qt.Key_End, Qt.NoModifier, 0)
            return next.restart()
        }
        if (op?.in_flight && op.field && !s.query.selected) {
            work.pick(2, false)
            return next.restart()
        }
        serial = s.serial
        action = steps.shift()
        if (action.in_flight) {
            previousScan = s.tasks.sample
            return
        }
        if (stress) s.intervalMs = action.pace_ms === 90 ? 2000 : 1000
        if (action.field) {
            click(find(work, item => item.field === action.field && item.sortable))
        } else if (action.action === "page") {
            const name = words.t(action.offset > s.tasks.offset ? "work.next" : "work.previous")
            click(find(work, item => item instanceof Local.Press && item.Accessible.name === name))
        } else if (action.action === "search") {
            events.keyClick(Qt.Key_F, Qt.ControlModifier, 0)
            pending = search
            letters.interval = action.pace_ms
            letters.start()
        } else {
            sent = Date.now()
            events.keyClick(Qt.Key_Escape, Qt.NoModifier, 0)
        }
    }

    function inView(index) {
        const cell = table.itemAtIndex(index), row = desk.session.tasks.rows[index]
        return row && cell?.visible && cell.itemRow.key === row.key && cell.pid === (row.pid || 0)
            && cell.y >= table.contentY && cell.y + cell.height <= table.contentY + table.height
    }

    function checkGroup(expanded, leader) {
        const s = desk.session, [row, second] = s.tasks.rows
        return row.key === groupKey && s.query.expanded === (expanded ? row.key : "")
            && row.threads === 3 * row.members + s.tasks.sample
            && s.tasks.count === groups + (expanded ? row.members : 0)
            && table.activeFocus && table.itemAtIndex(0).chosen && !table.itemAtIndex(1).chosen
            && s.tasks.detail?.key === row.key && s.tasks.detail.visible && !s.tasks.detail.canEnd
            && second.child === expanded && (expanded ? second.key === leader && checkSort("memory", 1) : second.group)
    }

    function checkSort(field, first = 0) {
        const s = desk.session, rows = s.tasks.rows, asc = field === "name" || field === "pid"
        if (s.query.sort !== field || s.query.asc !== asc) return false
        // CPU and memory share a leader. Check the page behind it too,
        // including ascending name and full process key for equal readings.
        for (let i = first + 1; i < rows.length; ++i) {
            const a = rows[i - 1], b = rows[i]
            if (a[field] === b[field]) {
                if (a.name === b.name ? a.key >= b.key : a.name > b.name) return false
            } else if ((a[field] < b[field]) !== asc) return false
        }
        return true
    }

    // With Qt's basic render loop this runs on the UI thread. Wait for the
    // new query and its first visible delegate. Another scan can already
    // be in flight while those rows are on screen.
    Connections {
        target: desk.Window.window
        function onFrameSwapped() {
            const op = test.action, s = desk.session
            if (!op || test.pending || s.serial === test.serial || (op.in_flight && op.view_ms === undefined)
                    || s.sentRevision !== s.revision || !test.work.resultsReady) return
            const row = s.tasks.rows[0], leader = s.tasks.sample % 2 ? "101:2" : "100:1"
            if (!test.inView(0)) return
            const ms = Date.now() - test.sent
            if (op.in_flight && (op.scan_ms >= 0 || s.tasks.sample !== test.previousScan + 1)) return test.fail()
            if (op.action === "search") {
                const field = test.find(test.work, item => item.filterHint)
                if (!field?.activeFocus || field.text !== test.search || s.query.search !== test.search
                    || row.name !== test.search || row.key !== "193:94" || s.query.selected
                    || row.threads !== 3 + s.tasks.sample
                    || s.tasks.count !== Math.ceil((test.count - 93) / 97)
                    || s.tasks.detail) return test.fail()
            } else if (op.action === "expand" || op.action === "collapse") {
                if (!test.inView(1)) return
                if (!test.checkGroup(op.action === "expand", leader)) return test.fail()
            } else if (s.query.search || s.tasks.count !== test.count) return test.fail()
            if (op.field && !test.checkSort(op.field)) return test.fail()
            if (test.stress && ["memory", "cpu"].includes(op.field) && row.key !== leader) return test.fail()
            if (op.in_flight && op.field && (!test.table.activeFocus || s.tasks.detail?.key !== "102:3"
                    || s.tasks.detail.visible || s.tasks.detail.canEnd || test.work.selection !== -1))
                return test.fail()
            if (op.action === "page" && (s.tasks.offset !== op.offset || row.pid !== op.offset + 100))
                return test.fail()
            if (test.stress) op.samples = s.points.length
            if (test.stress && op.pace_ms === 90) desk.session.intervalMs = 1000
            console.log("TASK_FRAME", JSON.stringify(Object.assign({ms, requests:s.serial - test.serial}, op)))
            test.action = null
            next.restart()
        }
    }
}
