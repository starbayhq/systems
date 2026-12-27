pragma ComponentBehavior: Bound
import QtQuick
import QtTest as Testing
import Quickshell
import "plugin" as Plugin
import "plugin/ui" as Local

ShellRoot {
    id: probe
    QtObject {
        id: host
        property bool sessionLocked: false
        property bool vertical: false
        property int barSize: 32
        property string position: "top"
        property string fontFamily: "monospace"
        property color barForeground: "white"
        property color urgent: "red"
        property bool foregroundAnimationEnabled: false
        property var activePopout: false
        function requestPopout(key) { activePopout = key }
        function releasePopout(key) { activePopout = false }
        function showTooltip(item, text) {}
        function hideTooltip(item) {}
    }
    FloatingWindow {
        visible: true
        implicitWidth: 160
        implicitHeight: host.barSize
        Plugin.Systems { id: panel; bar: host; anchors.centerIn: parent }
    }
    Testing.TestEvent { id: pointer }
    readonly property var desk: panel.desk
    property var popup
    property var sample
    property double started
    property Item link
    property int step: 0
    readonly property var route: ["cold", "tasks", "insights", "overview", "close",
        "warm", "insights", "tasks", "overview", "reopen", "close"]

    function find(item, matches) {
        if (!item.visible) return null
        if (matches(item)) return item
        for (const child of item.children) {
            const found = find(child, matches)
            if (found) return found
        }
        return null
    }
    function readings() {
        const s = desk.session
        if (desk.page === "tasks")
            return s.tasks?.rows?.length && find(desk, item => item.itemRow?.key === s.tasks.rows[0].key)
        if (desk.page === "insights") {
            // A real machine may have no active limits. Check a visible
            // memory leader in both the fixture and the packaged widget.
            const key = s.insights?.busiest?.memory?.[0]?.key
            return key && find(desk, item => item.task?.key === key && item.width)
        }
        return s.meters.length && find(desk, item => item instanceof Local.Readouts && item.itemAtIndex(0)?.datum)
    }
    function fail() {
        console.log("PANEL_FRAME_FAIL", step)
        Qt.quit()
    }

    // Qt's basic render loop delivers frameSwapped on the UI thread. Exclude
    // transparent frames and distinguish the title from the first readings.
    Connections {
        target: probe.desk?.Window.window ?? null
        function onFrameSwapped() {
            const elapsed = Date.now() - probe.started
            const sample = probe.sample, desk = probe.desk
            if (!sample || !desk) return
            let clipped = false
            for (let item = desk; item; item = item.parent) {
                if (!item.opacity) return
                if (item.clip && probe.link.mapToItem(item, 0, probe.link.height).y > item.height + .5)
                    clipped = true
            }
            if (!probe.link.current || !probe.link.Accessible.selected || !probe.link.width)
                return probe.fail()
            if (sample.frame_ms === undefined) {
                const title = desk.strings.t(desk.page === "overview" ? "title" : desk.page)
                if (!probe.find(desk, item => item.objectName === "pageTitle" && item.text === title && item.width))
                    return probe.fail()
                sample.frame_ms = elapsed
            }
            if (clipped) ++sample.clipped_frames
            else if (sample.footer_ms === undefined) sample.footer_ms = elapsed
            if (sample.readings_ms === undefined && probe.readings()) sample.readings_ms = elapsed
        }
    }
    Connections {
        target: probe.popup ?? null
        function onContentHeightChanged() {
            if (probe.sample?.late_resizes !== undefined) ++probe.sample.late_resizes
        }
        function onVisibleChanged() {
            if (!probe.popup.visible && probe.sample?.action === "close")
                probe.sample.hidden_ms = Date.now() - probe.started
        }
    }

    // Let the stock fade and height animations finish between actions. A
    // slow reply can take longer. Only the subprocess deadline bounds it.
    Timer {
        running: true
        repeat: true
        interval: 280
        onTriggered: probe.advance()
    }
    function advance() {
        if (sample) {
            if (sample.action === "close") {
                if (popup.visible || sample.hidden_ms === undefined) return
            } else {
                if (desk?.session.failed || !desk?.focus || !desk.parent.focus || host.activePopout !== panel)
                    return fail()
                if (sample.footer_ms === undefined || sample.readings_ms === undefined) return
            }
            console.log("PANEL_FRAME", JSON.stringify(sample))
            sample = null
        }
        const action = route[step++]
        if (!action) {
            console.log("PANEL_FRAMES_DONE")
            return Qt.quit()
        }
        const reopening = action === "reopen"
        if (reopening) panel.close() // Reopen during the fade with a fresh session.
        const page = reopening ? "tasks" : desk ? action : "overview"
        const target = !desk || action === "close" ? panel : find(desk, item => item.objectName === "nav-" + page)
        const name = target === panel ? action : desk.page + "-" + page
        sample = {action:name}
        started = Date.now()
        if (!target || !pointer.mouseClick(target, target.width / 2, target.height / 2,
                                          reopening ? Qt.RightButton : Qt.LeftButton, 0, 0)) return fail()
        sample.click_ms = Date.now() - started
        if (action === "close") {
            if (desk || host.activePopout) fail()
            return
        }
        if (desk?.page !== page || (target === panel && desk.session.meters.length)) return fail()
        sample.late_resizes = 0
        sample.clipped_frames = 0
        popup = desk.QsWindow.window
        link = target === panel ? find(desk, item => item.objectName === "nav-" + page) : target
        if (!link) fail()
    }
}
