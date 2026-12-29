pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local
import "plugin/ui/Units.js" as Units
import "plugin/ui/Tone.js" as Tone

// Replay invented task replies at known boot times. The private shell also
// replaces the sampler and refuses all process actions.
WindowTest {
    id: test
    marker: "ACTIVITY"
    FloatingWindow {
        visible: true
        implicitWidth: 960
        implicitHeight: 640
        Local.Desk {
            id: desk
            width: 960
            height: 640
            strings: words
            firstPage: "tasks"
            standalone: true
        }
    }
    readonly property var s: desk.session
    property var panel
    property var table
    property var inspector
    property int heightBefore: 0
    function named(name) { return find(panel, item => item.objectName === "task-" + name) }
    function publish(at, extra = {}, restart = false) {
        const detail = Object.assign({key:"731:77", uid:1000, pid:731, user:"pilot", name:"Renderer",
            visible:true, cpu:4, io:5000000, read:4000000, write:1000000, memory:1 << 26,
            facts:[["State","S",""],["Age",500,"s"],["Threads",4,""],["User ID",1000,""],
                   ["Cgroup memory",1<<29,"B"],["Memory limit",1<<30,"B"]]}, extra)
        const rows = Array.from({length:50}, (_, i) => i === 0 ? detail :
            {key:(800+i)+":77", name:"Helper", pid:800+i, cpu:0, memory:2000, io:0})
        s.publishTasks({count:70, rows, offset:0, detail}, at, restart)
    }
    function compare(cpu, memory, io) {
        return named("peak-cpu").text === Units.pretty(cpu, "%")
            && named("peak-memory").text === Units.memory(memory)
            && named("peak-io").text === Units.friendly(io, "B/s")
    }
    function partialAtCursor() {
        if (panel.probe?.at !== 178 || named("disk-split")) return false
        const note = find(inspector, item => item.objectName === "task-coverage")
        if (!note || !note.text.includes(panel.stamp) || !note.text.includes("CPU 3/4 · RAM 1/4 · Disk 2/4"))
            return false
        for (const [field, amount, measured] of [["cpu", "98.0%", 3], ["memory", "2 GiB", 1], ["io", "1.0 GB/s", 2]]) {
            const metric = find(panel, item => item.field === field)
            if (named("peak-" + field).text !== amount + "*" || panel.probe.values[field] !== null
                || !metric.Accessible.name.includes(words.t("work.partialMeasured").arg(amount).arg(measured).arg(4)))
                return false
        }
        return true
    }
    Timer {
        interval: 85
        running: true
        repeat: true
        onTriggered: {
            const s = test.s
            if (s.failed) return test.fail("sampler")
            if (!s.ready || s.waiting || !s.tasks) return
            const panel = test.panel
            switch (test.step) {
            case 0:
                s.intervalMs = 60000
                s.query = Object.assign({}, s.query, {mode:"processes", selected:"731:77"})
                test.publish(100, {cpu:null, io:null, read:null, write:null, memory:1 << 28})
                break
            case 1: {
                test.panel = test.find(desk, item => item.objectName === "task-activity")
                test.inspector = test.find(desk, item => item instanceof Local.WorkInspector)
                test.table = test.find(desk, item => item instanceof ListView && item.count === 50)
                if (!test.panel || !test.inspector || !test.table || test.panel.ready
                    || !test.compare(null, null, null) || test.named("disk-split")) return test.fail("baseline")
                const cpu = test.find(test.panel, item => item.field === "cpu")
                if (!cpu.Accessible.name.includes(words.t("noReading"))) return test.fail("spoken missing CPU")
                test.heightBefore = test.table.height
                test.publish(102, {cpu:82, io:0, read:0, write:0})
                test.publish(104, {cpu:2, io:98000000, read:5000000, write:93000000, memory:1 << 27})
                test.publish(106)
                break
            }
            case 2:
                if (panel.series.length !== 4 || !test.compare(82, 1 << 28, 98000000))
                    return test.fail("independent peaks")
                if (test.table.height !== test.heightBefore) return test.fail("table jumped after baseline")
                if (!test.named("disk-split").text.includes(Units.friendly(4000000, "B/s")))
                    return test.fail("current split")
                test.click(test.named("peak-io"))
                break
            case 3: {
                if (panel.pinned?.at !== 104 || !test.compare(2, 1 << 27, 98000000)
                    || !test.named("disk-split").text.includes(Units.friendly(93000000, "B/s"))
                    || test.named("current-cpu").text !== Units.pretty(4, "%")) return test.fail("disk peak")
                const disk = test.find(panel, item => item.field === "io")
                const spoken = () => disk.Accessible.description
                if (!["CPU 2.0%", "128 MiB", "Read 5.0 MB/s", "Write 93.0 MB/s"].every(t => spoken().includes(t)))
                    return test.fail("spoken comparison")
                const serial = s.serial
                test.key(Qt.Key_Left)
                if (panel.probe?.at !== 102 || !test.compare(82, 1 << 26, 0) || serial !== s.serial)
                    return test.fail("keyboard comparison")
                if (!spoken().includes("CPU 82.0%") || !spoken().includes("Write 0 B/s"))
                    return test.fail("spoken comparison did not follow the pin")
                test.publish(108, {cpu:90})
                test.publish(undefined, {cpu:90})
                break
            }
            case 4:
                if (panel.pinned?.at !== 102 || panel.series.length !== 5
                    || test.named("current-cpu").text !== Units.pretty(90, "%")) return test.fail("live pin")
                test.key(Qt.Key_Escape)
                if (panel.probe || desk.page !== "tasks" || !test.compare(90, 1 << 28, 98000000))
                    return test.fail("release")
                test.key(Qt.Key_Return)
                if (panel.pinned?.at !== 104) return test.fail("keyboard peak")
                test.key(Qt.Key_Home)
                if (panel.probe?.at !== 100 || !test.compare(null, 1 << 28, null) || test.named("disk-split"))
                    return test.fail("unmeasured point")
                test.publish(162, {cpu:1, io:0, read:0, write:0})
                break
            case 5:
                if (panel.pinned || panel.series.length !== 5 || !test.compare(90, 1 << 27, 98000000))
                    return test.fail("expired pin")
                panel.step(1)
                const last = panel.series[panel.series.length - 1]
                s.span = 30
                if (panel.ready || panel.series.length !== 1 || panel.pinned) return test.fail("shorter graph")
                // A release can arrive after the range shrinks to the
                // last point. It must not leave a hidden comparison.
                test.find(panel, item => item.field === "memory").select(last)
                if (panel.pinned) return test.fail("pin on a single reading")
                s.span = 300
                if (panel.series.length !== 6 || panel.probe) return test.fail("longer graph")
                test.publish(165, {uid:1001})
                if (panel.series.length !== 1) return test.fail("different user")
                test.publish(167, {uid:1001, name:"Other"})
                if (panel.series.length !== 1) return test.fail("different name")
                s.query = Object.assign({}, s.query, {selected:"731:88"})
                test.publish(170, {uid:1001, name:"Other",key:"731:88"})
                if (panel.series.length !== 1) return test.fail("reused pid")
                s.query = Object.assign({}, s.query, {selected:"731:77"})
                test.publish(173)
                test.publish(175, {}, true)
                if (panel.series.length !== 1) return test.fail("restart")
                test.publish(177, {cpu:0, io:null, read:null, write:null})
                desk.width = 462
                desk.height = 424
                break
            case 6:
                if (test.table.height < 2 * test.table.itemAtIndex(0).height || test.named("disk-split")
                    || test.named("current-io").text !== "—" || test.named("current-cpu").text !== Units.pretty(0, "%"))
                    return test.fail("compact")
                test.click(test.named("peak-cpu"))
                break
            case 7:
                if (panel.pinned?.at !== 175 || !test.named("disk-split")) return test.fail("compact peak")
                test.inspector.forceActiveFocus()
                if (panel.probe) return test.fail("left chart")
                test.publish(178, {group:true, members:4, cpu:98, io:1e9, memory:2 ** 31, read:null, write:null,
                    cpuPartial:true, cpuMeasured:3, memoryPartial:true, memoryMeasured:1, ioPartial:true, ioMeasured:2})
                if (!test.compare(4, 1 << 26, 5000000) || !test.named("current-cpu").text.endsWith("*"))
                    return test.fail("partial peak")
                for (const name of ["cpu", "memory", "io"]) {
                    if (!test.named("current-" + name).text.endsWith("*")) return test.fail("unmarked " + name)
                }
                panel.step(1)
                if (!test.partialAtCursor()) return test.fail("inspecting a subtotal")
                test.publish(179, {group:true, members:5})
                if (!test.partialAtCursor()) return test.fail("subtotal changed with new membership")
                panel.pinned = null
                if (test.find(test.inspector, item => item.objectName === "task-coverage"))
                    return test.fail("stale coverage note")
                if (!test.compare(4, 1 << 26, 5000000)) return test.fail("partial used as peak")
                test.publish(480)
                if (panel.series.length !== 1) return test.fail("cutoff")
                s.publishTasks({count:0, rows:[], offset:0}, 482, false)
                if (panel.visible || s.tasks.activity) return test.fail("missing selection")
                test.publish(484)
                if (panel.series.length !== 1) return test.fail("reappeared")
                desk.width = 630
                desk.height = 500
                test.publish(486)
                break
            case 8:
                if (test.table.height < 3 * test.table.itemAtIndex(0).height)
                    return test.fail("inspector crowded out tasks")
                if (test.find(panel, item => item.truncated === true)) return test.fail("clipped readings")
                desk.width = 960
                desk.height = 640
                test.publish(488, {cpu:60, read:9000000, write:2000000, io:11000000})
                test.publish(490, {cpu:10})
                test.publish(492, {cpu:2})
                break
            case 9: {
                const graph = test.find(panel, item => item instanceof Local.History && item.channel === "memory")
                if (!graph) return test.fail("missing plot")
                events.mouseMove(graph, graph.xAt(488), graph.height / 2, 0, Qt.NoButton, Qt.NoModifier)
                break
            }
            case 10: {
                if (panel.probe?.at !== 488 || panel.pinned || !test.compare(60, 1 << 26, 11000000))
                    return test.fail("aligned chart hover")
                const graph = test.find(panel, item => item instanceof Local.History && item.channel === "memory")
                test.click(graph)
                if (panel.pinned?.at !== 488) return test.fail("pin under pointer")
                test.key(Qt.Key_Escape)
                if (panel.probe || !test.compare(60, 1 << 26, 11000000))
                    return test.fail("release under pointer")
                events.mouseMove(graph, graph.xAt(490), graph.height / 2, 0, Qt.NoButton, Qt.NoModifier)
                if (panel.probe?.at !== 490) return test.fail("resume hover")
                test.click(graph)
                events.mouseMove(desk, 30, 90, 0, Qt.NoButton, Qt.NoModifier)
                break
            }
            case 11: {
                if (panel.pinned?.at !== 488 || !test.named("disk-split").text.includes(Units.friendly(9000000, "B/s")))
                    return test.fail("chart click")
                test.key(Qt.Key_Right)
                if (panel.probe?.at !== 490) return test.fail("next reading")
                test.key(Qt.Key_End)
                if (panel.pinned?.at !== 492 || !test.compare(2, 1 << 26, 5000000)) return test.fail("pin latest")
                test.key(Qt.Key_Escape)
                if (panel.probe) return test.fail("back to peaks")
                const metric = test.find(panel, item => item.field === "cpu")
                if (!metric?.Accessible.name.includes(Units.pretty(60, "%"))) return test.fail("spoken peak")
                metric.forceActiveFocus()
                test.key(Qt.Key_Tab)
                test.key(Qt.Key_Return)
                if (panel.pinned?.at !== 492) return test.fail("keyboard memory peak")
                test.key(Qt.Key_Tab)
                if (panel.probe) return test.fail("pin leaked between metrics")
                test.key(Qt.Key_Space)
                if (panel.pinned?.at !== 488) return test.fail("keyboard disk peak")
                events.keyClick(Qt.Key_Enter, Qt.KeypadModifier, 0)
                if (panel.probe) return test.fail("keypad release")
                const peak = test.named("peak-io")
                const x = peak.width / 2, y = peak.height / 2
                events.mousePress(peak, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                test.publish(492.5, {cpu:2, io:50000000, read:49000000, write:1000000})
                events.mouseRelease(peak, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                if (panel.pinned?.at !== 488) return test.fail("peak changed while pressing")
                test.key(Qt.Key_Escape)
                // A stale poll still establishes the sample time for a newer
                // page request, even when the poll restarted the sampler.
                ++s.revision
                test.publish(493, {cpu:99}, true)
                if (panel.series.length !== 6 || s.tasks.detail.cpu !== 2) return test.fail("stale activity")
                s.sentRevision = s.revision
                test.publish(undefined, {cpu:8})
                if (panel.series.length !== 1 || panel.series[0].at !== 493) return test.fail("restart and sort")
                test.publish(494, {cpu:8})
                test.publish(495, {cpu:1})
                if (metric.peak?.at !== 494) return test.fail("most recent equal reading")
                test.publish(490, {cpu:1})
                if (panel.series.length !== 1) return test.fail("rolled back clock")
                C.Style.spacingScaleWithFont = false
                C.Style.fontBaseSize = 18
                desk.width = 440
                desk.height = 380
                s.query = Object.assign({}, s.query, {mode:"apps"})
                s.span = 300
                const reading = {group:true, members:3, memory:14.8 * 1024 ** 3,
                    io:99200000, read:90200000, write:9000000, cpu:85.5}
                test.publish(500, reading, true)
                test.publish(799, Object.assign({}, reading, {ioPartial:true, cpuPartial:true, ioMeasured:1,
                    cpuMeasured:2, read:null, write:null}))
                break
            }
            case 12:
            case 13: {
                const row = test.table.itemAtIndex(0)
                for (const text of ["85.5%*", "14.8 GiB", "99.2 MB/s*"]) {
                    if (!test.find(row, item => item.text === text && !item.truncated))
                        return test.fail("clipped task " + text)
                    if (!test.find(panel, item => item.text === text && !item.truncated))
                        return test.fail("clipped inspector " + text)
                }
                if (test.table.height < 2 * row.height || test.inspector.height < C.Style.font.bodySmall * 2)
                    return test.fail("unusable inspector")
                C.Color.menu.text = test.step === 12 ? "#707070" : "#a0a0a0"
                C.Color.menu.background = test.step === 12 ? "#ffffff" : "#2f2f2f"
                for (const metric of ["cpu", "memory", "io"]) {
                    const card = test.find(panel, item => item.field === metric)
                    const face = Qt.tint(C.Color.menu.background, card.color)
                    const peak = test.named("peak-" + metric)
                    if (Tone.contrast(Qt.tint(face, Qt.alpha(peak.color, peak.opacity)), face) < 4.5)
                        return test.fail("peak contrast " + metric)
                }
                if (test.step === 12) {
                    C.Style.fontBaseSize = 22
                    break
                }
                test.find(panel, item => item.field === "io").forceActiveFocus()
                test.key(Qt.Key_Return)
                break
            }
            case 14:
                if (panel.pinned?.at !== 500 || !test.named("disk-split")) return test.fail("compact pin")
                test.key(Qt.Key_PageDown)
                test.key(Qt.Key_PageDown)
                break
            case 15:
                if (panel.pinned?.at !== 500 || !test.named("disk-split")?.text.includes("90.2 MB/s"))
                    return test.fail("lost pinned split while scrolling")
                test.key(Qt.Key_Right)
                break
            case 16: {
                const cell = test.named("peak-io")
                const y = cell.mapToItem(test.inspector, 0, 0).y
                if (panel.pinned?.at !== 799 || cell.text !== "99.2 MB/s*" || cell.truncated || test.named("disk-split")
                    || y < -.5 || y + cell.height > test.inspector.height + .5)
                    return test.fail("hidden comparison after scroll")
                test.key(Qt.Key_Escape)
                if (panel.probe || !panel.visible) return test.fail("release compact pin")
                s.paused = true
                break
            }
            case 17: {
                test.find(panel, item => item.field === "io").forceActiveFocus()
                test.key(Qt.Key_Right)
                if (!s.paused || panel.pinned?.at !== 799 || test.named("peak-io").text !== "99.2 MB/s*"
                    || test.named("disk-split")) return test.fail("paused subtotal")
                const note = test.find(test.inspector, item => item.objectName === "task-coverage")
                if (!note || note.truncated || !note.text.includes(panel.stamp)
                    || note.text.split("CPU 2/3 · Disk 1/3").length !== 2)
                    return test.fail("pinned latest counts missing or duplicated")
                events.keyClick(Qt.Key_Comma, Qt.ControlModifier, 0)
                break
            }
            case 18:
                if (!desk.optionsPage) return test.fail("no task options")
                test.key(Qt.Key_Escape)
                break
            case 19: {
                const disk = test.find(panel, item => item.field === "io")
                if (!disk.activeFocus || panel.pinned?.at !== 799
                    || !disk.Accessible.description.includes(words.t("work.partialMeasured").arg("85.5%").arg(2).arg(3))
                    || disk.Accessible.description.includes("Read "))
                    return test.fail("paused comparison after options")
                events.keyClick(Qt.Key_Comma, Qt.ControlModifier, 0)
                s.span = 30
                test.key(Qt.Key_Escape)
                if (panel.ready || panel.pinned) return test.fail("hidden comparison on a single sample")
                events.keyClick(Qt.Key_Comma, Qt.ControlModifier, 0)
                s.span = 300
                test.key(Qt.Key_Escape)
                if (!disk.activeFocus || !panel.ready || panel.probe) return test.fail("paused pin returned")
                test.key(Qt.Key_Home)
                if (panel.pinned?.at !== 500) return test.fail("keyboard after widening paused range")
                test.pass()
                break
            }
            }
            ++test.step
        }
    }
}
