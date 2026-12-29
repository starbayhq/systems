pragma ComponentBehavior: Bound
import QtQuick
import QtTest as Testing
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local

// Run only through benchmark_listing.py, with ten synthetic tasks per unit.
GuiTest {
    id: test
    C.Translations { id: words; directory: Qt.resolvedUrl("plugin/i18n") }
    Testing.TestEvent { id: events }
    FloatingWindow {
        visible: true
        implicitWidth: test.rounds % 2 ? 462 : 920
        implicitHeight: test.rounds % 2 ? 424 : 570
        Local.Desk {
            id: desk
            anchors.fill: parent
            strings: words
            firstPage: "tasks"
            standalone: true
        }
    }

    readonly property int groups: Math.floor(Number(Quickshell.env("SYSTEMS_BENCH_TASKS")) / 10)
    property int rounds: Number(Quickshell.env("SYSTEMS_BENCH_ROUNDS"))
    readonly property var s: desk.session
    property var work
    property string action: ""
    property var steps: []
    property int serial: 0
    property int before: 0
    property double sent: 0
    property string target: ""
    function fail(reason) {
        console.log("SERVICE_FRAME_FAIL", action, reason)
        Qt.quit()
    }
    function press(key) { events.keyClick(key, Qt.NoModifier, 0) }
    function sort(field) {
        const heading = find(work, item => item instanceof Local.TaskHeading && item.field === field)
        if (!heading) return fail("heading")
        heading.forceActiveFocus()
        sent = Date.now()
        press(Qt.Key_Return)
        press(Qt.Key_Down)
    }
    // Press Enter and Down during an 80 ms scan. No old service should
    // remain actionable while the new order is pending.
    Timer {
        id: delay
        interval: 20
        onTriggered: {
            const s = test.s, sources = test.find(test.work, item => item instanceof Local.TaskSources)
            if (!s.waiting || s.sentOp !== "tick" || !sources?.rows.length) return test.fail("tick")
            test.sort(test.action)
            if (sources.rows.length || sources.currentKey || s.query.selected) return test.fail("stale order")
        }
    }
    Timer { id: next; running: true; interval: 50; onTriggered: test.advance() }
    function advance() {
        if (s.failed) return fail("helper")
        if (!work) work = find(desk, item => item instanceof Local.Worklist)
        if (!work?.resultsReady || s.waiting || !s.ready || s.pausePending) return next.restart()
        if (!steps.length) {
            if (rounds === 0) {
                console.log("SERVICE_FRAMES_DONE")
                return Qt.quit()
            }
            --rounds
            steps = ["memory", "inspect", "return", "reopen", "refresh", "changed",
                     "io", "reverse", "search", "paused-open", "paused-back", "clear", "name", "resume", "cpu"]
            s.intervalMs = 5000
            work.refine({mode:"services",sort:"pid",asc:true,serviceSort:"cpu",serviceAsc:false,search:""})
            return next.restart()
        }
        action = steps.shift()
        serial = s.serial
        before = s.tasks.sample
        sent = Date.now()
        if (action === "io") {
            // Just returned after a change of leader. Inject the next key
            // here, outside the frame callback that checked the selection.
            press(Qt.Key_Return)
            if (s.query.mode !== "services" || s.serial !== serial) return fail("followed replacement")
        }
        if (["memory", "io", "cpu"].includes(action)) {
            s.dispatch("tick")
            delay.start()
        } else if (["inspect", "reopen", "paused-open"].includes(action)) {
            target = s.tasks.services.rows[0].key
            press(Qt.Key_Return)
        } else if (action === "refresh") s.dispatch("tick")
        else if (["return", "changed", "paused-back"].includes(action)) press(Qt.Key_Escape)
        else if (action === "reverse") {
            s.togglePause()
            sort("io")
        } else if (action === "search") {
            work.focusSearch()
            work.refine({search:"queue-0001.service"})
            press(Qt.Key_Return)
        } else if (action === "clear") press(Qt.Key_Escape)
        else if (action === "name") sort("name")
        else if (action === "resume") s.togglePause()
    }
    function check() {
        if (!action || s.waiting || s.failed || s.serial === serial || !work.resultsReady || work.firstRequest
                || s.sentRevision !== s.revision || s.pausePending || delay.running) return
        const live = ["memory", "io", "cpu"].includes(action)
        const scan = live || action === "resume" || action === "refresh"
        if (s.tasks.sample !== before + (scan ? 1 : 0)) return fail("wrong sample")
        // Live sorts follow a scan. Pausing writes a checkpoint before the reverse sort.
        if (s.serial !== serial + (live || action === "reverse" ? 2 : 1)) return fail("request count")
        if (s.paused !== ["reverse", "search", "paused-open", "paused-back", "clear", "name"].includes(action))
            return fail("pause")
        if (["inspect", "reopen", "refresh", "paused-open"].includes(action)) {
            const list = find(work, item => item instanceof ListView)
            if (s.query.selected !== target || s.tasks.detail?.key !== target) return fail("wrong process")
            if (work.selection < 0 || !list.selectionVisible) return
            if (!s.tasks.detail.visible || !list.activeFocus || s.tasks.rows[work.selection].key !== target)
                return fail("not visible")
            if (s.paused && (s.sentOp !== "view" || s.tasks.detail.canEnd || s.tasks.rows.some(r => r.canEnd)))
                return fail("live action on frozen rows")
        } else {
            const sources = find(work, item => item instanceof Local.TaskSources)
            const row = sources?.rows[0]
            if (!row) return fail("missing service")
            const list = find(sources, item => item instanceof ListView)
            const cell = list.itemAtIndex(0)
            if (!cell?.visible || cell.record.key !== row.key || cell.y < list.contentY
                || cell.y + cell.height > list.contentY + list.height) return
            if (action === "changed") {
                // The previous leader is alive but no longer represents this unit.
                if (row.key === target || !list.activeFocus || sources.selection) return fail("replaced target")
            } else if (action !== "resume" && (!list.activeFocus || sources.currentKey !== row.key))
                return fail("selection")
            if (["return", "paused-back"].includes(action) && row.key !== target) return fail("lost target")
            if (!cell.actionable) return fail("missing link")
            const search = action === "search" || action === "paused-back"
            if (sources.report.total !== (search ? 1 : groups) || sources.rows.length !== (search ? 1 : 32))
                return fail("limit")
            if (search && (row.io != null || row.unit !== "queue-0001.service")) return fail("missing counter")
            if (["clear", "reverse"].includes(action) && (s.query.search || row.io !== 0 || !s.query.serviceAsc))
                return fail("zero counter")
            if (action === "name" && (row.unit !== "queue-0000.service" || s.query.serviceSort !== "name"
                    || !s.query.serviceAsc)) return fail("name")
            if (live) {
                const offset = action === "cpu" ? 0 : (groups - 1) * 10 + (action === "io" ? 2 : 0)
                const i = offset + s.tasks.sample % 2
                if (row.key !== (i + 100) + ":" + (i + 1) || s.query.serviceSort !== action || s.query.serviceAsc)
                    return fail("new leader")
            }
        }
        console.log("SERVICE_FRAME", JSON.stringify({action, ms:Date.now() - sent, requests:s.serial - serial}))
        action = ""
        next.restart()
    }
    Connections { target: desk.Window.window; function onFrameSwapped() { test.check() } }
}
