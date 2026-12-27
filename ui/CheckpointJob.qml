pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io

// A closed bar and a sleeping window both need occasional short readings.
// The two checks around midnight can be close together. Keep one follow-up
// if the previous writer is still saving, unless live sampling resumes.
Item {
    id: job
    visible: false
    property bool eligible: true
    property bool blocked: false
    property bool pending: false
    readonly property bool busy: worker.running
    readonly property bool runnable: pending && eligible && !blocked && !busy

    function request() {
        if (eligible) pending = true
    }
    function start() {
        if (!runnable) return
        pending = false
        worker.running = true
    }
    onEligibleChanged: if (!eligible) pending = false
    onRunnableChanged: if (runnable) Qt.callLater(start)

    Process {
        id: worker
        command: ["/usr/bin/python3", "-IBS", decodeURIComponent(
            Qt.resolvedUrl("../monitor.py").toString().slice(7)), "--baseline"]
    }
    Timer {
        // Give an in-flight write a short grace period on return.
        interval: job.eligible ? 4000 : 500
        running: job.busy
        onTriggered: worker.running = false
    }
}
