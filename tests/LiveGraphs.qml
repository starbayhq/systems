pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import qs.Commons as C
import "plugin/ui" as Local
import "plugin/ui/Tone.js" as Tone
import "plugin/ui/Units.js" as Units

// A minimum-size desktop tile with large type but normal spacing. Only the
// disposable shell's theme changes. Use fixed readings so the timestamp
// and both directions can be checked against the same sample.
WindowTest {
    id: test
    marker: "GRAPHS"
    FloatingWindow {
        visible: true
        implicitWidth: 960
        implicitHeight: 640
        Local.Desk {
            id: desk
            width: 440
            height: 380
            standalone: true
            strings: words
        }
    }
    property real availableY: 0
    readonly property var session: desk.session
    readonly property string modelName: "NVIDIA GeForce RTX 4070 Ti SUPER"
    readonly property double time: new Date(2026, 11, 29, 13, 42, 57).getTime()
    function visibleIn(item, viewport) {
        if (!item?.visible || item.truncated) return false
        const box = item.mapToItem(viewport, 0, 0, item.width, item.height)
        return box.x >= -1 && box.y >= -1 && box.x + box.width <= viewport.width + 1
            && box.y + box.height <= viewport.height + 1
    }
    function readable(label) {
        if (!label) return false
        const surface = C.Color.menu.background
        const color = Qt.tint(surface, Qt.alpha(label.color, label.opacity))
        return Tone.contrast(color, surface) >= 4.5
    }
    function readableNavigation() {
        for (const page of ["overview", "tasks", "insights"]) {
            const link = find(desk, item => item.objectName === "nav-" + page)
            const label = find(link, item => item instanceof Local.Ink && item.text === words.t(page))
            if (!visibleIn(label, desk)) return false
            const footer = Qt.tint(C.Color.menu.background, link.parent.parent.color)
            const surface = Qt.tint(footer, link.background.color)
            const ink = Qt.tint(surface, Qt.alpha(label.color, label.opacity * link.contentItem.opacity))
            if (Tone.contrast(ink, surface) < 4.5) return false
        }
        return true
    }
    function palette(light) {
        C.Color.menu.background = light ? "#ffffff" : "#2f2f2f"
        C.Color.menu.text = light ? "#707070" : "#a0a0a0"
        C.Color.accent = light ? "#e8dbc5" : "#49416d"
    }
    function point(plot, at) {
        events.mouseMove(plot, plot.xAt(at), plot.height / 2, 0, Qt.NoButton, Qt.NoModifier)
    }
    function track(view) {
        return find(view, item => item instanceof Local.Setting && item.text === words.t("graph.trackApps"))
    }
    function overview() { return find(desk, item => item instanceof Local.Readouts) }
    function checkUnits() {
        for (const [value, expected] of [[null, "—"], [-1, "—"], [0, "0 B/s"], [.2, "<1 B/s"],
                [.9, "<1 B/s"], [1, "1 B/s"], [999499, "999 KB/s"], [999500, "1.0 MB/s"],
                [1000000, "1.0 MB/s"]]) {
            if (Units.friendly(value, "B/s") !== expected
                    || Units.reading({kind:"disk", value}, words) !== expected)
                return "transfer speed " + value
        }
        const mib = 1024 ** 2
        if (Units.friendly(999900, "B") !== "1.0 MB" || Units.memory(1023 * mib) !== "1023 MiB"
                || Units.memory(1023.75 * mib) !== "1.0 GiB" || Units.memory(1024 * mib) !== "1 GiB")
            return "rounded unit boundary"
        if (Units.memory(1088 * mib) !== "1.1 GiB" || Units.memory(1088 * mib, true) !== "1.0 GiB"
                || Units.memory(1023.75 * mib, true) !== "1023 MiB") return "partial memory rounded up"
        return ""
    }
    function loadSeries() {
        session.points = [
            {at:100, time:time, values:{network:39000000, Download:12400000, Upload:26600000,
                disk:39000000, Read:12400000, Write:26600000, memory:45}},
            {at:102, time:time+2000, values:{network:null, Download:800, Upload:null,
                disk:null, Read:800, Write:null, memory:50}},
            {at:104, time:time+4000, values:{network:2000, Download:500, Upload:1500,
                disk:2000, Read:500, Write:1500, memory:67}}
        ]
    }
    function networkSample(at, upload, download = null, partialRates = undefined) {
        const value = download == null || upload == null ? null : download + upload
        session.record({at, meters:[{key:"network", kind:"network", value, partialRates,
            facts:[["Download", download, "B/s"], ["Upload", upload, "B/s"]]}]})
    }
    Timer {
        running: true
        repeat: true
        interval: 90
        onTriggered: {
            const s = test.session
            if (s.failed) return test.fail("sampler")
            if (!s.ready || s.waiting || !s.meters.length) return
            const view = test.find(desk, item => item instanceof Local.Details)
            const plot = test.find(view, item => item instanceof Local.History && !item.miniature)
            switch (test.step) {
            case 0: {
                const reason = test.checkUnits()
                if (reason) return test.fail(reason)
                s.intervalMs = 60000
                C.Style.spacingScaleWithFont = false
                C.Style.fontBaseSize = 18
                test.palette(true)
                desk.inspect("network")
                break
            }
            case 1:
            case 4:
                test.loadSeries()
                break
            case 2:
            case 5:
                if (!plot?.ready) return test.fail("no plot")
                test.key(Qt.Key_Home)
                break
            case 3:
            case 6: {
                if (plot.pinned?.at !== 100) return test.fail("pin first")
                const page = test.find(desk, item => item.objectName === "pageTitle")
                if (!test.visibleIn(page, desk) || page.text !== words.t(view.kind))
                    return test.fail("missing scrolled resource title")
                const clock = test.find(view, item => item.text?.includes("13:42:57"))
                if (!test.visibleIn(clock, view)) return test.fail("clipped timestamp")
                const direction = words.t(test.step === 3 ? "Download" : "Read")
                const heading = test.find(view, item => item instanceof Local.Ink && item.text === direction)
                if (!test.readable(clock) || !test.visibleIn(heading, view) || !test.readable(heading)
                        || !test.readable(test.find(view, item => item.text === "0 B/s"))
                        || Tone.contrast(plot.tint, C.Color.menu.background) < 4.5)
                    return test.fail("graph contrast")
                if (!test.readableNavigation()) return test.fail("navigation contrast")
                for (const speed of [39000000, 12400000, 26600000]) {
                    const label = Units.friendly(speed, "B/s")
                    if (!test.find(view, item => item.text === label && test.visibleIn(item, view)))
                        return test.fail("clipped speed " + label)
                    if (!plot.Accessible.description.includes(label)) return test.fail("spoken speed " + label)
                }
                test.key(Qt.Key_Right)
                if (!plot.Accessible.description.includes(words.t("noReading")))
                    return test.fail("unavailable direction")
                if (test.step === 3) {
                    test.palette(false)
                    desk.inspect("disk")
                }
                break
            }
            case 7:
                // The pointer remains on the old reading after pressing Esc.
                test.point(plot, 100)
                test.key(Qt.Key_Escape)
                if (plot.probe || desk.channel !== "disk") return test.fail("release under pointer")
                test.loadSeries()
                if (plot.probe) return test.fail("preview returned on refresh")
                test.point(plot, 102)
                if (plot.probe?.at !== 102) return test.fail("hover after release")
                events.mouseMove(desk, 10, 10, 0, Qt.NoButton, Qt.NoModifier)
                test.key(Qt.Key_PageUp)
                break
            case 8:
                if (test.visibleIn(plot, view)) return test.fail("page up did not scroll")
                view.scrollBy(-view.contentHeight)
                if (!test.find(desk, item => item.objectName === "pageTitle" && item.text === words.t("title")))
                    return test.fail("resource title stayed after scrolling to the top")
                test.key(Qt.Key_Home)
                break
            case 9:
                if (plot.pinned?.at !== 100 || !test.visibleIn(plot, view))
                    return test.fail("keyboard probe is offscreen")
                desk.width = 780
                desk.height = 590
                break
            case 10:
                if (plot.pinned?.at !== 100 || !test.visibleIn(plot, view))
                    return test.fail("lost probe on widening")
                desk.width = 440
                desk.height = 380
                break
            case 11:
                if (!test.visibleIn(test.find(view, item => item.text?.includes("13:42:57")), view))
                    return test.fail("lost timestamp on shrinking")
                desk.inspect("memory")
                break
            case 12:
                test.track(view).forceActiveFocus()
                break
            case 13:
                if (!test.visibleIn(test.track(view), view)) return test.fail("focused setting not revealed")
                test.key(Qt.Key_PageUp)
                break
            case 14:
                if (test.visibleIn(test.track(view), view)) return test.fail("setting still onscreen")
                test.key(Qt.Key_Space)
                if (s.trackApps || test.track(view).activeFocus) return test.fail("hidden setting activated")
                test.track(view).forceActiveFocus()
                events.mouseWheel(view, view.width / 2, view.height / 2, Qt.NoButton, Qt.NoModifier, 0, 1200, 0)
                break
            case 15:
                if (view.moving) return
                if (test.visibleIn(test.track(view), view)) return test.fail("wheel did not scroll")
                test.key(Qt.Key_Return)
                if (s.trackApps) return test.fail("wheel left setting active")
                desk.go("overview")
                s.meters = s.meters.concat([0,1,2].map(n => ({key:"gpu:" + n, kind:"gpu",
                    name:test.modelName, displays:n, value:40, facts:[]})))
                test.overview().currentIndex = 0
                break
            case 16: {
                const rail = test.overview()
                if (!rail?.activeFocus || rail.currentIndex !== 0) return test.fail("initial cursor")
                rail.positionViewAtEnd()
                break
            }
            case 17: {
                const rail = test.overview()
                if (test.visibleIn(rail.currentItem, rail)) return test.fail("list did not scroll")
                test.key(Qt.Key_Return)
                if (desk.page !== "overview") return test.fail("opened hidden resource")
                break
            }
            case 18: {
                const rail = test.overview()
                if (!test.visibleIn(rail.currentItem, rail)) return test.fail("cursor not revealed")
                // A sliver of the old row is visible, but its label is gone.
                rail.contentY = rail.currentItem.y + rail.currentItem.height - 1
                test.key(Qt.Key_Space)
                if (desk.page !== "overview" || !test.visibleIn(rail.currentItem, rail))
                    return test.fail("opened a clipped resource")
                test.key(Qt.Key_Return)
                if (desk.channel !== "cpu") return test.fail("open visible resource")
                C.Style.fontBaseSize = 22
                s.togglePause()
                break
            }
            case 19:
                if (!s.paused) return test.fail("pause")
                desk.go("overview")
                test.overview().currentIndex = s.meters.length - 1
                break
            case 20: {
                const rail = test.overview()
                const card = rail.currentItem
                const name = words.t("gpu.number").arg("3")
                if (!test.visibleIn(card, rail) || !card.Accessible.name.includes(name)
                        || !card.Accessible.name.includes("RTX 4070 Ti SUPER")
                        || !test.find(card, item => item.text === words.t("gpu.compactNumber").arg("3")
                            && test.visibleIn(item, rail))) return test.fail("compact graphics label")
                if (Tone.contrast(C.Color.menu.text, Qt.tint(C.Color.menu.background, card.color)) < 4.5)
                    return test.fail("cursor contrast")
                test.key(Qt.Key_Return)
                break
            }
            case 21: {
                const card = test.find(view, item => item instanceof Local.Ink
                    && item.Accessible.name === words.t("gpu.number").arg("3"))
                const value = test.find(view, item => item.text === words.t("busyPercent").arg("40%"))
                if (desk.channel !== "gpu:2" || !test.visibleIn(card, view) || !test.visibleIn(value, view)
                        || !test.visibleIn(test.find(view, item => item.text === test.modelName), view))
                    return test.fail("graphics heading or value clipped")
                const stamp = Qt.formatTime(new Date(s.points[s.points.length - 1].time), "hh:mm:ss")
                const footer = test.find(desk, item => item instanceof Local.Ink && item.text.includes(stamp))
                if (!test.visibleIn(footer, desk) || footer.Accessible.name !== words.t("lastRead").arg(stamp)
                        || !test.visibleIn(test.find(desk, item => item.objectName === "pageTitle"), desk))
                    return test.fail("paused timestamp or header clipped")
                desk.inspect("network")
                break
            }
            case 22: {
                for (const name of ["network", "traffic.downloaded", "traffic.uploaded"]) {
                    if (!test.visibleIn(test.find(view, item => item.text === words.t(name)), view))
                        return test.fail("network heading " + name)
                }
                desk.inspect("disk")
                break
            }
            case 23:
                s.points = [
                    {at:30, time:test.time, values:{disk:800, Read:720, Write:80},
                        apps:{io:{name:"Visual Studio Code", value:675, partial:true}}},
                    {at:32, time:test.time+2000, values:{disk:610, Read:510, Write:100},
                        leaders:{io:{name:"worker", value:450}}}
                ]
                view.direction = "Write"
                test.key(Qt.Key_Home)
                break
            case 24:
            case 26:
                test.key(Qt.Key_PageDown)
                break
            case 25:
            case 27: {
                const first = test.step === 25
                if (plot.pinned?.at !== (first ? 30 : 32)) return test.fail("lost pin while reading attribution")
                const reading = first
                    ? words.t("graph.diskApp").arg("Visual Studio Code").arg(words.t("work.partialTotal").arg("675 B/s"))
                    : words.t("graph.diskProcess").arg("worker").arg("450 B/s")
                const label = test.find(view, item => item.text === reading)
                if (!test.visibleIn(label, view) || !plot.Accessible.description.includes(reading))
                    return test.fail("clipped attribution")
                const title = test.find(desk, item => item.objectName === "pageTitle")
                if (!test.visibleIn(title, desk) || title.text !== words.t("disk"))
                    return test.fail("lost resource while reading attribution")
                if (first) {
                    test.key(Qt.Key_Right)
                    break
                }
                desk.inspect("memory")
                s.meters = s.meters.map(m => m.kind !== "memory" ? m : Object.assign({}, m, {
                    facts:[["Used", 18.3 * 2 ** 30, "B"], ["Available", null, "B"], ["Total", 31.3 * 2 ** 30, "B"]]
                }))
                break
            }
            case 28:
                view.scrollBy(view.contentHeight)
                break
            case 29: {
                for (const text of ["18.3 GiB", words.t("noReading"), "31.3 GiB"]) {
                    const cell = test.find(view, item => item.text === text && test.visibleIn(item, view))
                    if (!cell) return test.fail("clipped memory value " + text)
                    if (text === words.t("noReading")) test.availableY = cell.mapToItem(view, 0, 0).y
                }
                s.meters = s.meters.map(m => m.kind !== "memory" ? m : Object.assign({}, m, {
                    facts:m.facts.map(f => f[0] === "Available" ? ["Available", 13 * 2 ** 30, "B"] : f)
                }))
                break
            }
            case 30: {
                const cell = test.find(view, item => item.text === "13 GiB")
                if (!test.visibleIn(cell, view) || cell.mapToItem(view, 0, 0).y !== test.availableY)
                    return test.fail("memory values moved when a count returned")
                // Compare the same navigation on the saved graph. No disk writes.
                const start = test.time / 1000 - 86400
                s.trends = {available:true, recording:true, revision:"example"}
                s.trendSpan = 86400
                s.trendReadAt = test.time
                s.trendData = {key:"memory", span:86400, start:start, step:900,
                    rows:Array.from({length:96}, (_, i) => ({at:start + i * 900, count:3, average:62.3, peak:94.7}))}
                break
            }
            case 31:
                test.key(Qt.Key_Home)
                break
            case 32: {
                const history = test.find(view, item => item instanceof Local.ResourceHistory)
                if (history?.selected !== 0) return test.fail("saved graph navigation")
                for (const name of ["trend-stamp", "trend-reading"]) {
                    const label = test.find(history, item => item.objectName === name)
                    if (!test.visibleIn(label, view)) return test.fail("clipped " + name)
                }
                test.key(Qt.Key_PageDown)
                break
            }
            case 33: {
                const history = test.find(view, item => item instanceof Local.ResourceHistory)
                if (history.selected !== 0) return test.fail("lost saved selection while reading legend")
                test.key(Qt.Key_Right)
                break
            }
            case 34: {
                const history = test.find(view, item => item instanceof Local.ResourceHistory)
                const stamp = test.find(history, item => item.objectName === "trend-stamp")
                if (history.selected !== 1 || !test.visibleIn(stamp, view)) return test.fail("saved reading not revealed")
                desk.inspect("network")
                s.points = []
                test.networkSample(100, null)
                test.networkSample(102, 16)
                break
            }
            case 35:
                view.scrollBy(view.contentHeight)
                break
            case 36:
            case 37: {
                // A reset in one direction leaves no combined line, but
                // measured traffic in the other direction still matters.
                if (plot.ready || plot.readings.length || plot.probe) return test.fail("fabricated combined reading")
                const speed = test.step === 36 ? "16 B/s" : "0 B/s"
                for (const text of [speed, words.t("noReading")]) {
                    if (!test.find(view, item => item.text === text && test.visibleIn(item, view))
                            || !plot.Accessible.description.includes(text)) return test.fail("missing direction " + text)
                }
                if (test.step === 36) {
                    test.networkSample(104, 0)
                    break
                }
                view.direction = "Upload"
                test.key(Qt.Key_End)
                break
            }
            case 38: {
                if (plot.pinned?.at !== 104 || plot.value !== 0) return test.fail("pin valid direction")
                test.key(Qt.Key_Left)
                if (plot.value !== 16) return test.fail("step valid direction")
                s.points = []
                view.direction = ""
                test.networkSample(106, 6, 10)
                test.networkSample(108, 120, 0, ["Download", "network"])
                test.networkSample(110, 10, 0)
                plot.select(1)
                break
            }
            case 39: {
                if (plot.pinned?.at !== 108 || Number.isFinite(plot.value) || plot.high !== 16
                        || plot.readings.length !== 2) return test.fail("partial speed plotted as complete")
                for (const text of ["0 B/s*", "120 B/s", "120 B/s*"]) {
                    if (!test.find(view, item => item.text === text && test.visibleIn(item, view)))
                        return test.fail("partial reading " + text)
                }
                for (const text of ["0 B/s", "120 B/s"]) {
                    if (!plot.Accessible.description.includes(words.t("work.partialTotal").arg(text)))
                        return test.fail("spoken partial " + text)
                }
                view.direction = "Upload"
                if (plot.high !== 120 || plot.readings.length !== 3) return test.fail("complete upload lost")
                test.networkSample(112, 0, 0, ["Download", "network"])
                desk.go("overview")
                break
            }
            case 40: {
                const rail = test.overview()
                const row = rail.currentItem
                if (!test.find(row, item => item.text === "0 B/s*" && test.visibleIn(item, rail))
                        || row.Accessible.name.includes("*")
                        || !row.Accessible.name.includes(words.t("work.partialTotal").arg("0 B/s")))
                    return test.fail("overview partial rate")
                test.pass()
                break
            }
            }
            ++test.step
        }
    }
}
