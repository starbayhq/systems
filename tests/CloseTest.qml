pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "plugin/ui" as Local

// No real windows. The prompt only sees these objects and a fake request stream.
Item {
    id: test
    visible: false
    readonly property int owner: 42000001
    readonly property string app: "example.Editor"
    property var closed: []
    QtObject {
        id: model
        property var strings: ({t: key => ["work.askEnd", "work.processCount"].includes(key) ? "%1" : key})
        property bool ready: true
        property bool failed: false
        property bool listing: true
        property bool paused: false
        property bool pausePending: false
        property bool waiting: false
        property int revision: 1
        property int sentRevision: 1
        property int serial: 1
        property string sentOp: ""
        property string notice: ""
        property var tasks: null
        property var ended: []
        property var query: ({mode:"apps", selected:"editor", scope:""})
        signal replyProcessed(string effect)
        function endTask(key, force) {
            ended.push([key, force])
            dispatch("signal")
        }
        function dispatch(op) {
            serial++
            sentOp = op
            waiting = true
        }
        function announce(key) { notice = key }
        function reply(processStart = 22) {
            waiting = false
            tasks = {detail: {key:"editor", name:"Editor", visible:true, group:true,
                windowOwners:[{pid:test.owner, key:test.owner + ":" + processStart, app:test.app}]}}
            replyProcessed("")
        }
    }
    Local.AppClose {
        id: prompt
        width: 500
        session: model
        detail: model.tasks?.detail
        resultsReady: true
        toplevels: []
    }
    Local.WorkInspector {
        id: inspector
        width: 500
        availableHeight: 300
        session: model
        resultsReady: true
    }
    function checkProcesses() {
        const detail = {key:"101:22", name:"Example", pid:101, uid:1000, visible:true, canEnd:true}
        model.notice = ""
        model.query = {mode:"processes", selected:detail.key}
        model.tasks = {detail}
        model.waiting = true
        inspector.ask(false)
        inspector.confirm()
        if (!inspector.queued || model.ended.length) return false
        inspector.cancel()
        model.waiting = false
        model.replyProcessed("")
        if (model.ended.length || model.notice) return false
        for (const waking of [false, true]) {
            model.dispatch("tick")
            inspector.ask(false)
            inspector.confirm()
            if (!inspector.queued) return false
            model.pausePending = true
            // The wake guard can clear before replyProcessed, unlike Pause.
            // Identical rows must not revive a queued confirmation.
            if (waking) {
                model.tasks = {detail}
                model.pausePending = false
            }
            model.waiting = false
            model.replyProcessed("")
            model.pausePending = false
            if (inspector.pending || inspector.queued || model.ended.length) return false
        }
        model.waiting = true
        inspector.ask(true)
        if (inspector.pending) return false
        inspector.ask(false)
        inspector.confirm()
        model.waiting = false
        model.tasks = {detail:Object.assign({}, detail, {key:"101:23"})}
        model.replyProcessed("")
        if (inspector.pending || model.ended.length || model.notice !== "work.stopCancelled") return false

        // A same-revision refresh can invalidate a queued End even without
        // PID reuse. A collapsed child has no destination page.
        const hidden = Object.assign({}, detail, {visible:false, canEnd:false})
        for (const next of [
            {detail:hidden, selectedOffset:0},
            {detail:Object.assign({}, hidden, {child:true})},
            {},
            {detail:Object.assign({}, detail, {canEnd:false})}
        ]) {
            const child = !!next.detail?.child
            model.notice = ""
            const current = {detail:Object.assign({}, detail, {child})}
            model.query = {mode:child ? "apps" : "processes", selected:detail.key}
            model.tasks = current
            inspector.ask(false)
            model.dispatch("tick")
            inspector.confirm()
            if (!inspector.queued) return false
            model.waiting = false
            model.tasks = next
            model.replyProcessed("")
            if (inspector.pending || inspector.queued || inspector.actionable || inspector.stopRequest
                    || model.ended.length || model.notice !== "work.stopCancelled") return false
            // Returning to the old page must not revive the confirmation.
            model.tasks = current
            inspector.confirm()
            if (model.ended.length) return false
        }
        // A scan that would redirect a user who has stopped following a
        // task is discarded before the corrected page is available.
        model.notice = ""
        model.tasks = {detail}
        model.dispatch("tick")
        inspector.ask(false)
        inspector.confirm()
        if (!inspector.queued) return false
        ++model.revision
        model.waiting = false
        model.replyProcessed("")
        if (inspector.pending || inspector.queued || model.ended.length || model.notice !== "work.stopCancelled")
            return false

        // A process can still be visible with a different name or owner.
        // Never carry the old confirmation over to those new details.
        for (const change of [{name:"Updated"}, {uid:1001}]) {
            model.notice = ""
            model.tasks = {detail}
            inspector.ask(false)
            model.dispatch("tick")
            inspector.confirm()
            model.waiting = false
            model.tasks = {detail:Object.assign({}, detail, change)}
            model.replyProcessed("")
            if (inspector.pending || inspector.queued || model.ended.length
                    || model.notice !== "work.stopCancelled") return false
        }
        model.notice = ""
        model.query = {mode:"processes", selected:detail.key}
        model.tasks = {detail}
        inspector.ask(false)
        model.waiting = true
        inspector.confirm()
        if (!inspector.queued || model.ended.length) return false
        model.waiting = false
        model.tasks = {detail}
        model.replyProcessed("")
        if (inspector.pending || inspector.canForce || model.ended.length !== 1
            || model.ended[0][0] !== detail.key || model.ended[0][1] !== false) return false
        model.waiting = false
        model.replyProcessed("denied")
        if (inspector.stopRequest) return false

        // A view of cached rows never proves the process survived the request.
        function requestStop() {
            inspector.ask(false)
            inspector.confirm()
            model.waiting = false
            model.tasks = {detail}
            model.replyProcessed("sent")
            if (!inspector.stopRequest || inspector.canForce) return false
            model.dispatch("view")
            model.waiting = false
            model.replyProcessed("")
            inspector.ask(true)
            if (inspector.pending || inspector.canForce) return false
            model.dispatch("tick")
            model.waiting = false
            model.tasks = {detail}
            model.replyProcessed("")
            return inspector.canForce
        }
        if (!requestStop()) return false
        inspector.ask(true)
        model.paused = true
        inspector.confirm()
        model.paused = false
        if (inspector.pending || inspector.canForce || model.ended.length !== 2) return false
        if (!requestStop()) return false
        inspector.ask(true)
        model.dispatch("tick")
        inspector.confirm()
        if (!inspector.queued) return false
        model.waiting = false
        model.tasks = {detail:Object.assign({}, detail, {key:"101:23"})}
        model.replyProcessed("")
        inspector.confirm()
        model.tasks = {detail}
        if (inspector.pending || inspector.canForce || model.ended.length !== 3
                || model.notice !== "work.stopCancelled") return false
        if (!requestStop()) return false
        inspector.ask(true)
        inspector.confirm()
        return !inspector.canForce && !inspector.pending && model.ended.length === 5
            && model.ended[4][0] === detail.key && model.ended[4][1] === true
    }
    function window(address, pid = owner, appId = app) {
        return {address, lastIpcObject: {pid}, wayland: {
            appId, close: () => test.closed.push(address)
        }}
    }

    function run(strings) {
        model.strings = strings
        const a = window("a"), b = window("b")
        const unrelated = window("other", owner + 1, "other")
        prompt.toplevels = [a, b, unrelated]
        model.reply()
        if (!prompt.ask() || prompt.count !== 2 || closed.length) return false
        prompt.cancel()
        prompt.confirm()
        if (prompt.pending || model.waiting || closed.length) return false
        if (!prompt.ask()) return false
        prompt.confirm()
        prompt.cancel()
        model.reply()
        if (prompt.pending || prompt.checking || closed.length) return false

        // A gap can finish before replyProcessed. Receiving an identical
        // set of windows on wake must not finish a pre-sleep close.
        if (!prompt.ask()) return false
        prompt.confirm()
        model.pausePending = true
        model.pausePending = false
        model.reply()
        if (prompt.pending || prompt.checking || closed.length) return false

        // Session applies a requested pause after publishing the final jobs.
        // A reply in that interval cannot complete a pending close.
        if (!prompt.ask()) return false
        prompt.confirm()
        model.pausePending = true
        model.reply()
        model.pausePending = false
        if (prompt.pending || prompt.checking || closed.length) return false

        // A missing, added or replaced handle invalidates a confirmed target.
        for (const changed of [[a], [a, b, window("c")], [a, window("b")]]) {
            prompt.toplevels = [a, b]
            if (!prompt.ask()) return false
            prompt.confirm()
            if (!prompt.checking || model.sentOp !== "tick" || closed.length) return false
            prompt.toplevels = changed
            model.reply()
            if (prompt.pending || closed.length) return false
        }
        prompt.toplevels = [a, b]
        if (!prompt.ask()) return false
        prompt.confirm()
        model.reply(23)
        if (prompt.pending || closed.length) return false
        if (!prompt.ask()) return false
        prompt.confirm()
        model.sentOp = "view"
        model.reply(23)
        if (prompt.pending || closed.length) return false
        model.paused = true
        if (prompt.available || prompt.ask()) return false
        model.paused = false
        const dialog = window("dialog")
        dialog.wayland.parent = a.wayland
        prompt.toplevels = [a, dialog]
        if (prompt.available) return false
        prompt.toplevels = [a, window("dialog", owner, "other")]
        if (prompt.available) return false
        prompt.toplevels = [a, window("unverified", owner + 1)]
        if (prompt.available) return false
        prompt.toplevels = [window("shell", Quickshell.processId)]
        model.tasks = {detail: {key:"editor", name:"Shell", group:true, visible:true,
            windowOwners:[{pid:Quickshell.processId, key:Quickshell.processId + ":22", app}]}}
        if (prompt.available) return false

        model.reply()
        prompt.toplevels = [a, b, unrelated]
        // Confirming during an ordinary tick must still wait for a second,
        // post-confirmation verification. Cancelling drops the queued action.
        model.dispatch("tick")
        if (!prompt.ask()) return false
        prompt.confirm()
        if (!prompt.queued) return false
        prompt.cancel()
        model.reply()
        if (prompt.pending || model.waiting || closed.length) return false
        model.dispatch("tick")
        if (!prompt.ask()) return false
        prompt.confirm()
        model.reply(23)
        if (prompt.pending || model.waiting || closed.length) return false
        model.reply()
        model.dispatch("tick")
        if (!prompt.ask()) return false
        prompt.confirm()
        if (!prompt.queued || closed.length) return false
        model.reply()
        if (prompt.queued || !model.waiting || !prompt.ticket || closed.length) return false
        prompt.toplevels = [unrelated, b, a]
        if (!prompt.checking || closed.length) return false
        model.reply()
        prompt.confirm()
        if (prompt.pending || closed.join(",") !== "a,b" || model.notice !== "work.closeRequested") return false
        if (prompt.ownerKey) return false
        model.dispatch("tick")
        model.reply()
        if (prompt.ownerKey !== owner + ":22") return false
        prompt.toplevels = [window("a"), b]
        if (prompt.ownerKey) return false

        // Two owners of the same app are both rechecked on the fresh reply.
        const c = window("c", owner + 1)
        const group = Object.assign({}, model.tasks.detail, {windowOwners: [
            {pid:owner, key:owner + ":22", app},
            {pid:owner + 1, key:(owner + 1) + ":23", app}
        ]})
        model.tasks = {detail:group}
        if (prompt.available) return false
        prompt.toplevels = [a, c, unrelated]
        if (prompt.available) return false
        prompt.toplevels = [a, c]
        if (!prompt.ask() || prompt.count !== 2) return false
        prompt.confirm()
        model.waiting = false
        model.tasks = {detail:group}
        return !prompt.pending && !prompt.sent && closed.join(",") === "a,b,a,c" && checkProcesses()
    }
}
