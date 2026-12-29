pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import qs.Commons
import qs.Commons as Commons
import "Units.js" as Units

Flickable {
    id: inspector
    required property var session
    required property bool resultsReady
    property bool choosingRow: false
    property string rateHint: ""
    property bool offerFollow: false
    required property real availableHeight
    signal returnToList()
    signal follow()
    signal toggle()
    signal showOwner(string key)
    signal showRelated(string key)
    readonly property var strings: session.strings
    readonly property var query: session.query
    readonly property bool apps: query.mode === "apps"
    readonly property string selectedKey: query.selected || ""
    property bool detailsOpen: false
    readonly property bool technical: !apps || detailsOpen
    // Drop the previous task's actions immediately, but keep its space
    // while the helper looks up the new selection. Otherwise the list can
    // gain several rows for one frame, then scroll back on the reply.
    property real reservedHeight: 0
    function reserveSpace() {
        if (visible && !confirming && height > gap) reservedHeight = height
    }
    onSelectedKeyChanged: {
        if (selectedKey && session.tasks?.detail) reserveSpace()
        detailsOpen = false
        contentY = 0
    }
    FrameAnimation {
        // Let the next frame lay out the new facts before giving back space.
        running: inspector.visible && inspector.resultsReady && inspector.reservedHeight > 0
        onTriggered: if (currentFrame >= 2) inspector.reservedHeight = 0
    }
    // A burst of keys can return to the original row before any new
    // snapshot arrives. Keep the previous actions retired until it does.
    readonly property var detail: !choosingRow && selectedKey && session.tasks?.detail?.key === selectedKey
        ? session.tasks.detail : null
    readonly property bool listed: !!detail && detail.visible !== false
    readonly property bool backgroundGroup: !!detail?.group && !!detail?.background
    readonly property bool hasWindow: listed && !!detail?.windowPid && !detail.background
    readonly property bool actionable: listed && session.listing && session.ready && !session.failed
        && !session.paused && !session.pausePending && !!detail && !detail.group && detail.pid > 1 && detail.canEnd === true
    readonly property var facts: detail?.facts || []
    readonly property int gap: Style.space(4)
    readonly property bool compact: width < Style.space(540)
    readonly property bool overflow: contentHeight > height
    readonly property var labels: ({
        "State": "state", "Threads": "threads", "Age": "age", "User ID": "userId",
        "Parent PID": "parent", "Cgroup memory": "cgroup", "Memory limit": "limit",
        "Memory pressure (10 s)": "pressure"
    })

    // The confirmation belongs to one process incarnation, never to a slot in the list.
    property var pending: null
    readonly property string stopSummary: pending ? [question.text, targetPid.text, warning.text].join(" ") : ""
    property bool queued: false
    readonly property bool confirming: !!pending || closeApp.pending
    // A successful signal request alone doesn't mean the task is hung. Wait
    // for a subsequent poll of that exact task before offering Force stop.
    property var stopRequest: null
    readonly property bool canForce: !!stopRequest?.survived && matchesTask(stopRequest)
    readonly property bool valid: !!pending && matchesTask(pending) && (!pending.force || canForce)
    function matchesTask(target) {
        // The selected detail can disappear before dependent bindings update.
        return !!detail && !!target && actionable && target.key === detail.key && target.pid === detail.pid
            && target.uid === detail.uid && target.name === detail.name && target.revision === session.revision
    }
    onDetailChanged: {
        if (stopRequest && !matchesTask(stopRequest)) stopRequest = null
        if (pending && !valid) invalidate()
    }
    onActionableChanged: if (!actionable) {
        stopRequest = null
        if (pending) invalidate()
    }
    onVisibleChanged: if (!visible) {
        reservedHeight = 0
        queued = false
        pending = null
        stopRequest = null
        closeApp.cancel()
    }

    function displayName(row) {
        if (row.group && row.background) return strings.t("work.background")
        return row.displayName || row.name || ""
    }

    function processCount(count) {
        return count === 1 ? strings.t("work.oneProcess")
                           : strings.t("work.processCount").arg(Commons.I18n.formatNumber(count))
    }

    function ask(force) {
        if (!resultsReady || !actionable || confirming || (force ? !canForce : !!stopRequest)) return
        pending = { key: detail.key, pid: detail.pid, uid:detail.uid, name: detail.name, revision: session.revision,
                    child: !!detail.child && !detail.background, force: force }
        cancelButton.forceActiveFocus()
    }

    function cancel() {
        if (closeApp.pending) closeApp.cancel()
        if (!pending) return
        queued = false
        pending = null
        returnToList()
    }

    function invalidate() {
        // The user may already have confirmed while a refresh was in flight.
        // An invalid target never reaches the helper, so it cannot report a result.
        const requested = queued
        cancel()
        if (requested && session.ready && !session.failed && !session.paused && !session.pausePending)
            session.announce("work.stopCancelled")
    }

    function confirm() {
        if (!valid || !resultsReady || queued) return
        if (session.waiting) {
            queued = true
            return
        }
        const target = pending
        cancel()
        const ticket = session.serial + 1
        session.endTask(target.key, target.force)
        if (session.serial !== ticket || session.sentOp !== "signal" || !session.waiting) return
        stopRequest = target.force ? null : Object.assign({}, target, {ticket})
    }

    Connections {
        target: inspector.session
        enabled: !!inspector.pending || !!inspector.stopRequest
        function onRevisionChanged() {
            inspector.stopRequest = null
            inspector.invalidate()
        }
        function onReplyProcessed(effect) {
            const target = inspector.stopRequest
            const model = inspector.session
            if (target && !target.survived) {
                if (!inspector.matchesTask(target)) inspector.stopRequest = null
                else if (model.serial === target.ticket && !target.sent)
                    inspector.stopRequest = model.sentOp === "signal" && effect === "sent"
                        ? Object.assign({}, target, {sent:true}) : null
                else if (target.sent && model.serial > target.ticket && model.sentOp === "tick"
                        && inspector.resultsReady && !model.waiting)
                    inspector.stopRequest = Object.assign({}, target, {survived:true})
            }
            if (!inspector.queued) return
            if (!inspector.valid || !inspector.resultsReady) return inspector.invalidate()
            inspector.queued = false
            inspector.confirm()
        }
    }

    // On short panels leave room to see the selected task above its details.
    contentWidth: width
    contentHeight: query.selected ? content.implicitHeight + 3 * gap : gap
    // A long list of relatives or group facts shouldn't squeeze the table
    // down to two rows. Keep the actions and activity visible above them.
    readonly property real overviewHeight: Math.max(availableHeight * .58,
        activity.y + activity.height + gap * 2 + edge.height)
    readonly property real preferredHeight: activity.visible && contentHeight > overviewHeight + Style.space(20)
        ? overviewHeight : contentHeight
    height: Math.min(reservedHeight || preferredHeight, Math.max(0, availableHeight))
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollEdge {
        id: edge
        viewport: inspector
        enabled: !inspector.confirming
        height: Math.min(Style.space(10), Math.max(0, Math.floor(inspector.availableHeight / 10)))
    }
    // A read-only task can have several rows of facts and no buttons.
    // Keep those facts reachable with Tab and the keyboard alone.
    activeFocusOnTab: activeFocus || (overflow && !confirming)
    Keys.onPressed: event => {
        if (!overflow || event.modifiers !== Qt.NoModifier) return
        const limit = contentHeight - height
        let offset = contentY
        if (event.key === Qt.Key_Up) offset -= Style.space(32)
        else if (event.key === Qt.Key_Down) offset += Style.space(32)
        else if (event.key === Qt.Key_PageUp) offset -= height * .85
        else if (event.key === Qt.Key_PageDown) offset += height * .85
        else if (event.key === Qt.Key_Home) offset = 0
        else if (event.key === Qt.Key_End) offset = limit
        else return
        // Keep a pinned sample selected while scrolling through its rates.
        // Leave confirmation buttons while reading so Tab returns to Cancel.
        if (confirming || !activity.pinned) forceActiveFocus()
        contentY = Math.max(0, Math.min(limit, offset))
        event.accepted = true
    }
    Keys.onEscapePressed: {
        if (confirming) cancel()
        else returnToList()
    }
    Controls.ScrollBar.vertical: Controls.ScrollBar {
        id: scrollBar
        anchors.right: parent.right
        policy: inspector.overflow ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
        width: inspector.gap
        padding: 0
        background: Item {}
        contentItem: Rectangle {
            color: inspector.activeFocus ? Commons.Color.menu.selectedText : Util.alpha(Commons.Color.menu.text, 0.38)
        }
    }
    onConfirmingChanged: {
        reservedHeight = 0
        contentY = 0
    }
    onContentHeightChanged: if (contentY > 0) contentY = Math.min(contentY, Math.max(0, contentHeight - height))
    onContentYChanged: {
        if (activity.pinned || !(moving || scrollBar.pressed)) return
        const control = focusedControl()
        if (!control) return
        const top = control.mapToItem(inspector, 0, 0).y
        if (top >= height || top + control.height <= 0) forceActiveFocus()
    }
    onWidthChanged: if (visible && selectedKey) revealFocus.restart()
    onHeightChanged: if (visible && selectedKey) revealFocus.restart()
    function focusedControl() {
        const control = inspector.Window.window?.activeFocusItem
        for (let item = control?.parent; item; item = item.parent) {
            if (item === contentItem) return control
        }
        return null
    }
    // Coalesce focus and reflow after layout. Unloading Tasks also
    // destroys this timer, even if a prompt closed in the same event.
    Timer {
        id: revealFocus
        interval: 0
        onTriggered: if (inspector.overflow && !inspector.moving) inspector.reveal(inspector.focusedControl())
    }
    function reveal(button) {
        // Confirmation buttons can take focus before the new row has been laid out.
        if (!button?.activeFocus || !button.visible) return
        const top = button.mapToItem(contentItem, 0, 0).y
        // On a short tile the comparison is at the bottom of a card
        // taller than the viewport. Keep it above the scroll fade.
        const bottomOffset = Math.min(contentHeight - height, top + button.height - height + edge.height)
        if (top < contentY) contentY = activity.pinned ? Math.max(top, bottomOffset) : top
        else if (bottomOffset > contentY) contentY = bottomOffset
    }
    component Action: Press {
        onActiveFocusChanged: if (activeFocus) revealFocus.restart()
    }
    Rectangle { width: parent.width; height: 1; color: Util.alpha(Commons.Color.menu.text, 0.15) }

    Column {
        id: content
        anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: inspector.gap
                  rightMargin: inspector.overflow ? inspector.gap * 2 : 0 }
        visible: !!inspector.query.selected
        spacing: inspector.gap

        GridLayout {
            width: parent.width
            visible: !inspector.confirming
            columns: width < Style.space(820) || width < actions.naturalWidth + Style.space(300) ? 1 : 2
            rowSpacing: inspector.gap
            columnSpacing: inspector.gap
            RowLayout {
                Layout.fillWidth: true
                spacing: inspector.gap * 2
                Ink {
                    visible: inspector.technical && !!inspector.detail?.pid
                    text: inspector.strings.t("work.pid") + " " + Commons.I18n.formatNumber(inspector.detail?.pid || 0)
                    font.pixelSize: inspector.compact ? Style.font.bodySmall : Style.font.body
                }
                Ink {
                    Layout.fillWidth: true
                    font.bold: true
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    text: {
                        const item = inspector.detail
                        if (!item) return inspector.strings.t(inspector.resultsReady ? "work.gone" : "work.loading")
                        if (inspector.backgroundGroup) return inspector.displayName(item)
                        const parts = [inspector.technical ? item.name : inspector.displayName(item)]
                        if (inspector.technical) parts.push(item.user)
                        if (item.workspace) parts.push(inspector.strings.t("work.workspace").replace(" %1", "\u00a0%1").arg(item.workspace))
                        if (item.title) parts.push(item.title)
                        return parts.filter(Boolean).join(inspector.compact ? " · " : "  ·  ")
                    }
                }
                Ink {
                    visible: inspector.detail !== null && !inspector.listed
                    text: inspector.strings.t(inspector.session.tasks?.selectedOffset !== undefined ? "work.offPage"
                        : inspector.session.tasks?.selectedParent ? "work.grouped" : "work.filtered")
                }
            }
            GridLayout {
                id: actions
                // Fit the actions actually offered for this task. A group with
                // only three actions usually fits on one row even in a tiled window.
                readonly property real naturalWidth: {
                    let total = 0
                    for (const action of children)
                        if (action.visible) total += action.implicitWidth + columnSpacing
                    return total - columnSpacing
                }
                columns: naturalWidth <= content.width ? 4 : 2
                columnSpacing: inspector.gap
                rowSpacing: inspector.gap
                visible: !!inspector.detail
                Action {
                    visible: inspector.offerFollow
                    enabled: inspector.resultsReady && !inspector.session.pausePending
                    text: inspector.strings.t("work.follow")
                    keyText: inspector.compact ? "" : "Ctrl+L"
                    onClicked: if (visible && enabled) inspector.follow()
                }
                Action {
                    visible: inspector.hasWindow
                    enabled: !inspector.session.paused && !inspector.session.pausePending && inspector.resultsReady
                    opacity: enabled ? 1 : 0.48
                    text: inspector.strings.t("work.show")
                    keyText: !inspector.compact && enabled ? "Enter" : ""
                    property var pressedWindow: null
                    onPressed: pressedWindow = inspector.detail?.windowId
                    onCanceled: pressedWindow = null
                    onClicked: {
                        const item = inspector.detail
                        const changed = pressedWindow != null && pressedWindow !== item?.windowId
                        pressedWindow = null
                        if (!enabled || !inspector.hasWindow) return
                        if (changed) inspector.session.announce("work.windowGone")
                        else inspector.session.visit(item.windowPid, item.windowId)
                    }
                }
                Action {
                    visible: inspector.listed && !!inspector.detail?.group
                    text: inspector.strings.t(inspector.query.expanded === inspector.query.selected
                        ? "work.hideProcesses" : "work.showProcesses")
                    keyText: inspector.compact ? "" : "Space"
                    onClicked: inspector.toggle()
                }
                Action {
                    visible: inspector.apps && !inspector.backgroundGroup
                    text: inspector.strings.t(inspector.detailsOpen ? "hideDetails" : "showDetails")
                    Accessible.expandable: true
                    Accessible.expanded: inspector.detailsOpen
                    onClicked: {
                        inspector.detailsOpen = !inspector.detailsOpen
                        if (!inspector.detailsOpen && inspector.query.pss) inspector.session.change({pss:""})
                    }
                }
                Action {
                    visible: closeApp.available && !closeApp.ownerKey
                    text: inspector.strings.t("work.closeApp")
                    enabled: inspector.resultsReady
                    onClicked: if (visible && enabled) closeApp.ask()
                }
                Action {
                    visible: !!closeApp.ownerKey
                    enabled: inspector.resultsReady
                    text: inspector.strings.t("work.showOwner")
                    onClicked: if (visible && enabled && closeApp.ownerKey) inspector.showOwner(closeApp.ownerKey)
                }
                Action {
                    visible: !!inspector.detail?.canEnd && !inspector.detail?.group && !inspector.canForce
                    enabled: inspector.actionable && inspector.resultsReady && !inspector.stopRequest
                    opacity: enabled ? 1 : 0.48
                    text: inspector.strings.t(inspector.stopRequest ? "work.ending" : "work.end")
                    keyText: enabled && !inspector.compact ? "Del" : ""
                    onClicked: if (visible && enabled) inspector.ask(false)
                }
                Action {
                    visible: inspector.canForce
                    enabled: inspector.canForce && inspector.resultsReady
                    opacity: enabled ? 1 : 0.48
                    text: inspector.strings.t("work.forceQuit")
                    destructive: true
                    onClicked: if (visible && enabled) inspector.ask(true)
                }
            }
        }

        TaskActivity {
            id: activity
            objectName: "task-activity"
            width: parent.width
            visible: !inspector.confirming && !!inspector.detail
            detail: inspector.detail
            strings: inspector.strings
            samples: inspector.session.tasks?.activity ?? []
            rateHint: inspector.rateHint
            span: inspector.session.span ?? 60
            onReveal: revealFocus.restart()
        }
        Ink {
            objectName: "task-coverage"
            width: parent.width
            visible: !inspector.confirming && !!text
            text: {
                const row = inspector.detail
                if (!row) return ""
                const latest = row.cpuPartial || row.memoryPartial || row.ioPartial
                const sample = activity.probe?.partial
                if (!latest && !sample) return ""
                const words = inspector.strings
                const notes = []
                if (latest && (!sample || activity.probe !== activity.series[activity.series.length - 1]))
                    notes.push((activity.probe ? words.t("work.latest") + " " : "") + Units.coverageNote(row, words))
                if (sample) notes.push(activity.stamp + " " + Units.coverageNote(sample, words))
                return notes.join("\n") + " " + words.t("work.completeOnly")
            }
            font.pixelSize: Style.font.bodySmall
            wrapMode: Text.WordWrap
            maximumLineCount: 8
        }
        AppClose {
            id: closeApp
            width: parent.width
            session: inspector.session
            detail: inspector.detail
            resultsReady: inspector.resultsReady
            onReturnToList: inspector.returnToList()
            onRevealButton: revealFocus.restart()
        }
        Ink {
            width: parent.width
            visible: !inspector.confirming && inspector.canForce
            text: inspector.strings.t("work.stillRunning")
            font.pixelSize: Style.font.bodySmall
            wrapMode: Text.WordWrap
            maximumLineCount: 2
        }

        GridLayout {
            id: memory
            width: parent.width
            visible: !inspector.confirming && inspector.detailsOpen && inspector.detail?.canMeasureMemory === true
            columns: width < Style.space(540) ? 1 : 2
            columnSpacing: inspector.gap * 2
            rowSpacing: inspector.gap
            readonly property var share: inspector.detail?.pss
            Setting {
                id: measurement
                checked: inspector.query.pss === inspector.selectedKey
                enabled: inspector.resultsReady && !inspector.session.paused
                text: inspector.strings.t("work.memoryShare")
                onActiveFocusChanged: if (activeFocus) revealFocus.restart()
                onClicked: if (enabled) inspector.session.change({pss:checked ? "" : inspector.selectedKey})
            }
            Ink {
                Layout.fillWidth: true
                font.pixelSize: Style.font.bodySmall
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                text: {
                    if (inspector.query.pss !== inspector.selectedKey) return inspector.strings.t("work.pssHint")
                    const share = memory.share
                    if (!share) return inspector.strings.t(inspector.session.paused ? "noReading" : "work.loading")
                    if (!share.measured || share.bytes == null) return inspector.strings.t("work.pssUnavailable")
                    const partial = share.measured !== share.total
                    const size = Units.memory(share.bytes, partial)
                    if (partial)
                        return inspector.strings.t("work.pssPartial").arg(size)
                            .arg(Commons.I18n.formatNumber(share.measured)).arg(Commons.I18n.formatNumber(share.total))
                    return inspector.strings.t("work.pssTotal").arg(size)
                }
            }
        }
        TaskRelations {
            width: parent.width
            processKey: inspector.selectedKey
            words: inspector.strings
            relations: inspector.technical && inspector.listed && !inspector.confirming && !inspector.detail?.group
                ? inspector.detail?.relations : null
            enabled: inspector.resultsReady && !inspector.session.pausePending
            onReveal: revealFocus.restart()
            onJump: key => inspector.showRelated(key)
            onLostTarget: {
                inspector.forceActiveFocus()
                inspector.session.announce("relations.changed")
            }
        }
        GridLayout {
            id: factGrid
            visible: inspector.technical && !inspector.backgroundGroup && inspector.facts.length > 0 && !inspector.confirming
            width: parent.width
            columns: width >= Style.space(712) ? 4 : width >= Style.space(552) ? 3 : 2
            uniformCellWidths: true
            columnSpacing: inspector.gap * 3
            rowSpacing: inspector.gap * 2
            Repeater {
                model: factGrid.visible ? inspector.facts.length : 0
                delegate: FactCell {
                    required property int index
                    readonly property var fact: inspector.facts[index] || []
                    Layout.alignment: Qt.AlignTop
                    caption: inspector.labels[fact[0]] ? inspector.strings.t("work." + inspector.labels[fact[0]]) : fact[0] || ""
                    value: fact[0] === "State" ? inspector.strings.t("work.state." + fact[1], fact[1])
                        : fact[2] === "B" ? Units.memory(fact[1])
                        : Units.friendly(fact[1], fact[2])
                }
            }
        }

        RowLayout {
            visible: !!inspector.pending
            width: parent.width
            spacing: inspector.gap
            Ink {
                id: question
                Layout.fillWidth: true
                text: inspector.strings.t(inspector.pending?.force ? "work.askForce" : "work.askEnd")
                    .arg(inspector.pending?.name || "")
                font.bold: true
                wrapMode: Text.Wrap
                maximumLineCount: 2
            }
            Ink {
                id: targetPid
                text: inspector.strings.t("work.pid") + " " + Commons.I18n.formatNumber(inspector.pending?.pid || 0)
                font.pixelSize: Style.font.bodySmall
            }
        }
        Ink {
            id: warning
            visible: !!inspector.pending
            width: parent.width
            text: (inspector.pending?.child ? inspector.strings.t("work.onlyTask") + " " : "")
                + inspector.strings.t("work.warning")
            wrapMode: Text.WordWrap
            maximumLineCount: 4
        }
        RowLayout {
            visible: !!inspector.pending
            width: parent.width
            spacing: inspector.gap * 2
            Action {
                id: cancelButton
                text: inspector.strings.t("work.cancel")
                keyText: "Esc"
                Accessible.description: keyText + ". " + inspector.stopSummary
                onClicked: inspector.cancel()
            }
            Action {
                id: endButton
                text: inspector.strings.t(inspector.pending?.force ? "work.forceQuit" : "work.end")
                Accessible.description: inspector.stopSummary
                enabled: inspector.valid && inspector.resultsReady && !inspector.queued
                destructive: true
                onClicked: if (visible && enabled) {
                    if (!inView()) {
                        endButton.forceActiveFocus()
                        return inspector.reveal(endButton)
                    }
                    inspector.confirm()
                }
            }
            Item { Layout.fillWidth: true }
        }
    }
}
