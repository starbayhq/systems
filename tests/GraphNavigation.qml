pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "plugin/ui" as Local

// Replay a rolling window independently of the sampler on the private display.
WindowTest {
    id: test
    marker: "CURSOR"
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
    FloatingWindow {
        id: other
        visible: false
        implicitWidth: 160
        implicitHeight: 80
    }
    readonly property var session: desk.session
    property var graph
    property var saved
    property var bars
    function range(direction) {
        key(Qt.Key_Tab)
        const control = find(desk, item => item.objectName === "graph-range")
        if (!control?.activeFocus) return fail("range focus")
        key(direction)
        key(Qt.Key_Return)
    }
    function sample(at, extra = [], value = at % 100) {
        const memory = {key:"memory", kind:"memory", value, facts:[]}
        session.record({at, uptime:at, meters:[memory, ...extra],
            trends:{available:true, recording:true, revision:"fixed"}})
    }
    function card(value, chip = "1002:1234") {
        return {key:"gpu:a", kind:"gpu", name:"Test GPU", chip, value, sleeping:value === null,
            canListApps:true, facts:[["Temperature", 34, "°C"], ["Fan", 12, "%"]]}
    }
    function battery(value) {
        return {key:"battery", kind:"battery", value, facts:[]}
    }
    function history(start, key = "memory", step = 60) {
        const span = session.trendSpan
        session.trendReadAt = (start + span) * 1000
        session.trendData = {key, span, start, step,
            rows:Array.from({length:span / step}, (_, i) => {
                const at = start + i * step
                return at % (5 * step) === 0 ? {at, count:0} : {at, count:2, average:i % 90, peak:i % 90 + 2}
            })}
    }
    function hover(index) {
        events.mouseMove(bars, bars.center(index), bars.height / 2, 0, Qt.NoButton, Qt.NoModifier)
    }
    function clickBar(index) {
        events.mouseClick(bars, bars.center(index), bars.height / 2, Qt.LeftButton, Qt.NoModifier, 0)
    }
    Timer {
        interval: 80
        running: true
        repeat: true
        onTriggered: {
            const s = test.session
            if (s.failed) return test.fail("sampler")
            if (!s.ready || s.waiting || !s.meters.length) return
            const view = test.find(desk, item => item instanceof Local.Details)
            const plot = test.graph
            switch (test.step) {
            case 0:
                s.intervalMs = 60000
                s.paused = true
                s.points = []
                for (const at of [100, 110, 125, 140, 155]) test.sample(at)
                desk.inspect("memory")
                break
            case 1:
                test.graph = test.find(view, item => item instanceof Local.History && !item.miniature)
                test.key(Qt.Key_Home)
                break
            case 2:
                if (plot?.pinned?.at !== 100 || !plot.activeFocus) return test.fail("initial selection")
                test.sample(160)
                if (plot.probe?.at !== 100 || plot.value !== 0) return test.fail("inclusive left boundary")
                test.key(Qt.Key_Right)
                test.sample(165)
                if (plot.probe?.at !== 110 || plot.value !== 10) return test.fail("new sample moved cursor")
                test.key(Qt.Key_Comma, Qt.ControlModifier)
                break
            case 3:
                if (!desk.optionsPage) return test.fail("compact options")
                test.range(Qt.Key_Right)
                if (s.span !== 300) return test.fail("widen range")
                test.sample(170)
                test.key(Qt.Key_Escape)
                break
            case 4:
                if (desk.tuning || !plot.activeFocus || plot.probe?.at !== 110 || plot.value !== 10)
                    return test.fail("lost selection on wider range")
                test.key(Qt.Key_Right)
                if (plot.probe?.at !== 125) return test.fail("next reading after options")
                desk.width = 920
                desk.height = 620
                break
            case 5:
                test.key(Qt.Key_Comma, Qt.ControlModifier)
                if (!desk.tuning || desk.optionsPage) return test.fail("inline options")
                test.range(Qt.Key_Left)
                if (s.span !== 60) return test.fail("narrow range")
                test.key(Qt.Key_Comma, Qt.ControlModifier)
                break
            case 6:
                if (!plot.activeFocus || plot.probe?.at !== 125) return test.fail("lost selection on narrower range")
                s.span = 30
                if (plot.pinned || plot.probe) return test.fail("expired pin")
                s.span = 300
                if (plot.pinned) return test.fail("expired pin returned")
                test.key(Qt.Key_End, Qt.KeypadModifier)
                if (plot.probe?.at !== 170) return test.fail("keypad end")
                test.key(Qt.Key_Left, Qt.KeypadModifier)
                if (plot.probe?.at !== 165) return test.fail("keypad left")
                s.span = 30
                test.key(Qt.Key_End)
                test.sample(199)
                test.key(Qt.Key_End)
                test.sample(201)
                if (plot.probe?.at !== 199) return test.fail("pin moved within range")
                test.key(Qt.Key_End)
                test.sample(230, [], null)
                if (plot.pinned || plot.ready) return test.fail("pin hidden on a single reading")
                test.sample(231)
                test.sample(232)
                if (!plot.ready || plot.probe) return test.fail("hidden pin returned")
                break
            case 7: {
                const x = plot.xAt(232), y = plot.height / 2
                events.mousePress(plot, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                test.sample(234)
                events.mouseRelease(plot, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                if (plot.pinned?.at !== 232) return test.fail("refresh during live click")
                test.key(Qt.Key_Escape)
                s.trendSpan = 3600
                test.history(3600)
                break
            }
            case 8:
                test.saved = test.find(view, item => item instanceof Local.ResourceHistory)
                test.bars = test.find(view, item => item.objectName === "trend-plot")
                if (!test.bars) return test.fail("saved plot")
                test.hover(14)
                break
            case 9: {
                if (test.saved.probe?.at !== 4440) return test.fail("saved hover")
                test.key(Qt.Key_Right)
                if (test.saved.selected !== 16) return test.fail("skip missing interval from pointer")
                test.key(Qt.Key_Escape)
                if (test.saved.probe || test.saved.reading !== test.saved.overall)
                    return test.fail("saved release under pointer")
                test.history(3660)
                if (test.saved.probe) return test.fail("preview returned on refresh")
                test.clickBar(14)
                if (test.saved.selected !== -1) return test.fail("selected a gap")
                test.hover(15)
                test.clickBar(15)
                if (test.saved.selected !== 15) return test.fail("saved pin")
                test.clickBar(15)
                if (test.saved.probe) return test.fail("saved second click")
                test.clickBar(15)
                if (test.saved.selected !== 15) return test.fail("re-pin without moving")
                test.history(3720)
                if (test.saved.selected !== 14 || test.saved.probe?.at !== 4560)
                    return test.fail("saved pin changed date")
                const x = test.bars.center(15), y = test.bars.height / 2
                events.mousePress(test.bars, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                test.history(3780)
                events.mouseRelease(test.bars, x, y, Qt.LeftButton, Qt.NoModifier, 0)
                if (test.saved.selected !== 14 || test.saved.probe?.at !== 4620)
                    return test.fail("refresh during saved click")
                test.history(3720)
                test.key(Qt.Key_End, Qt.KeypadModifier)
                if (test.saved.selected !== 59) return test.fail("saved keypad end")
                test.history(3600)
                if (test.saved.pinned !== -1) return test.fail("pin survived clock rollback")
                test.history(3720)
                if (test.saved.probe) return test.fail("saved pin reappeared")
                test.key(Qt.Key_Home)
                s.trendData = Object.assign({}, s.trendData, {rows:s.trendData.rows.map(p => ({at:p.at, count:0}))})
                if (test.saved.pinned !== -1 || test.saved.overall) return test.fail("saved pin without readings")
                test.history(3720)
                if (test.saved.probe) return test.fail("removed reading reappeared")
                test.key(Qt.Key_Home)
                test.key(Qt.Key_Comma, Qt.ControlModifier)
                test.key(Qt.Key_Escape)
                if (!test.bars.activeFocus || test.saved.selected !== 0) return test.fail("saved pin after options")
                s.trendSpan = 604800
                test.history(36000, "memory", 3600)
                if (test.saved.pinned !== -1) return test.fail("pin crossed saved ranges")
                test.key(Qt.Key_End)
                if (test.saved.selected !== 167) return test.fail("keyboard after switching to weekly history")
                test.key(Qt.Key_Escape)
                test.key(Qt.Key_Escape)
                break
            }
            case 10:
                if (s.trendSpan || desk.channel !== "memory") return test.fail("leave saved plot")
                test.key(Qt.Key_Home)
                if (!plot.pinned) return test.fail("keyboard after saved plot")
                test.sample(240, [test.card(98)])
                test.sample(242, [test.card(12)])
                if (plot.probe?.at !== 230) return test.fail("other graph moved on addition")
                desk.inspect("gpu:a")
                break
            case 11:
                test.key(Qt.Key_Home)
                if (!plot.ready || plot.probe?.at !== 240 || plot.value !== 98)
                    return test.fail("home predates graphics card")
                view.technical = true
                s.showGpuApps = true
                s.gpuReport = {key:"gpu:a", data:{rows:[]}}
                test.sample(244)
                break
            case 12:
                if (plot.pinned || view.technical || s.gpuTechnical || s.gpuReport || s.showGpuApps
                    || !test.find(view, item => item.text === words.t("removed")))
                    return test.fail("removed card kept its controls")
                test.sample(246, [test.card(1)])
                if (plot.ready || plot.high !== 1 || plot.series.length !== 1) return test.fail("reused graphics peak")
                test.sample(248, [test.card(2)])
                test.key(Qt.Key_End)
                if (!plot.ready || plot.probe?.at !== 248) return test.fail("keyboard after reconnect")
                s.trendSpan = 3600
                test.history(3600, "gpu:a")
                break
            case 13:
                test.key(Qt.Key_Home)
                test.sample(250, [test.card(null)])
                if (!s.trendSpan || !s.trendData) return test.fail("sleep removed saved history")
                test.sample(252)
                if (s.trendSpan || s.trendData || s.trendReadAt) return test.fail("removed card retained history")
                test.sample(254, [test.card(80)])
                test.sample(256, [test.card(90)])
                break
            case 14:
                test.key(Qt.Key_Home)
                if (plot.probe?.at !== 254) return test.fail("keyboard after history removal")
                test.sample(258, [Object.assign(test.card(3), {name:"Renamed"})])
                if (plot.probe?.at !== 254) return test.fail("renamed card lost pin")
                test.sample(260, [test.card(5, "8086:1234")])
                if (plot.probe || plot.pinned || plot.ready || plot.high !== 5)
                    return test.fail("replacement inherited graph")
                test.sample(262, [test.card(6, "8086:1234")])
                test.sample(262.1, [test.card(null, "8086:1234")])
                test.sample(264, [test.card(7, "8086:1234")])
                if (!plot.ready || !plot.series.some(p => p.at === 262.1 && p.values["gpu:a"] === null))
                    return test.fail("lost short sleep")
                test.key(Qt.Key_End)
                if (plot.pinned?.at !== 264) return test.fail("select after sleep")
                other.visible = true
                break
            case 15:
                if (!other.contentItem.Window.window?.active) return
                test.sample(266, [test.card(8, "8086:1234")])
                other.visible = false
                break
            case 16:
                if (!desk.Window.window.active) return
                if (!plot.activeFocus || plot.probe?.at !== 264) return test.fail("pin lost on window switch")
                test.key(Qt.Key_Right)
                if (plot.probe?.at !== 266) return test.fail("keyboard after window switch")
                test.key(Qt.Key_Tab)
                if (plot.pinned) return test.fail("tab did not release pin")
                test.sample(268, [test.battery(98)])
                test.sample(270, [test.battery(97)])
                desk.inspect("battery")
                break
            case 17:
                test.key(Qt.Key_Home)
                if (plot.probe?.at !== 268) return test.fail("home predates battery")
                test.sample(272)
                if (plot.pinned || plot.ready) return test.fail("battery removed")
                test.sample(274, [test.battery(32)])
                if (plot.high !== 32 || plot.ready) return test.fail("reused battery peak")
                test.sample(276, [test.battery(33)])
                test.key(Qt.Key_End)
                if (plot.probe?.at !== 276) return test.fail("keyboard after battery return")
                test.pass()
                break
            }
            ++test.step
        }
    }
}
