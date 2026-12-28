pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtTest as Testing
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local
import "plugin/ui/Units.js" as Units

ShellRoot {
    id: test
    C.Translations { id: words; directory: Qt.resolvedUrl("plugin/i18n") }
    Testing.TestEvent { id: events }

    // Publish snapshots independently of keyboard events. No process or
    // window action can leave this fixture.
    QtObject {
        id: model
        property var strings: words
        property bool ready: true
        property bool failed: false
        property bool listing: true
        property bool paused: false
        property bool pausePending: false
        property bool waiting: false
        property bool followSelection: true
        property int revision: 0
        property int sentRevision: 0
        property var tasks: null
        property var query: ({mode:"processes", selected:"100:8", scope:"", offset:0, limit:50,
                              search:"", expanded:"", sort:"cpu", mine:false, asc:false})
        property int visited: 0
        function endTask(key, force) { test.fail("unexpected signal") }
        function visit(pid) { visited = pid }
        function flushQuery() {}
        function change(patch) {
            query = Object.assign({}, query, patch)
            ++revision
        }
        signal replyProcessed(string effect)
        function publish(result) {
            sentRevision = revision
            tasks = result
            replyProcessed("")
        }
    }
    FloatingWindow {
        visible: true
        implicitWidth: 920
        implicitHeight: 484
        Local.Worklist { id: work; width: 920; height: 484; session: model; focus: true }
    }

    property int step: 0
    property var table
    property var inspector
    property var sources
    property int listHeight: 0
    property real listTop: 0
    function find(item, match) {
        if (match(item)) return item
        for (const child of item.children) {
            const found = find(child, match)
            if (found) return found
        }
        return null
    }
    function task(pid) {
        return {key:pid + ":8", pid, name:"Task " + pid, uid:1000, user:"sample", canEnd:true,
                cpu:1, memory:1e6, io:0, members:1, windowPid:pid, unit:"task" + pid + ".service"}
    }
    function sample(index, extra = {}) {
        const length = Math.min(model.query.limit, (extra.count ?? 100) - model.query.offset)
        const rows = Array.from({length}, (_, i) => task(101 + i))
        const detail = Object.assign(task(100), {visible:index >= 0, canEnd:index >= 0, facts:[["Threads", 3]]})
        if (index >= 0) rows[index] = detail
        model.publish(Object.assign({rows, detail, count:100, offset:model.query.offset}, extra))
    }
    function press(key) { events.keyClick(key, 0, 0) }
    function fail(reason) { console.log("NAV_FAIL", step, reason); Qt.quit() }
    function inView(list, index) {
        const row = list.itemAtIndex(index)
        return row && row.y >= list.contentY && row.y + row.height <= list.contentY + list.height
    }
    function checkReadings() {
        // The same delegate can receive fresh counters and a different task
        // without a change to the list length. Unknown and zero must differ.
        const rows = model.tasks.rows.slice()
        for (const row of [Object.assign(task(102), {cpu:null, memory:0, io:null}),
                           Object.assign(task(102), {cpu:0, memory:0, io:0}),
                           Object.assign(task(819), {cpu:0.25, memory:3 * 1024 ** 3, io:1300})]) {
            rows[1] = row
            model.publish(Object.assign({}, model.tasks, {rows:rows.slice()}))
            const item = table.itemAtIndex(1)
            const readings = [Units.pretty(row.cpu, "%"), Units.memory(row.memory), Units.friendly(row.io, "B/s")]
            if (!item || item.Accessible.name !== row.name
                || !item.Accessible.description.includes(words.t("work.pid") + " " + row.pid)
                || !readings.every(value => item.Accessible.description.includes(value)
                    && find(item, child => child.text === value))) return false
        }
        sample(0)
        return true
    }
    function checkServiceReadings() {
        const list = find(sources, item => item instanceof ListView)
        const rows = model.tasks.services.rows
        for (const row of [Object.assign(task(100), {cpu:null, memory:null, io:null}),
                           Object.assign(task(100), {cpu:0, memory:0, io:0}),
                           Object.assign(task(800), {cpu:100, memory:3 * 1024 ** 3, io:1300, members:2})]) {
            model.publish({services:{rows:[row, ...rows.slice(1)]}})
            const item = list.itemAtIndex(0)
            const count = row.members === 1 ? words.t("work.oneProcess")
                : words.t("work.processCount").arg(Units.number(row.members, 0))
            const readings = [Units.pretty(row.cpu, "%", row.cpu >= 100 ? 0 : 1),
                Units.memory(row.memory), Units.friendly(row.io, "B/s")]
            if (!item || item.target !== row.key || !item.Accessible.name.startsWith([row.name, row.unit, count].join(", "))
                || !readings.every((value, i) => item.Accessible.name.includes(value)
                    && find(item, child => child.visible && child.objectName === "service-value-" + i)?.text === value)) return false
        }
        model.publish({services:{rows}})
        return true
    }
    function checkBurst() {
        const rows = model.tasks.rows
        const stride = Math.max(1, Math.floor(table.height / work.rowHeight) - 1)
        // Hold the first lookup in flight. Home revisits the old detail's key.
        for (const [key, index] of [[Qt.Key_Down, 1], [Qt.Key_Down, 2], [Qt.Key_Up, 1],
                                    [Qt.Key_Home, 0], [Qt.Key_PageDown, stride]]) {
            const previous = work.selection
            press(key)
            if (work.selection !== index || model.query.selected !== rows[index].key
                || !inView(table, index) || !table.itemAtIndex(index).chosen
                || table.itemAtIndex(previous)?.chosen) return false
            if (!model.waiting) {
                model.sentRevision = model.revision
                model.waiting = true
            }
            press(Qt.Key_Enter)
            press(Qt.Key_Delete)
            if (inspector.resultsReady || inspector.detail || inspector.actionable
                || model.visited || inspector.confirming) return false
        }
        // The last request can finish before the new rows are published.
        model.sentRevision = model.revision
        model.waiting = false
        if (inspector.resultsReady) return false
        const detail = Object.assign({}, rows[stride], {visible:true, facts:[["Threads", 7]]})
        model.publish(Object.assign({}, model.tasks, {detail}))
        if (inspector.detail?.key !== detail.key || inspector.facts[0]?.[1] !== 7 || !inspector.actionable) return false
        press(Qt.Key_Enter)
        press(Qt.Key_Delete)
        if (model.visited !== detail.pid || inspector.pending?.key !== detail.key || !inspector.valid) return false
        inspector.cancel()
        return true
    }
    function checkDetached() {
        // Leave half a row showing at each edge. Scrolling must not let
        // Enter or Delete act on the earlier selection above the viewport.
        const last = 20 + Math.floor(table.height / work.rowHeight) - 1
        for (const [key, expected] of [[Qt.Key_Down, 21], [Qt.Key_Up, last], [Qt.Key_PageDown, last],
                                        [Qt.Key_PageUp, 21], [Qt.Key_Return, 21], [Qt.Key_Space, 21]]) {
            model.followSelection = false
            model.change({selected:"100:8"})
            sample(1)
            table.contentY = table.originY + 20.5 * work.rowHeight
            press(Qt.Key_Delete)
            if (inspector.confirming) return false
            press(key)
            if (work.selection !== expected || model.visited) return false
        }
        return true
    }

    Timer {
        running: true
        interval: 60
        repeat: true
        onTriggered: {
            switch (test.step) {
            case 0:
                test.sample(0)
                work.focusRows()
                break
            case 1:
                test.table = test.find(work, item => item instanceof ListView && item.count === 50)
                test.inspector = test.find(work, item => item instanceof Local.WorkInspector)
                if (!test.table?.activeFocus || !test.inspector) return test.fail("focus")
                if (!test.checkReadings()) return test.fail("refreshed task readings")
                events.mouseWheel(test.table, 80, 75, 0, 0, 0, -720, 0)
                break
            case 2:
                if (test.table.moving) return
                if (model.followSelection || test.inView(test.table, 1)) return test.fail("wheel")
                test.sample(1)
                break
            case 3:
                if (!test.listHeight) {
                    test.listHeight = test.table.height
                    if (test.inView(test.table, 1) || !test.checkDetached()) return test.fail("detached selection")
                    return // Delay the reply until the loading state has been drawn.
                }
                if (test.table.height !== test.listHeight || test.inspector.detail || test.inspector.actionable)
                    return test.fail("pending selection")
                model.change({mode:"apps", selected:"100:8"})
                test.sample(42)
                break
            case 4:
                if (!test.inView(test.table, 42)) return test.fail("live sort")
                test.press(Qt.Key_Return)
                if (model.visited !== 100) return test.fail("visit")
                test.sample(-1, {selectedParent:"app:editor"})
                break
            case 5:
                if (model.query.expanded !== "app:editor" || test.inspector.actionable) return test.fail("regroup")
                test.sample(-1, {selectedOffset:50})
                test.press(Qt.Key_Down)
                if (model.query.selected !== "100:8") return test.fail("arrow before page follow")
                break
            case 6:
                if (model.query.offset !== 50 || model.query.selected !== "100:8") return test.fail("new page")
                test.sample(49, {count:150})
                break
            case 7:
                if (test.inspector.reservedHeight) return
                if (!test.inView(test.table, 49)) return test.fail("last row")
                test.listHeight = test.table.height
                test.listTop = test.table.contentY
                test.press(Qt.Key_Down)
                if (model.query.offset !== 100 || model.query.selected) return test.fail("page turn")
                break
            case 8:
                if (test.table.height !== test.listHeight || test.table.contentY !== test.listTop)
                    return test.fail("pending page")
                // The last page disappeared while the request was in flight.
                model.query = Object.assign({}, model.query, {offset:50})
                model.publish({rows:model.tasks.rows, offset:50, count:100})
                break
            case 9: {
                if (model.query.selected || work.selection !== -1) return test.fail("replacement row")
                const tabs = test.find(work, item => item.objectName === "task-modes")
                tabs.forceActiveFocus()
                test.press(Qt.Key_Right)
                test.press(Qt.Key_Right)
                test.press(Qt.Key_Return)
                if (!tabs.activeFocus || model.query.mode !== "services") return test.fail("task tab focus")
                work.width = 460
                model.publish({services:{rows:Array.from({length:31}, (_, i) => test.task(100 + i))}})
                work.focusRows()
                break
            }
            case 10:
                test.sources = test.find(work, item => item instanceof Local.TaskSources)
                if (!test.checkServiceReadings()) return test.fail("refreshed service readings")
                test.sources.focusFirst()
                work.focusSearch()
                model.publish({services:{rows:model.tasks.services.rows.slice().reverse()}})
                break
            case 11:
                if (test.sources.activeFocus) return test.fail("search lost focus")
                work.focusRows()
                break
            case 12: {
                const list = test.find(test.sources, item => item instanceof ListView)
                if (test.sources.currentKey !== "100:8" || !test.inView(list, 30)) return test.fail("service moved")
                if (list.count === 31) {
                    test.listTop = list.contentY
                    model.publish({services:{rows:[...model.tasks.services.rows, test.task(131)]}})
                    return
                }
                if (list.contentY !== test.listTop) return test.fail("service list grew")
                events.mouseWheel(list, 80, 75, 0, 0, 0, 480, 0)
                break
            }
            case 13: {
                const list = test.find(test.sources, item => item instanceof ListView)
                if (list.moving) return
                test.press(Qt.Key_Up)
                const at = test.sources.selectedIndex
                if (at <= 0 || at >= 31 || !test.inView(list, at) || test.inView(list, at + 1))
                    return test.fail("service edge")
                const key = test.sources.currentKey
                test.press(Qt.Key_Return)
                if (model.query.mode !== "processes" || model.query.selected !== key) return test.fail("service target")
                model.change({mode:"services", selected:""})
                model.publish({services:{rows:[test.task(100)]}})
                work.focusRows()
                break
            }
            case 14:
                test.sources = test.find(work, item => item instanceof Local.TaskSources)
                test.sources.focusFirst()
                model.publish({services:{rows:[Object.assign(test.task(100), {key:"100:9"})]}})
                test.press(Qt.Key_Return)
                if (model.query.mode !== "services" || test.sources.selection) return test.fail("reused PID")
                model.change({mode:"startup"})
                model.publish({startup:{entries:Array.from({length:48}, (_, i) =>
                    ({source:"xdg", name:i < 2 ? "B" : "Item " + i}))}})
                break
            case 15: {
                const list = test.find(test.sources, item => item instanceof ListView)
                if (list.count === 48) {
                    test.sources.focusFirst()
                    test.press(Qt.Key_End)
                    model.publish({startup:{entries:model.tasks.startup.entries.slice(0, 20)}})
                    return
                }
                if (!list.activeFocus || test.sources.selection || !test.inView(list, 19))
                    return test.fail("startup list shrank")
                const row = list.itemAtIndex(19)
                if (row.cpuText || row.memoryText || row.ioText)
                    return test.fail("startup formatted hidden counters")
                test.press(Qt.Key_Up)
                if (test.sources.selectedIndex !== 19) return test.fail("startup edge")
                test.sources.pick(1)
                model.publish({startup:{entries:[{source:"xdg", name:"A"}, ...model.tasks.startup.entries]}})
                if (test.sources.selectedIndex !== 2) return test.fail("startup order")
                work.focusSearch()
                model.change({search:"missing"})
                model.publish({startup:model.tasks.startup})
                test.press(Qt.Key_Down)
                if (test.sources.activeFocus || test.sources.rows.length) return test.fail("empty search")
                work.width = 920
                model.visited = 0
                work.refine({mode:"processes", search:"", selected:"100:8"})
                test.sample(0)
                work.focusRows()
                break
            }
            case 16:
                if (!test.checkBurst()) return test.fail("rapid selection")
                test.press(Qt.Key_Home)
                if (work.selection !== 0) return test.fail("selection after reply")
                model.change({sort:"memory"})
                test.press(Qt.Key_Down)
                test.press(Qt.Key_End)
                if (work.selection !== 0) return test.fail("stale sort")
                test.sample(0)
                break
            case 17:
                test.press(Qt.Key_End)
                for (let i = 0; i < 6; ++i) test.press(Qt.Key_Down)
                if (model.query.offset !== 50 || model.query.selected) return test.fail("pending arrows")
                model.publish({rows:Array.from({length:12}, (_, i) => test.task(200 + i)), offset:50, count:62})
                break
            case 18:
                if (model.query.selected !== "205:8" || work.selection !== 5) return test.fail("queued arrows")
                test.press(Qt.Key_Home)
                test.press(Qt.Key_Up)
                test.press(Qt.Key_Up)
                test.sample(0)
                break
            case 19:
                if (model.query.offset !== 0 || work.selection !== 48) return test.fail("reverse page")
                test.press(Qt.Key_End)
                test.press(Qt.Key_Down)
                work.focusSearch()
                test.sample(0)
                break
            case 20:
                if (model.query.selected || test.table.activeFocus) return test.fail("focus changed")
                work.refine({search:"Task"})
                test.press(Qt.Key_Return)
                model.publish({rows:[test.task(100), test.task(101)], count:2, offset:0})
                break
            case 21:
                if (model.query.selected !== "100:8") return test.fail("first search match")
                // The next refresh can reorder matches before the details arrive.
                test.sample(42)
                break
            case 22:
                if (work.selection !== 42 || test.inspector.detail?.key !== "100:8" || !test.inView(test.table, 42))
                    return test.fail("search result moved")
                // Key input can arrive after publication, before the queued reveal.
                test.sample(2)
                test.press(Qt.Key_Down)
                if (work.selection !== 3 || model.query.selected !== "104:8" || !test.inView(test.table, 3))
                    return test.fail("arrow during live sort")
                model.change({search:"", offset:10000, selected:"100:8"})
                test.sample(49, {count:10050})
                model.visited = 0
                test.press(Qt.Key_Return)
                if (model.visited || work.selection !== 49 || !test.inView(test.table, 49))
                    return test.fail("enter before reveal")
                test.sample(0, {count:10050})
                break
            case 23:
                events.mouseWheel(test.table, 80, 75, 0, 0, 0, -720, 0)
                break
            case 24:
                if (test.table.moving) return
                if (model.followSelection || test.inView(test.table, 0)) return test.fail("last page scroll")
                test.listTop = test.table.contentY
                test.sample(1, {count:10049})
                break
            case 25:
                if (test.table.count !== 49 || test.table.contentY !== test.listTop)
                    return test.fail("last page shrank")
                test.sample(2, {count:10050})
                break
            case 26: {
                if (test.table.count !== 50 || test.table.contentY !== test.listTop)
                    return test.fail("last page grew")
                const edge = test.table.firstFull
                test.press(Qt.Key_Down)
                const item = test.table.itemAtIndex(edge)
                if (work.selection !== edge || !test.inView(test.table, edge)
                    || !item.chosen || item.Accessible.name !== model.tasks.rows[edge].name)
                    return test.fail("last page selection")
                model.change({selected:"100:8"})
                test.sample(0, {count:10050})
                break
            }
            case 27:
                work.detachSelection()
                test.table.positionViewAtEnd()
                break
            case 28:
                if (test.table.firstFull < 25) return test.fail("missing scroll distance")
                test.sample(0, {count:10024})
                break
            case 29: {
                if (test.inView(test.table, 0) || !test.inView(test.table, 23))
                    return test.fail("whole viewport disappeared")
                test.press(Qt.Key_Return)
                if (model.visited) return test.fail("offscreen selection activated")
                C.Style.fontBaseSize = 16
                work.width = C.Style.space(580)
                work.refine({mode:"apps", sort:"io", selected:"100:8", expanded:"app:studio"})
                const rows = Array.from({length:20}, (_, i) => test.task(100 + i))
                rows[0] = {name:"Studio Video Editor Preview", key:"app:studio", group:true, members:2}
                rows[1] = Object.assign(test.task(100), {child:true, name:"Editor renderer"})
                rows[2].child = true
                model.publish({rows, count:rows.length, detail:rows[1]})
                break
            }
            case 30: {
                const disk = test.find(work, item => item.field === "io")
                const arrow = test.find(disk, item => item.text === "↓")
                const bar = test.find(test.table, item => item instanceof Controls.ScrollBar)
                const child = test.find(test.table.itemAtIndex(1), item => item.text === "Editor renderer")
                if (!arrow || arrow.mapToItem(disk, 0, 0).x < 0 || !child || child.truncated
                    || !bar || bar.x + bar.width !== test.table.width) return test.fail("scaled task columns")
                console.log("NAV_PASS")
                Qt.quit()
                break
            }
            }
            ++test.step
        }
    }
}
