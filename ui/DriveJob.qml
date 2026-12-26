pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io

// Authorization may outlive a bar popout. Keep it separate from the sampler
// so a desktop permission prompt cannot stall readings or trip its timeout.
Item {
    id: job
    visible: false
    property var active: null
    property var result: null
    signal completed(var action)

    function start(action) {
        if (active || worker.running || !["mount", "unmount"].includes(action?.op)
                || !/^[0-9a-f]{64}$/.test(action.token)) return false
        result = null
        clearResult.stop()
        active = {token:action.token, op:action.op, name:action.name}
        worker.command = ["/usr/bin/python3", "-IBS", decodeURIComponent(
            Qt.resolvedUrl("../monitor.py").toString().slice(7)), "--drive", action.op, action.token]
        timeout.interval = 5000
        timeout.start()
        worker.running = true
        return true
    }
    function finish(message) {
        if (!active) return
        timeout.stop()
        const action = active
        result = Object.assign({}, action, {message})
        clearResult.restart()
        completed(action)
        active = null
    }
    Timer { id: clearResult; interval: 9000; onTriggered: job.result = null }
    Timer {
        id: timeout
        onTriggered: {
            worker.running = false
            job.finish("storage.unknown")
        }
    }
    Process {
        id: worker
        onStarted: { timeout.interval = 145000; timeout.restart() }
        stdout: StdioCollector { id: reply }
        onExited: code => {
            const key = reply.text.trim()
            job.finish(code === 0 && /^storage\.[A-Za-z]+$/.test(key) ? key : "storage.unknown")
        }
    }
}
