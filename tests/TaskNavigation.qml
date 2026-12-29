pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local
import "plugin/ui/Units.js" as Units
import "plugin/ui/Tone.js" as Tone

WindowTest {
    id: test
    marker: "NAV"
    includeHidden: true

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
        property string notice: ""
        function announce(key) { notice = key }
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

    property var table
    property var inspector
    property var sources
    property int listHeight: 0
    property real listTop: 0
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
    function pendingEnd(before, after, up = "") {
        // The last page changes size between asking for it and seeing it.
        work.refine({mode:"processes", selected:"100:8"})
        sample(49, {count:before})
        work.focusRows()
        press(Qt.Key_Down)
        press(Qt.Key_End)
        if (up === "before") press(Qt.Key_Up)
        model.publish({rows:Array.from({length:after - 50}, (_, i) => task(200 + i)), offset:50, count:after})
        // A key can arrive before the queued edge selection runs.
        if (up === "after") press(Qt.Key_Up)
    }
    function pendingLastPage(before, after, up = false) {
        work.refine({mode:"processes", selected:"100:8"})
        sample(0, {count:before})
        work.focusRows()
        events.keyClick(Qt.Key_End, Qt.ControlModifier, 0)
        if (up) press(Qt.Key_Up)
        // The running scan added or removed a whole page. Session adopts
        // the returned offset before publishing the result.
        const offset = Math.floor((after - 1) / 50) * 50
        model.query = Object.assign({}, model.query, {offset, lastPage:false})
        model.publish({rows:Array.from({length:after - offset}, (_, i) => task(200 + offset + i)),
                       offset, count:after})
    }
    function inView(list, index) {
        const row = list.itemAtIndex(index)
        return row && row.y >= list.contentY && row.y + row.height <= list.contentY + list.height
    }
    function spoken(row, i, value) {
        const field = ["cpu", "memory", "io"][i]
        if (value === "—") return words.t("noReading")
        if (!row[field + "Partial"]) return value
        const n = row[field + "Measured"]
        return n ? words.t("work.partialMeasured").arg(value).arg(n).arg(row.members)
            : words.t("work.partialTotal").arg(value)
    }
    function checkReadings() {
        // The same delegate can receive fresh counters and a different task
        // without a change to the list length. Unknown and zero must differ.
        const rows = model.tasks.rows.slice()
        for (const row of [Object.assign(task(102), {cpu:null, memory:0, io:null}),
                           Object.assign(task(102), {cpu:0, memory:null, io:.2}),
                           Object.assign(task(102), {cpu:0, memory:0, io:0}),
                           Object.assign(task(102), {cpu:0, memory:0, io:0, group:true, members:2,
                                                     cpuPartial:true, ioPartial:true}),
                           Object.assign(task(102), {cpu:0, memory:4096, io:0, group:true, members:5,
                                                     cpuPartial:true, cpuMeasured:1, memoryPartial:true,
                                                     memoryMeasured:3, ioPartial:true, ioMeasured:4}),
                           Object.assign(task(102), {cpu:0, memory:0, io:0, group:true, members:2}),
                           Object.assign(task(819), {cpu:0.25, memory:3 * 1024 ** 3, io:1300})]) {
            rows[1] = row
            model.publish(Object.assign({}, model.tasks, {rows:rows.slice()}))
            const item = table.itemAtIndex(1)
            const readings = [Units.pretty(row.cpu, "%"), Units.memory(row.memory), Units.friendly(row.io, "B/s")]
            if (!item || item.Accessible.name !== row.name
                || (!row.group && !item.Accessible.description.includes(words.t("work.pid") + " " + row.pid))
                || !readings.every((value, i) => {
                    const partial = [row.cpuPartial, row.memoryPartial, row.ioPartial][i]
                    const label = words.t(["usage.cpu", "usage.memory", "usage.io"][i])
                    return item.Accessible.description.includes(label + " " + spoken(row, i, value))
                        && find(item, child => child.text === (partial ? value + "*" : value))
                })) return false
        }
        sample(0)
        return true
    }
    function checkServiceContrast(light) {
        C.Color.menu.background = light ? "#ffffff" : "#2f2f2f"
        C.Color.menu.text = light ? "#707070" : "#a0a0a0"
        const heading = find(sources, item => item.objectName === "service-heading-2")
        heading.forceActiveFocus()
        let bar = heading.parent
        while (bar && !(bar instanceof Rectangle)) bar = bar.parent
        const face = Qt.tint(Qt.tint(C.Color.menu.background, bar.color), heading.color)
        if (!heading.activeFocus || ![heading.label, heading.ascending ? "↑" : "↓"].every(text => {
            const label = find(heading, item => item.visible && item.text === text)
            return label && Tone.contrast(label.color, face) >= 4.5
        })) return false
        sources.focusFirst()
        const row = find(sources, item => item instanceof ListView).itemAtIndex(0)
        const unit = find(row, item => item.text === row.record.unit)
        return row.selected && unit && Tone.contrast(unit.color, Qt.tint(C.Color.menu.background, row.color)) >= 4.5
    }
    function checkServiceReadings(large = false) {
        const list = find(sources, item => item instanceof ListView)
        const rows = model.tasks.services.rows
        if (!large && list.itemAtIndex(0).height > C.Style.space(56)) return false
        for (const row of [Object.assign(task(100), {cpu:null, memory:null, io:null}),
                           Object.assign(task(100), {cpu:1, memory:4096, io:null}),
                           Object.assign(task(100), {cpu:0, memory:0, io:0}),
                           Object.assign(task(800), {cpu:100, memory:3.5 * 1024 ** 3, io:91300000, members:2}),
                           Object.assign(task(800), {cpu:100, memory:3.5 * 1024 ** 3, io:91300000, members:4,
                                                     cpuPartial:true, cpuMeasured:3, memoryPartial:true,
                                                     memoryMeasured:2, ioPartial:true, ioMeasured:1})]) {
            model.publish({services:{rows:[row, ...rows.slice(1)], partial:!!row.cpuPartial}})
            const item = list.itemAtIndex(0)
            const count = row.members === 1 ? words.t("work.oneProcess")
                : words.t("work.processCount").arg(Units.number(row.members, 0))
            const readings = [Units.pretty(row.cpu, "%", row.cpu >= 100 ? 0 : 1),
                Units.memory(row.memory), Units.friendly(row.io, "B/s")]
            if (!item || item.target !== sources.rowKey(row) || !item.Accessible.name.startsWith([row.name, row.unit, count].join(", "))
                || item.Accessible.description !== words.t(row.io == null ? "sources.inspectProcess" : "sources.inspectDisk")
                || sources.note().includes(words.t("sources.measured")) !== !!row.cpuPartial
                || !readings.every((value, i) => {
                    const cell = find(item, child => child.visible && child.objectName === "service-value-" + i)
                    const header = find(sources, child => child.objectName === "service-heading-" + i)
                    const partial = [row.cpuPartial, row.memoryPartial, row.ioPartial][i]
                    const coverage = find(item, child => child.visible && child.objectName === "service-coverage-" + i)
                    const label = words.t(["usage.cpu", "usage.memory", "usage.io"][i])
                    return item.Accessible.name.includes(label + " " + spoken(row, i, value))
                        && (!partial || coverage?.text === (3 - i) + "/4")
                        && cell?.text === (partial ? value + "*" : value) && !cell.truncated
                        && header && Math.abs(header.mapToItem(work, header.width, 0).x
                            - cell.mapToItem(work, cell.width, 0).x) <= 1
                })) return false
        }
        model.publish({services:{rows}})
        return true
    }
    function checkPausedServices() {
        const first = Object.assign(task(100), {cpu:null, io:null})
        model.publish({firstSample:true, services:{rows:[first], partial:true}})
        if (sources.note() !== words.t("work.firstRates")) return false
        model.paused = true
        if (sources.note() !== words.t("work.resumeRates")) return false
        for (const [field, hint] of [["cpu", "sources.servicesInfo"], ["name", "sources.servicesInfo"],
                ["memory", "sources.inspectMemory"], ["io", "sources.inspectDisk"]]) {
            model.change({serviceSort:field})
            const metric = field === "name" ? "cpu" : field
            const missing = Object.assign(task(100), {members:3})
            missing[metric] = null
            model.publish({services:{rows:[missing], partial:true}})
            if (sources.note() !== words.t("sources.servicesPartial")) return false
            if (sources.serviceHint !== words.t("sources.inspectProcess")) return false
            const idle = Object.assign(task(101), {members:3})
            idle[metric] = 0
            model.publish({services:{rows:[missing, idle], partial:true}})
            sources.focusFirst()
            if (sources.serviceHint !== words.t("sources.inspectProcess")) return false
            press(Qt.Key_Down)
            if (sources.serviceHint !== words.t(hint)) return false
        }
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
                model.change({serviceSort:"io"})
                model.publish({services:{rows:Array.from({length:31}, (_, i) => test.task(100 + i))}})
                work.focusRows()
                break
            }
            case 10:
                test.sources = test.find(work, item => item instanceof Local.TaskSources)
                if (model.query.serviceSort === "io") {
                    if (!test.checkServiceReadings()) return test.fail("refreshed service readings")
                    const header = test.find(test.sources, item => item.field === "memory")
                    header.forceActiveFocus()
                    test.press(Qt.Key_Return)
                    test.press(Qt.Key_Down)
                    if (!work.firstRequest || test.sources.currentKey) return test.fail("pending service order")
                    work.focusSearch()
                    if (work.firstRequest) return test.fail("pending sort focus")
                    header.forceActiveFocus()
                    test.press(Qt.Key_Down)
                    model.publish({services:{rows:model.tasks.services.rows}})
                    return
                }
                if (test.sources.currentKey !== "100:8" || !test.sources.activeFocus
                        || test.sources.serviceHint !== words.t("sources.inspectMemory"))
                    return test.fail("sorted Down")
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
                const reordered = test.sources.rows.slice()
                reordered.push(reordered.splice(at, 1)[0])
                test.press(Qt.Key_Return)
                if (model.query.mode !== "processes" || model.query.selected !== key) return test.fail("service target")
                // Another scan moved this unit to the end of the list.
                model.publish({rows:[reordered[31]], count:1, offset:0})
                if (!work.back()) return test.fail("return to reordered services")
                model.publish({services:{rows:reordered}})
                break
            }
            case 14: {
                test.sources = test.find(work, item => item instanceof Local.TaskSources)
                const list = test.find(test.sources, item => item instanceof ListView)
                if (!test.sources.activeFocus || test.sources.selectedIndex !== 31 || !test.inView(list, 31))
                    return test.fail("show reordered service on return")
                // Back can also precede the process reply. Don't transfer
                // selection to another unit if this one has disappeared.
                test.press(Qt.Key_Return)
                if (!work.back() || model.query.mode !== "services") return test.fail("back during jump")
                model.publish({services:{rows:[Object.assign(test.task(100), {unit:"new.service"})]}})
                break
            }
            case 15: {
                test.sources = test.find(work, item => item instanceof Local.TaskSources)
                if (!test.sources.activeFocus || test.sources.selection) return test.fail("service gone on return")
                const outline = test.find(test.sources, item => item.objectName === "sourceFocus")
                if (!outline?.visible) return test.fail("lost list focus indicator")
                test.press(Qt.Key_Down)
                if (outline.visible || test.sources.currentKey !== "100:8") return test.fail("choose new service")
                // The same live process moves to a new unit during a click.
                // Neither the pending click nor the keyboard selection belongs there.
                const list = test.find(test.sources, item => item instanceof ListView)
                const item = list.itemAtIndex(0)
                const x = item.width / 2, y = item.height / 2
                events.mousePress(item, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                const other = Object.assign(test.task(100), {unit:"other.service", serviceId:"a"})
                model.publish({services:{rows:[other]}})
                events.mouseRelease(item, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                if (model.query.mode !== "services") return test.fail("click changed service")
                if (test.sources.selection || test.sources.currentKey) return test.fail("highlight changed service")
                test.sources.focusFirst()
                // Different managers can run identically named units.
                events.mousePress(item, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                const duplicate = Object.assign({}, other, {serviceId:"b"})
                model.publish({services:{rows:[duplicate]}})
                events.mouseRelease(item, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                if (model.query.mode !== "services" || test.sources.selection) return test.fail("changed manager")
                test.sources.focusFirst()
                model.publish({services:{rows:[Object.assign({}, duplicate, {key:"100:9"})]}})
                test.press(Qt.Key_Return)
                if (model.query.mode !== "services" || test.sources.selection) return test.fail("reused PID")
                model.change({mode:"startup"})
                model.publish({startup:{entries:Array.from({length:48}, (_, i) =>
                    ({source:"xdg", name:i < 2 ? "B" : "Item " + i}))}})
                break
            }
            case 16: {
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
                const inventory = model.tasks.startup
                model.change({search:"missing"})
                if (test.sources.rows.length) return test.fail("stale startup matches")
                model.publish({startup:{entries:[]}})
                test.press(Qt.Key_Down)
                if (test.sources.activeFocus || test.sources.rows.length || list.count
                    || !test.find(list.headerItem, item => item.visible && item.text === words.t("work.empty")))
                    return test.fail("empty search")
                work.refine({search:""})
                model.publish({startup:inventory})
                test.press(Qt.Key_Down)
                if (!test.sources.activeFocus || list.count !== 21 || test.sources.selectedIndex !== 0)
                    return test.fail("restored startup results")
                work.width = 920
                model.visited = 0
                work.refine({mode:"processes", search:"", selected:"100:8"})
                test.sample(0)
                work.focusRows()
                break
            }
            case 17:
                if (!test.checkBurst()) return test.fail("rapid selection")
                test.press(Qt.Key_Home)
                if (work.selection !== 0) return test.fail("selection after reply")
                model.change({sort:"memory"})
                test.press(Qt.Key_Down)
                test.press(Qt.Key_End)
                if (work.selection !== 0) return test.fail("stale sort")
                test.sample(0)
                break
            case 18:
                test.press(Qt.Key_End)
                for (let i = 0; i < 6; ++i) test.press(Qt.Key_Down)
                if (model.query.offset !== 50 || model.query.selected) return test.fail("pending arrows")
                model.publish({rows:Array.from({length:12}, (_, i) => test.task(200 + i)), offset:50, count:62})
                break
            case 19:
                if (model.query.selected !== "205:8" || work.selection !== 5) return test.fail("queued arrows")
                test.press(Qt.Key_Home)
                test.press(Qt.Key_Up)
                test.press(Qt.Key_Up)
                test.sample(0)
                break
            case 20:
                if (model.query.offset !== 0 || work.selection !== 48) return test.fail("reverse page")
                test.press(Qt.Key_End)
                test.press(Qt.Key_Down)
                work.focusSearch()
                test.sample(0)
                break
            case 21:
                if (model.query.selected || test.table.activeFocus) return test.fail("focus changed")
                work.refine({search:"Task"})
                test.press(Qt.Key_Return)
                model.publish({rows:[test.task(100), test.task(101)], count:2, offset:0})
                break
            case 22:
                if (model.query.selected !== "100:8") return test.fail("first search match")
                // The next refresh can reorder matches before the details arrive.
                test.sample(42)
                break
            case 23:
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
            case 24:
                events.mouseWheel(test.table, 80, 75, 0, 0, 0, -720, 0)
                break
            case 25:
                if (test.table.moving) return
                if (model.followSelection || test.inView(test.table, 0)) return test.fail("last page scroll")
                test.listTop = test.table.contentY
                test.sample(1, {count:10049})
                break
            case 26:
                if (test.table.count !== 49 || test.table.contentY !== test.listTop)
                    return test.fail("last page shrank")
                test.sample(2, {count:10050})
                break
            case 27: {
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
            case 28:
                work.detachSelection()
                test.table.positionViewAtEnd()
                break
            case 29:
                if (test.table.firstFull < 25) return test.fail("missing scroll distance")
                test.sample(0, {count:10024})
                break
            case 30: {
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
            case 31: {
                const disk = test.find(work, item => item.field === "io")
                const arrow = test.find(disk, item => item.text === "↓")
                const bar = test.find(test.table, item => item instanceof Controls.ScrollBar)
                const child = test.find(test.table.itemAtIndex(1), item => item.text === "Editor renderer")
                if (!arrow || arrow.mapToItem(disk, 0, 0).x < 0 || !child || child.truncated
                    || !bar || bar.x + bar.width !== test.table.width) return test.fail("scaled task columns")
                work.refine({mode:"processes"})
                model.publish({rows:[test.task(100)], count:1, incomplete:true})
                break
            }
            case 32: {
                if (!test.find(work, item => item.visible && item.text === words.t("work.incomplete")))
                    return test.fail("partial task list")
                model.publish({rows:[], count:0, incomplete:true})
                if (!test.find(test.table, item => item.visible && item.text === words.t("work.incomplete")))
                    return test.fail("unavailable task list")
                work.changeMode("apps")
                model.publish({rows:[test.task(100)], count:1, groupingIncomplete:true})
                if (!test.find(work, item => item.visible && item.text === words.t("work.groupingIncomplete")))
                    return test.fail("unknown app membership")
                model.publish({rows:[], count:0, groupingIncomplete:true})
                if (!test.find(test.table, item => item.visible && item.text === words.t("work.groupingIncomplete")))
                    return test.fail("unavailable app search")
                model.publish({rows:[], count:0})
                if (!test.find(test.table, item => item.visible && item.text === words.t("work.empty")))
                    return test.fail("app coverage did not recover")
                work.changeMode("services")
                model.publish({services:{rows:[], total:0, partial:true, incomplete:true}})
                break
            }
            case 33: {
                const services = test.find(work, item => item instanceof Local.TaskSources)
                if (!test.find(services, item => item.visible && item.text === words.t("sources.unavailable")))
                    return test.fail("unavailable service list")
                const row = Object.assign(test.task(100), {ioPartial:true})
                model.publish({services:{rows:[row], total:1, partial:true, incomplete:true}})
                if (!services.note().includes(words.t("sources.incomplete"))
                        || !services.note().includes(words.t("sources.measured"))) return test.fail("mixed coverage")
                model.publish({services:{rows:[test.task(100)], total:1}})
                if (services.note()) return test.fail("stale coverage")
                work.refine({mode:"processes", selected:"100:8"})
                const selected = Object.assign(test.task(100), {relations:{children:[test.task(101),test.task(102)]}})
                model.publish({rows:[selected], count:1, detail:selected})
                break
            }
            case 34: {
                const link = test.find(work, item => item instanceof Local.JumpRow && item.target === "101:8")
                if (!link?.actionable) return test.fail("missing child link")
                link.forceActiveFocus()
                const selected = Object.assign(test.task(100), {relations:{children:[test.task(103),test.task(102)]}})
                model.publish({rows:[selected], count:1, detail:selected})
                test.press(Qt.Key_Return)
                if (model.query.selected !== "100:8" || model.visited) return test.fail("followed replacement child")
                break
            }
            case 35: {
                if (model.notice !== "relations.changed" || !test.inspector.activeFocus)
                    return test.fail("missing child feedback")
                const child = test.find(work, item => item instanceof Local.JumpRow && item.target === "102:8")
                child.forceActiveFocus()
                model.notice = ""
                const selected = Object.assign(test.task(100), {relations:{children:[test.task(102),test.task(103)]}})
                model.publish({rows:[selected], count:1, detail:selected})
                break
            }
            case 36: {
                const child = test.find(work, item => item instanceof Local.JumpRow && item.target === "102:8")
                if (!child.activeFocus || model.notice) return test.fail("reordered child lost focus")
                const selected = Object.assign(test.task(100), {relations:{children:[test.task(102)]}})
                model.publish({rows:[selected], count:1, detail:selected})
                break
            }
            case 37: {
                const child = test.find(work, item => item instanceof Local.JumpRow && item.target === "102:8")
                if (!child?.activeFocus || model.notice) return test.fail("fewer children lost focus")
                const selected = Object.assign(test.task(100), {relations:{children:[test.task(102),test.task(103)]}})
                model.publish({rows:[selected], count:1, detail:selected})
                break
            }
            case 38: {
                const child = test.find(work, item => item instanceof Local.JumpRow && item.target === "102:8")
                if (!child?.activeFocus || model.notice) return test.fail("more children lost focus")
                test.press(Qt.Key_Return)
                if (model.query.selected !== "102:8" || model.notice) return test.fail("reordered child jump")
                work.height = C.Style.space(340)
                const children = Array.from({length:8}, (_, i) => test.task(103 + i))
                const selected = Object.assign(test.task(102), {relations:{children}})
                model.publish({rows:[selected], count:1, detail:selected})
                test.find(work, item => item instanceof Local.TaskRelations).expanded = true
                break
            }
            case 39: {
                const child = test.find(work, item => item instanceof Local.JumpRow && item.target === "110:8")
                if (!child?.actionable) return test.fail("expanded child")
                child.forceActiveFocus()
                break
            }
            case 40:
                if (!test.inspector.contentY) return test.fail("reveal focused child")
                events.mouseWheel(test.inspector, 50, 20, 0, 0, 0, 1920, 0)
                break
            case 41: {
                if (test.inspector.moving) return
                const child = test.find(work, item => item instanceof Local.JumpRow && item.target === "110:8")
                if (child.mapToItem(test.inspector, 0, 0).y < test.inspector.height)
                    return test.fail("child still in view")
                test.press(Qt.Key_Return)
                if (model.query.selected !== "102:8") return test.fail("jumped to a hidden child")
                work.width = 920
                work.height = 484
                test.pendingEnd(100, 62)
                break
            }
            case 42:
                if (model.query.selected !== "211:8") return test.fail("end of shorter page")
                test.pendingEnd(62, 100)
                break
            case 43:
                if (model.query.selected !== "249:8") return test.fail("end of longer page")
                test.pendingEnd(100, 62, "before")
                break
            case 44:
                if (model.query.selected !== "210:8") return test.fail("up while loading shorter page")
                test.pendingEnd(100, 62, "after")
                break
            case 45: {
                if (model.query.selected !== "210:8" || model.query.offset !== 50)
                    return test.fail("up after shorter page")
                work.refine({mode:"processes"})
                test.sample(-1, {count:150})
                const button = name => test.find(work, item => item instanceof Local.Press
                    && item.Accessible.name === words.t("work." + name))
                const next = button("next"), previous = button("previous")
                test.click(next)
                test.click(next)
                if (model.query.offset !== 100 || next.enabled || !previous.enabled || model.query.selected)
                    return test.fail("repeated next")
                test.click(previous)
                if (model.query.offset !== 50 || !next.enabled) return test.fail("previous while loading")
                test.press(Qt.Key_Down)
                test.press(Qt.Key_Return)
                test.press(Qt.Key_Delete)
                if (model.query.selected || test.inspector.pending || model.visited)
                    return test.fail("activated old page")
                model.publish({rows:Array.from({length:50}, (_, i) => test.task(200 + i)), offset:50, count:150})
                break
            }
            case 46: {
                if (model.query.selected !== "200:8") return test.fail("down while paging by mouse")
                const group = {name:"Editor", group:true, key:"app:editor", members:1}
                work.refine({mode:"apps", expanded:group.key, selected:group.key})
                model.publish({rows:[group, Object.assign(test.task(100), {child:true})], offset:0, count:2})
                break
            }
            case 47: {
                test.press(Qt.Key_Down)
                if (model.query.selected !== "100:8" || !work.choosingRow) return test.fail("select child")
                test.press(Qt.Key_Left)
                if (model.query.selected !== "app:editor" || work.selection !== 0)
                    return test.fail("left while selecting child")
                // The same sequence on a continuation page has no inline group row.
                const parent = model.tasks.rows[0]
                model.change({offset:50, selected:""})
                model.publish({rows:[model.tasks.rows[1]], count:51, offset:50, parent, parentOffset:0})
                test.press(Qt.Key_Down)
                test.press(Qt.Key_Left)
                if (model.query.offset || model.query.selected !== parent.key)
                    return test.fail("left to previous page while selecting child")
                const other = {name:"Music", group:true, key:"app:music", members:2}
                model.publish({rows:[parent, other], count:2, offset:0})
                break
            }
            case 48:
                test.press(Qt.Key_Down)
                test.press(Qt.Key_Right)
                if (model.query.expanded !== "app:music" || model.query.selected !== "app:music")
                    return test.fail("expand during selection")
                work.refine({mode:"processes", search:"", selected:"100:8"})
                test.sample(0)
                break
            case 49: {
                const field = test.find(work, item => item.filterHint)
                test.press(Qt.Key_Delete)
                if (!test.inspector.confirming) return test.fail("missing confirmation")
                field.forceActiveFocus()
                for (const key of [Qt.Key_7, Qt.Key_3, Qt.Key_1]) test.press(key)
                if (test.inspector.confirming || !field.activeFocus || model.query.search !== "731")
                    return test.fail("typing after confirmation")
                work.refine({search:"Task", selected:"100:8"})
                test.sample(0)
                work.focusRows()
                break
            }
            case 50: {
                test.press(Qt.Key_Delete)
                if (!test.inspector.confirming) return test.fail("clear without confirmation")
                const clear = test.find(work, item => item instanceof Local.Press && item.text === "×")
                events.mouseClick(clear, clear.width / 2, clear.height / 2, Qt.LeftButton, 0, 0)
                if (model.query.search || test.inspector.confirming) return test.fail("clear during confirmation")
                test.press(Qt.Key_Down)
                if (model.query.selected) return test.fail("old matches after clear")
                model.publish({rows:[test.task(120), test.task(121)], count:2, offset:0})
                break
            }
            case 51:
                if (model.query.selected !== "120:8") return test.fail("down after clear")
                work.focusSearch()
                work.refine({search:"Task"})
                test.press(Qt.Key_Down)
                work.focusSearch()
                model.publish({rows:[test.task(150), test.task(151)], count:2, offset:0})
                break
            case 52: {
                const field = test.find(work, item => item.filterHint)
                if (model.query.selected || !field.activeFocus || field.selectedText !== "Task")
                    return test.fail("refocus during pending search")
                work.refine({search:"Task 1"})
                test.press(Qt.Key_Return)
                test.press(Qt.Key_Down)
                if (model.query.selected) return test.fail("old match during typing")
                model.publish({rows:[test.task(150), test.task(151)], count:2, offset:0})
                break
            }
            case 53:
                if (model.query.selected !== "151:8" || !test.table.activeFocus)
                    return test.fail("second search result")
                work.focusSearch()
                work.refine({limit:1, search:"Task"})
                test.press(Qt.Key_Down)
                test.press(Qt.Key_Down)
                model.publish({rows:[test.task(150)], count:2, offset:0})
                break
            case 54:
                if (model.query.selected || model.query.offset !== 1) return test.fail("second page of matches")
                model.publish({rows:[test.task(151)], count:2, offset:1})
                break
            case 55:
                if (model.query.selected !== "151:8" || !test.table.activeFocus) return test.fail("second page row")
                work.refine({mode:"services", search:"", limit:50})
                model.publish({services:{rows:[test.task(100), test.task(101)]}})
                break
            case 56: {
                test.sources = test.find(work, item => item instanceof Local.TaskSources)
                const header = test.find(test.sources, item => item.field === "io")
                header.forceActiveFocus()
                test.press(Qt.Key_Space)
                test.press(Qt.Key_Tab)
                const list = test.find(test.sources, item => item instanceof ListView)
                if (!list.activeFocus || test.sources.currentKey) return test.fail("tab from last heading")
                model.publish({services:{rows:[test.task(101), test.task(100)]}})
                break
            }
            case 57:
                if (test.sources.currentKey !== "101:8") return test.fail("tab waiting on service order")
                work.focusSearch()
                work.refine({search:"Task"})
                test.press(Qt.Key_Down)
                test.press(Qt.Key_Down)
                model.publish({services:{rows:[test.task(101), test.task(100)]}})
                break
            case 58:
                if (!test.sources.activeFocus || test.sources.currentKey !== "100:8")
                    return test.fail("second service match")
                test.pendingLastPage(100, 103)
                break
            case 59:
                if (model.query.selected !== "302:8") return test.fail("added final page")
                test.pendingLastPage(103, 87, true)
                break
            case 60:
                if (model.query.selected !== "285:8") return test.fail("removed final page")
                test.pendingLastPage(100, 101, true)
                break
            case 61:
                if (model.query.offset !== 50 || model.query.selected) return test.fail("up past new page")
                model.publish({rows:Array.from({length:50}, (_, i) => test.task(250 + i)), offset:50, count:101})
                break
            case 62:
                if (model.query.selected !== "299:8") return test.fail("up to previous last row")
                C.Style.spacingScaleWithFont = false
                C.Style.fontBaseSize = 22
                work.width = 416
                work.height = 300
                model.change({mode:"services", serviceSort:"io", selected:"", offset:0})
                model.publish({services:{rows:[test.task(100), test.task(101)]}})
                break
            case 63:
                test.sources = test.find(work, item => item instanceof Local.TaskSources)
                if (!test.checkServiceReadings(true)) return test.fail("large service readings")
                if (!test.checkServiceContrast(true) || !test.checkServiceContrast(false))
                    return test.fail("service heading or selection contrast")
                if (!test.checkPausedServices()) return test.fail("paused service hints")
                C.Style.fontBaseSize = 12
                model.publish({services:{partial:true, rows:[Object.assign(test.task(100), {
                    members:20000, cpuPartial:true, cpuMeasured:10999, memoryPartial:true, memoryMeasured:13890,
                    ioPartial:true, ioMeasured:19780
                })]}})
                break
            case 64: {
                const row = test.find(test.sources, item => item instanceof ListView).itemAtIndex(0)
                for (const i of [0, 1, 2]) {
                    const value = test.find(row, item => item.objectName === "service-value-" + i)
                    const fraction = test.find(row, item => item.objectName === "service-coverage-" + i)
                    const right = item => item.mapToItem(work, item.width, 0).x
                    if (!fraction || fraction.truncated || !fraction.text.endsWith("/20000")
                        || Math.abs(right(value) - right(fraction)) > 1)
                        return test.fail("clipped or shifted count " + i)
                }
                model.publish({services:{rows:[test.task(100)]}})
                break
            }
            case 65:
                if (test.find(test.sources, item => item.visible && item.objectName === "service-coverage-0"))
                    return test.fail("old service coverage")
                C.Style.fontBaseSize = 22
                model.paused = false
                model.change({mode:"processes", selected:"", offset:0, limit:50})
                model.publish({rows:Array.from({length:50}, (_, i) => Object.assign(test.task(300 + i),
                    {cpu:null, io:null})), count:80, offset:0, firstSample:true})
                break
            case 66:
            case 67: {
                const note = test.find(work, item => item.visible && item.objectName === "task-page-note")
                if (!note || note.truncated || !note.text
                    || note.Accessible.name !== words.t(model.paused ? "work.resumeRates" : "work.firstRates"))
                    return test.fail("first sample explanation")
                if (!model.paused) {
                    model.paused = true
                    break
                }
                model.publish({rows:model.tasks.rows.slice(0, 1), offset:0, count:1, firstSample:true})
                break
            }
            case 68: {
                const note = test.find(work, item => item.visible && item.objectName === "task-page-note")
                if (!note || note.truncated || note.text !== words.t("work.resumeRates"))
                    return test.fail("paused first sample without paging")
                events.mouseMove(test.table.itemAtIndex(0), 80, 10, 0, Qt.NoButton, Qt.NoModifier)
                break
            }
            case 69: {
                const tip = test.find(test.table.itemAtIndex(0), item => item instanceof Loader && item.item?.text)
                if (tip?.item.text !== words.t("work.resumeRates"))
                    return test.fail("first sample tooltip")
                model.change({mode:"apps"})
                model.publish({rows:[Object.assign(test.task(300), {group:true, members:4, cpuPartial:true,
                    cpuMeasured:3, memoryPartial:true, memoryMeasured:1, ioPartial:true, ioMeasured:2})],
                    offset:0, count:1})
                break
            }
            case 70: {
                const tip = test.find(test.table.itemAtIndex(0), item => item instanceof Loader && item.item?.text)
                if (!tip?.item.text.includes("CPU 3/4 · RAM 1/4 · Disk 2/4"))
                    return test.fail("mixed counts on hover")
                if (test.find(work, item => item.visible && item.objectName === "task-page-note"))
                    return test.fail("stale first sample explanation")
                test.pass()
                break
            }
            }
            ++test.step
        }
    }
}
