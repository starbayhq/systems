pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

// Shared by the two disposable shells. Only fixed status markers leave QML.
Scope {
    id: cycle
    required property var view
    property var panel: null
    readonly property var session: view?.session ?? null
    readonly property int rounds: Number(Quickshell.env("SYSTEMS_CYCLES"))
    property int hold: Number(Quickshell.env("SYSTEMS_HOLD_STEPS") || "0")
    property bool holding: false
    // Pause can also yield the writer lock. Exercise close first.
    readonly property bool testPause: !panel || completed > 0
    property int completed: 0
    property int step: 0
    property real lastPoint: -1
    property bool resumed: false

    function fail(reason) {
        console.log("LIVE_FAIL", reason, step)
        Qt.quit()
    }

    Connections {
        target: cycle.session
        function onReplyProcessed() {
            const s = cycle.session
            if (s.failed) return cycle.fail("helper")
            // A query can repaint the list without advancing the live graph.
            if (s.sentOp === "view" || s.paused || s.fresh || s.resumePending) return
            if (s.points.length > 601) return cycle.fail("points")
            const point = s.points[s.points.length - 1]
            if (!point || point.at <= cycle.lastPoint) return
            cycle.lastPoint = point.at
            if (s.sentOp === "restart") cycle.resumed = true
            if (!s.trends?.recording) return cycle.fail("recording")
            const net = s.meters.find(m => m.kind === "network")
            if (!net?.history?.total || !net.session?.started || !net.recording)
                return cycle.fail("network")
            console.log("LIVE", net.historyReadOnly ? "reader" : "writer")
        }
    }

    function sortedBy(field) {
        const rows = session.tasks?.rows
        return rows?.length && session.sentRevision === session.revision && session.query.sort === field
            && rows.every((row, i) => !i || (rows[i - 1][field] ?? -1) >= (row[field] ?? -1))
    }

    Timer {
        interval: Number(Quickshell.env("SYSTEMS_STEP_MS"))
        running: cycle.completed < cycle.rounds
        repeat: true
        onTriggered: cycle.advance()
    }

    function advance() {
        const s = session
        if (s?.failed) return fail("helper")
        if (step > 0 && step <= 36 && !s) return fail("session")
        switch (step) {
        case 0:
            resumed = false
            if (panel) panel.open()
            break
        case 3:
            view.go("tasks")
            break
        case 7:
            if (!s.tasks?.rows?.length) return fail("tasks")
            // Hold the same two views open before cycling. A helper restart
            // would hide any accumulation in a long-running task list.
            if (hold > 0) {
                if (!holding) console.log("LIVE holding")
                holding = true
                --hold
                return
            }
            if (holding) {
                console.log("LIVE held")
                holding = false
            }
            s.change({mode:"processes", sort:"memory", asc:false})
            break
        case 10:
            if (!sortedBy("memory")) return fail("memory_sort")
            s.change({sort:"cpu", asc:false})
            break
        case 13:
            if (!sortedBy("cpu")) return fail("cpu_sort")
            view.go("insights")
            break
        case 17:
            if (!s.insights) return fail("insights")
            view.inspect("network")
            break
        case 21:
            if (s.detailKey !== "network") return fail("network_detail")
            if (testPause) s.togglePause()
            break
        case 24:
            if (!testPause) break
            if (!s.paused) return fail("pause")
            s.togglePause()
            break
        case 28:
            if (testPause && (s.paused || !resumed)) return fail("resume")
            view.inspect("memory")
            break
        case 31:
            if (s.detailKey !== "memory") return fail("memory_detail")
            view.go("tasks")
            break
        case 34:
            if (!s.tasks?.rows?.length) return fail("return")
            view.go("overview")
            break
        case 36:
            if (view.page !== "overview") return fail("overview")
            if (panel) {
                panel.close()
                console.log("LIVE closed")
            }
            break
        case 47:
            // Leave the bar closed for several seconds so a normal desktop
            // poll can claim the lock even at the fast smoke-test cadence.
            if (panel && (panel.opened || view)) return fail("close")
            console.log("LIVE cycle")
            if (++completed === rounds && !panel) s.retire()
            break
        }
        step = (step + 1) % 48
    }
}
