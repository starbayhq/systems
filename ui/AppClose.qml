pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import qs.Commons as C

ColumnLayout {
    id: prompt
    required property var session
    required property var detail
    required property bool resultsReady
    signal returnToList()
    signal revealButton(Item button)
    property var toplevels: session.taskWindows ?? []
    readonly property var strings: session.strings
    readonly property var targets: windowsFor(detail)
    readonly property bool available: targets.length > 0
    property var request: null
    readonly property bool pending: request !== null
    readonly property int count: request?.windows.length ?? 0
    readonly property string summary: question.text + " " + warning.text
    property int ticket: 0
    property bool queued: false
    readonly property bool checking: queued || ticket !== 0
    readonly property bool valid: pending && matches(detail, targets)
    // Only offer an inspection shortcut if a later reading still sees the
    // same complete window set and a single, verified owner process.
    property var sent: null
    readonly property string ownerKey: sent?.verified && matches(detail, targets, sent)
        ? sent.windows[0].key : ""
    visible: pending
    spacing: C.Style.space(4)

    // One process may own several windows. Require both the helper's user and
    // process checks and the compositor's live, complete set of window handles.
    function windowsFor(group) {
        if (!session.listing || !session.ready || session.failed || session.paused || session.pausePending
            || session.query.mode !== "apps" || session.query.scope || !group?.visible
            || !group.group || group.background || group.key !== session.query.selected
            || !group.windowOwners?.length) return []
        const owners = new Map()
        const app = group.windowOwners[0].app
        for (const owner of group.windowOwners) {
            if (!app || owner.app !== app || !Number.isInteger(owner.pid) || owner.pid <= 1
                || owner.pid === Quickshell.processId || owners.has(owner.pid)
                || !/^\d+:\d+$/.test(owner.key) || Number(owner.key.split(":")[0]) !== owner.pid) return []
            owners.set(owner.pid, owner.key)
        }
        const found = new Set()
        const windows = []
        for (const win of toplevels) {
            const ipc = win.lastIpcObject
            const handle = win.wayland
            const pid = ipc?.pid
            const id = handle?.appId || ipc?.class
            if (!owners.has(pid) && id !== app) continue
            // Let the user deal with open dialogs in the app itself.
            if (!owners.has(pid) || id !== app || !handle || handle.parent || !win.address
                || typeof handle.close !== "function" || ipc.mapped === false
                || windows.some(w => w.handle === handle || w.address === win.address)) return []
            found.add(pid)
            windows.push({app, key: owners.get(pid), handle, address: win.address})
        }
        return found.size === owners.size ? windows : []
    }

    function matches(group, current, original = request) {
        return original && group?.key === original.key && session.revision === original.revision
            && current.length === original.windows.length
            && original.windows.every(old => old.handle && current.some(now =>
                old.handle === now.handle && old.address === now.address
                && old.app === now.app && old.key === now.key))
    }
    function ask() {
        if (pending || !resultsReady || !available) return false
        sent = null
        request = {key: detail.key, name: detail.displayName || detail.name,
                   revision: session.revision, windows: targets}
        cancelButton.forceActiveFocus()
        return true
    }
    function cancel() {
        if (!pending) return
        queued = false
        ticket = 0
        request = null
        returnToList()
    }
    function changed() {
        cancel()
        session.announce("work.windowsChanged")
    }
    onTargetsChanged: {
        if (pending && !matches(detail, targets)) changed()
        if (sent && !matches(detail, targets, sent)) sent = null
    }

    function confirm() {
        if (!valid || checking || !resultsReady) return
        if (session.waiting) {
            queued = true
            return
        }
        // A cached view can be several seconds old. Request a new process
        // snapshot and accept only that specific response, never a later tick.
        const expected = session.serial + 1
        session.dispatch("tick")
        if (!session.waiting || session.sentOp !== "tick" || session.serial !== expected) {
            changed()
            return
        }
        ticket = expected
    }

    Connections {
        target: prompt.session
        enabled: prompt.pending || !!prompt.sent
        function onRevisionChanged() {
            prompt.sent = null
            if (prompt.pending) prompt.changed()
        }
        function onReplyProcessed() {
            if (!prompt.queued) return
            prompt.queued = false
            if (!prompt.valid || !prompt.resultsReady) prompt.changed()
            else prompt.confirm()
        }
        function onTasksChanged() {
            const model = prompt.session
            const group = model.tasks?.detail
            if (prompt.sent && !prompt.sent.verified && !model.waiting && model.sentOp === "tick"
                && model.serial > prompt.sent.serial && model.sentRevision === model.revision
                && prompt.matches(group, prompt.windowsFor(group), prompt.sent))
                prompt.sent = Object.assign({}, prompt.sent, {verified: true})
            if (!prompt.ticket) return
            if (model.waiting || model.serial !== prompt.ticket || model.sentOp !== "tick"
                || model.sentRevision !== model.revision || !prompt.matches(group, prompt.windowsFor(group))) {
                prompt.changed()
                return
            }
            const windows = prompt.request.windows
            if (group.windowOwners.length === 1)
                prompt.sent = Object.assign({}, prompt.request, {serial: model.serial})
            prompt.cancel()
            for (const window of windows) window.handle.close()
            model.announce("work.closeRequested")
        }
    }

    Ink {
        id: question
        Layout.fillWidth: true
        font.bold: true
        wrapMode: Text.Wrap
        maximumLineCount: 3
        text: prompt.request ? prompt.strings.tn("work.closeWindows", prompt.count)
            .arg(prompt.request.name).arg(C.I18n.formatNumber(prompt.count)) : ""
    }
    Ink {
        id: warning
        Layout.fillWidth: true
        text: prompt.strings.t("work.closeHint")
        maximumLineCount: 4
        wrapMode: Text.WordWrap
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: C.Style.space(8)
        Press {
            id: cancelButton
            text: prompt.strings.t("work.cancel")
            keyText: "Esc"
            Accessible.description: keyText + ". " + prompt.summary
            onActiveFocusChanged: if (activeFocus) prompt.revealButton(cancelButton)
            onClicked: prompt.cancel()
        }
        Press {
            id: closeButton
            destructive: true
            Accessible.description: prompt.summary
            text: prompt.checking ? prompt.strings.t("work.checkingWindows")
                : prompt.pending ? prompt.strings.tn("work.closeCount", prompt.count)
                    .arg(C.I18n.formatNumber(prompt.count)) : ""
            enabled: prompt.valid && !prompt.checking && prompt.resultsReady
            onActiveFocusChanged: if (activeFocus) prompt.revealButton(closeButton)
            onClicked: if (visible && enabled) {
                if (!inView()) {
                    closeButton.forceActiveFocus()
                    return prompt.revealButton(closeButton)
                }
                prompt.confirm()
            }
        }
        Item { Layout.fillWidth: true }
    }
}
