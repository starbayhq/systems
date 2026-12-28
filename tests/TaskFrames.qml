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
    property int rounds: Number(Quickshell.env("SYSTEMS_BENCH_ROUNDS"))
    property var work
    property var table
    property var steps: []
    property var action
    property string pending: ""
    property double sent
    property int serial
    property int previousSamples: 0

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
    function click(item) {
        if (!item?.enabled) return fail()
        sent = Date.now()
        events.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, 0, 0)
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
        function onWaitingChanged() {
            const op = test.action, s = desk.session
            if (!test.stress || op?.pace_ms !== 90 || test.pending || !s.waiting) return
            if (s.sentOp === "tick") op.scan_ms = Date.now() - test.sent
            if (s.sentOp === "view") op.view_ms = Date.now() - test.sent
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
        if (s.query.mode !== "processes") {
            s.change({mode:"processes", sort:"pid", asc:true, limit:50})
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
        }
        serial = s.serial
        action = steps.shift()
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

    // With Qt's basic render loop this runs on the UI thread. Wait for the
    // new query and its first visible delegate. Another scan can already
    // be in flight while those rows are on screen.
    Connections {
        target: desk.Window.window
        function onFrameSwapped() {
            const op = test.action, s = desk.session
            if (!op || test.pending || s.serial === test.serial
                    || s.sentRevision !== s.revision || !test.work.resultsReady) return
            const row = s.tasks.rows[0], cell = test.table.itemAtIndex(0)
            if (!row || !cell || cell.itemRow?.key !== row.key || cell.y < test.table.contentY
                    || cell.y + cell.height > test.table.contentY + test.table.height) return
            const ms = Date.now() - test.sent
            if (op.action === "search") {
                if (s.query.search !== test.search || row.name !== test.search) return test.fail()
            } else if (s.query.search || s.tasks.count !== test.count) return test.fail()
            if (op.field && s.query.sort !== op.field) return test.fail()
            if (test.stress && ["memory", "cpu"].includes(op.field) && row.pid !== 100 + s.points.length % 2)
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
