pragma ComponentBehavior: Bound
import QtQuick
import QtTest as Testing
import Quickshell
import "plugin" as Plugin
import "plugin/ui" as Local
import "plugin/ui/Overview.js" as Overview
import "plugin/ui/Health.js" as Health
import "plugin/ui/Product.js" as Product
import "plugin/ui/Tone.js" as Tone
import "plugin/ui/Units.js" as Units

GuiTest {
    id: test
    property int stage: 0
    property int ticks: 0
    property var firstSession
    property var firstPoint
    property int networkPoll
    property var recordingRevision
    property var savedTotal
    property var linkPositions
    property bool dismissed: false
    property int windowRequests: 0

    function versionLabels(words) {
        const base = "file:///test/build-" + Product.release + "-"
        const tag = "abcdef0123456789"
        const label = words.t("version.build").arg(Product.release).arg("abcdef01")
        return Product.version(words, base + tag + "/monitor.py") === label
            && Product.version(words, base + tag + "-123456789abc/monitor.py") === label
            && Product.version(words, base + tag + "-123456789abcdef0/monitor.py") === label
            && Product.version(words, base + "<b>other</b>/monitor.py") === Product.release
            && Product.version(words, base + tag + "/other/monitor.py") === Product.release
    }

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
        Loader {
            id: tile
            width: 1104
            height: 680
            active: false
            sourceComponent: Local.Desk {
                standalone: true
                strings: test.firstSessionWords
                onOpenWindow: test.windowRequests++
                onDismiss: test.dismissed = true
            }
        }
    }
    Local.CheckpointTimer {
        id: schedule
        enabled: false
        property int saves: 0
        onDue: ++saves
    }
    function checkSleepSchedule(near) {
        schedule.enabled = true
        const before = near - 229000
        schedule.plan(before)
        schedule.elapsed(before + 30000)
        if (schedule.saves || schedule.dueAt !== near) return false
        // Wake shortly before a month boundary. The timer would otherwise
        // wait until the next day and miss the last pre-midnight reading.
        schedule.elapsed(near - 29000)
        if (schedule.saves !== 1 || schedule.dueAt !== near) return false
        schedule.elapsed(near)
        if (schedule.saves !== 2 || schedule.dueAt !== near + 1250) return false
        schedule.elapsed(near + 1250)
        if (schedule.saves !== 3 || schedule.dueAt !== near + 301250) return false
        // A clock correction backwards must not strand the next deadline.
        schedule.elapsed(before)
        if (schedule.saves !== 4 || schedule.dueAt !== near) return false
        schedule.locked = true
        if (schedule.saves !== 5 || schedule.interval > 5000) return false
        schedule.reconnect.restart()
        schedule.locked = false
        if (schedule.saves !== 6 || schedule.reconnect.running) return false
        schedule.enabled = false
        schedule.elapsed(near + 1250)
        return !schedule.running && schedule.saves === 6
    }
    property var firstSessionWords
    property int overviewHeight: 0

    // Omarchy leaves the surface mapped during its closing animation. Check
    // every visible frame, including the instant before the opacity changes.
    FrameAnimation {
        id: fade
        property var popup: null
        property Item view: null
        property size dimensions
        property string page
        running: !!popup?.visible
        function checkClose(desk, dismiss) {
            const window = desk.QsWindow.window
            dimensions = Qt.size(window.contentWidth, window.contentHeight)
            page = desk.page
            view = desk
            dismiss()
            popup = window
            return !panel.opened && !panel.desk && !host.activePopout && stable()
        }
        function stable() {
            return !popup.visible || (view && view.page === page && !view.enabled && !view.session.ready
                && popup.contentWidth === dimensions.width && popup.contentHeight === dimensions.height)
        }
        onTriggered: if (!stable()) test.finish(false)
    }

    function literal(item) {
        if (item.text === "<b>lark</b>" && item.textFormat === Text.PlainText && item.visible) return true
        for (const child of item.children)
            if (literal(child)) return true
        return false
    }

    CloseTest { id: closeTest }
    Testing.TestEvent { id: pointerEvents }

    function checkGraphics(desk) {
        const session = desk.session
        const serial = session.serial
        session.meters = session.meters.concat([
            {kind: "gpu", key: "gpu:a", name: "Example A", value: 45, displays: 2, canListApps:true,
                facts: [["VRAM used", 12 * 1024 ** 3, "B"], ["VRAM total", 16 * 1024 ** 3, "B"], ["Fan", 47, "%"]]},
            {kind: "gpu", key: "gpu:b", name: "Example B", value: 0, displays: 0,
                facts: [["VRAM used", 0, "B"]]}
        ])
        desk.inspect("gpu:a")
        const expected = desk.strings.tn("gpu.driving", 2).arg("2")
        const memory = desk.strings.t("gpu.memoryUse").arg("12 GiB").arg("16 GiB")
        // Revealing a captured fan speed while paused must not start a live reading.
        if (!session.paused || session.gpuTechnical || !test.findVisible(desk, item => item.text === expected)
            || !test.findVisible(desk, item => item.text === memory)
            || !test.label(desk, "gpu.apps") || !test.label(desk, "gpu.memory") || !test.press(desk, "technicalDetails")
            || !session.gpuTechnical || session.serial !== serial || !test.label(desk, "Fan")
            || test.label(desk, "gpu.memory") || !test.label(desk, "VRAM total")) return false
        session.showGpuApps = true
        session.gpuReport = {key:"gpu:a", data:{partial:false, total:12, otherUsers:true, queryFailed:true,
            rows:[{name:"Example renderer", memory:1088 * 1024 ** 2, activity:23, members:1, partial:false}]}}
        if (!test.label(desk, "gpu.peak") || !test.findVisible(desk, item =>
            typeof item.text === "string" && item.text.includes("Example renderer"))) return false
        const report = test.findVisible(desk, item => typeof item.summary === "function" && item.report)
        if (!report || !report.summary().includes(desk.strings.t("gpu.shortened").arg("1").arg("12"))
            || !test.findVisible(report, item => item.text === "1.1 GiB")
            || !report.summary().includes(desk.strings.t("gpu.otherUsers"))
            || !report.summary().includes(desk.strings.t("gpu.queryFailed"))
            || report.summary().includes(desk.strings.t("gpu.partial"))) return false
        session.gpuReport = {key:"gpu:a", data:{total:1,
            rows:[{name:"Partial renderer", memory:1088 * 1024 ** 2, members:2, partial:true}]}}
        if (!report.summary().includes(desk.strings.t("gpu.partial"))
            || !test.findVisible(report, item => item.text === "≥ 1.0 GiB"
                && item.Accessible.name.includes(desk.strings.t("gpu.minimum").arg("1.0 GiB")))) return false
        desk.inspect("gpu:b")
        return !session.gpuTechnical && !session.showGpuApps && !session.gpuReport && !!test.label(desk, "gpu.secondary")
            && !test.label(desk, "gpu.memory") && !test.label(desk, "gpu.peak") && !test.label(desk, "gpu.apps")
    }

    function checkOverview(words) {
        const gpu = {kind: "gpu", key: "gpu:1", value: 100, facts: []}
        const meters = ["cpu", "memory", "disk"].map(kind =>
            ({kind, key: kind, facts: [["Pressure (10s)", 4.99, "%"]]}))
        meters.push({kind: "gpu", key: "gpu:0", facts: []}, gpu)
        if (Overview.label(gpu, meters, words) !== words.t("gpu.number").arg("2")
            || Overview.label(gpu, [gpu], words) !== words.t("gpu")
            || Units.memory(256 * 1024 ** 2) !== "256 MiB" || Units.memory(null) !== "—"
            || Units.friendly(500e9, "B") !== "500 GB"
            || Units.friendly(500e6, "B/s") !== "500 MB/s") return false
        if (Health.summary({status:"clear"}, words) !== words.t("health.clear")
            || Health.summary({status:"limited"}, words) !== words.t("health.limited")
            || Health.summary(null, words) !== words.t("health.checking")
            || Health.headline({reason:"heat"}, words) !== words.t("heatWarning")
            || Health.headline({reason:"space", value:500e6, name:"Archive"}, words)
                !== words.t("health.space").arg("500 MB").arg("Archive")) return false
        const fullness = (percent, available) => Overview.value({kind:"disk",
            volumes:[{home:true, percent, available}]}, words, false)
        if (fullness(99.88, 1.2e9) !== words.t("spaceFull").arg(">99%")
            || fullness(100, 0) !== words.t("spaceFull").arg("100%")
            || fullness(0.4, 996e9) !== words.t("spaceFull").arg("<1%")) return false
        return Overview.value(meters[0], words, true) === words.t("measure")
            && Overview.value(meters[0], words, false) === words.t("noReading")
            && Overview.value({kind: "gpu", value: null}, words, false) === words.t("noReading")
            && Overview.subtitle(meters[1], words) === words.t("noReading")
    }

    function checkStorage(desk) {
        const disk = desk.session.meters.find(m => m.kind === "disk")
        const words = desk.strings
        if (disk?.devices?.length !== 4 || disk.volumes[0].percent !== 75) return false
        const reordered = Object.assign({}, disk, {volumes: disk.volumes.slice().reverse()})
        if (Overview.value(disk, words, false) !== words.tn("storage.count", 4).arg("4")
            || Overview.subtitle(reordered, words) !== Overview.subtitle(disk, words)) return false
        // The bar label must agree with Overview even when the heading counts drives.
        const meters = desk.session.meters
        const volumes = disk.volumes.slice()
        volumes[0] = Object.assign({}, volumes[0], {percent:99.88, available:1.2e9, total:1e12})
        desk.session.meters = meters.map(m => m.kind === "disk" ? Object.assign({}, m, {volumes}) : m)
        const almostFull = findVisible(desk, item => item.text === words.t("spaceFull").arg(">99%"))
        desk.session.meters = meters
        if (!almostFull) return false
        const lookup = name => findVisible(desk, item => item.objectName === "storage-" + name)
        return disk.devices.every(d => lookup("drive-" + d.name))
            && lookup("status-sdb")?.text === words.t("storage.unmounted")
            && lookup("status-sdc")?.text === words.t("storage.locked")
            && lookup("volume-1")?.text.includes("Photos")
            && lookup("space-0")?.text === words.t("spaceFree")
                .arg(Units.friendly(8 * 1024 ** 3, "B")).arg(Units.friendly(32 * 1024 ** 3, "B"))
            && !!lookup("bar-1") && !!lookup("mount-hint") && !lookup("space-2")
    }

    function storageItem(desk, name) {
        return findVisible(desk, item => item.objectName === "storage-" + name)
    }

    function findVisible(item, matches) { return find(item, matches) }

    function label(desk, key) {
        const text = desk.strings.t(key)
        return findVisible(desk, item => item.text === text)
    }

    function oneMark(desk) {
        const mark = findVisible(desk, item => item instanceof Local.Horizon)
        return !!mark && mark.source.toString().endsWith("/assets/logo-dark.svg")
            && !findVisible(desk, item => item !== mark && item instanceof Local.Horizon)
    }

    function checkCursor(desk) {
        const rail = findVisible(desk, item => typeof item.choose === "function")
        const meters = desk.session.meters
        if (!rail || meters.length < 2) return false
        rail.currentIndex = 1
        // Reorder live rows without changing the count, then remove the focused one.
        desk.session.meters = [meters[1], meters[0]].concat(meters.slice(2))
        const followed = rail.currentIndex === 0
        desk.session.meters = meters.filter(m => m.key !== meters[1].key)
        rail.choose()
        const ignored = desk.page === "overview" && rail.currentIndex === -1
        desk.session.meters = meters
        return followed && ignored
    }

    function checkRollingSamples(session) {
        // Keep the exact five-minute boundary, ignore a rapid second request,
        // then simulate a long sleep without advancing the test clock.
        const data = []
        for (let i = 0; i <= 600; ++i)
            data.push({at:i / 2, time:0, values:{memory:75}})
        session.points = data
        const packet = {meters:session.meters, uptime:session.uptime, trends:session.trends, at:300.25}
        session.record(packet)
        if (session.points !== data) return false
        packet.at = 300.5
        session.record(packet)
        if (session.points.length !== 601 || session.points[0].at !== 0.5
            || session.points[600].values.memory !== 75 || data[0].at !== 0) return false
        packet.at = 312
        session.record(packet, true)
        const next = session.points
        if (!next[next.length - 1].afterGap || next[next.length - 2].at !== 300.5
            || next[next.length - 1].values.memory !== 75) return false
        packet.at = 613
        packet.afterGap = true
        session.record(packet)
        return session.points.length === 1 && session.points[0].at === 613 && session.points[0].afterGap
    }

    // Return the same targets and recording revision after sleep. The gap
    // itself must invalidate prompts before the new readings are bound.
    function checkGap(session) {
        let metersGuarded = false, tasksGuarded = !session.listing
        function observeMeters() { metersGuarded = session.pausePending }
        function observeTasks() { tasksGuarded = session.pausePending }
        session.metersChanged.connect(observeMeters)
        session.tasksChanged.connect(observeTasks)
        session.sentOp = "tick"
        session.receive(JSON.stringify({seq:session.serial, afterGap:true, meters:session.meters, jobs:session.tasks,
            at:session.points[session.points.length - 1].at + 1, uptime:session.uptime,
            trends:session.trends, health:session.health}))
        session.metersChanged.disconnect(observeMeters)
        session.tasksChanged.disconnect(observeTasks)
        return metersGuarded && tasksGuarded && !session.pausePending && !session.failed
    }

    function checkPollIntervals(session) {
        session.intervalMs = 5000
        const jobs = {jobs:{rows:[{pid:731, cpu:null}]}}
        const services = {jobs:{rows:[], services:{rows:[{cpu:null}]}}}
        const startup = {jobs:{startup:{entries:[]}, rows:[]}}
        const tracking = {apps:{}}
        const warming = {networkApps:{warming:true}}
        // The real helper has already sent the first Tasks baseline. Neither
        // a static clock nor all-new processes should keep the fast timer.
        return session.pollInterval(jobs) === 5000
            && session.pollInterval({jobs:{rows:[{pid:732}]}}) === 5000
            && session.pollInterval(startup) === 5000
            && session.pollInterval(jobs) === 550 && session.pollInterval(jobs) === 5000
            && session.pollInterval(jobs, true) === 550 && session.pollInterval(jobs) === 5000
            && session.pollInterval(services) === 5000 && session.pollInterval(startup) === 5000
            && session.pollInterval(services) === 550 && session.pollInterval(services) === 5000
            && session.pollInterval(startup) === 5000
            && session.pollInterval({jobs:{rows:[], services:{rows:[{cpu:0}]}}}) === 5000
            && session.pollInterval(tracking) === 550 && session.pollInterval(tracking) === 5000
            && session.pollInterval(warming) === 550 && session.pollInterval(warming) === 5000
    }

    function pinHint(desk) {
        const pinned = desk.strings.t("graph.pinned")
        return findVisible(desk, item => (item.label === pinned && item.keyText === "Esc")
            || (typeof item.text === "string" && item.text.startsWith(pinned + " · ")))
    }

    function checkLinks(desk, page) {
        const title = findVisible(desk, item => item.objectName === "pageTitle")
        if (!title) return false
        const positions = [title.mapToItem(desk, 0, 0).x]
        for (const key of ["overview", "tasks", "insights"]) {
            const link = findVisible(desk, item => item.objectName === "nav-" + key)
            if (!link || link.current !== (key === page) || link.width < link.implicitWidth - 1) return false
            const point = link.mapToItem(desk, 0, 0)
            positions.push(point.x, point.y, link.width)
        }
        if (!linkPositions) linkPositions = positions
        return positions.every((x, i) => Math.abs(x - linkPositions[i]) <= 1)
    }

    function checkTheme() {
        const paper = Qt.rgba(1, 1, 1, 1), ink = Qt.rgba(.1, .1, .1, 1)
        const faint = Qt.rgba(1, .87, .6, 1)
        const selected = Qt.tint(paper, Tone.selection(ink, paper, ink))
        return Tone.contrast(ink, selected) >= 4.5
            && Tone.contrast(Tone.accent(ink, selected, faint), selected) >= 4.5
            && Qt.colorEqual(Tone.accent(paper, ink, faint), faint)
    }

    function checkTransfers(desk) {
        const session = desk.session
        const points = session.points
        if (!points.some(p => Number.isFinite(p.values.Download) && Number.isFinite(p.values.Upload)
            && Number.isFinite(p.values.Read) && Number.isFinite(p.values.Write))) return false
        const timestamp = Date.now()
        session.points = [
            {at:11, time:timestamp - 2000, values:{network:651, Download:520, Upload:131}},
            {at:13, time:timestamp, values:{network:818, Download:640, Upload:178}}
        ]
        const chart = findVisible(desk, item => item.channel === "network" && item.ready)
        if (!chart || !press(desk, "Upload") || !chart.rate || chart.high !== 178) return false
        chart.select(0)
        if (chart.value !== 131 || !findVisible(desk, item => item.text === "520 B/s")) return false
        if (!press(desk, "Download") || chart.high !== 640 || chart.pinned) return false
        if (!press(desk, "graph.combined") || chart.high !== 818) return false
        session.points = points
        return true
    }

    function checkDiskLeaders(desk) {
        const session = desk.session, words = desk.strings, points = session.points
        session.points = [
            {at:11, values:{disk:800, Read:720, Write:80}, apps:{io:{name:"Studio", value:675, partial:true}}},
            {at:13, values:{disk:610, Read:510, Write:100}, leaders:{io:{name:"worker", value:450}}}
        ]
        const chart = findVisible(desk, item => item.channel === "Write" && item.ready)
        if (!chart) return false
        chart.select(0)
        const app = words.t("graph.diskApp").arg("Studio").arg(words.t("work.partialTotal").arg("675 B/s"))
        if (!findVisible(desk, item => item.text === app) || !chart.Accessible.description.includes(app)) return false
        chart.select(1)
        const process = words.t("graph.diskProcess").arg("worker").arg("450 B/s")
        if (!findVisible(desk, item => item.text === process) || !chart.Accessible.description.includes(process))
            return false
        if (!press(desk, "graph.combined") || chart.pinned) return false
        chart.select(1)
        if (!chart.Accessible.description.includes(words.t("atTime").arg("worker").arg("450 B/s"))) return false
        chart.pinned = null
        session.points = points
        return true
    }

    function checkBoundaries(desk) {
        const session = desk.session, words = desk.strings
        const table = findVisible(desk, item => item instanceof Local.TrafficHistory)
        if (!table) return false
        const original = session.meters, pair = [4096, 2048]
        const sample = {day:"2025-01-31", today:[100, 50], month:[4396, 2198], total:[4396, 2198],
            partialToday:true, partialMonth:false, partialTotal:false, unassignedToday:pair,
            days:["2025-01-31", "2025-01-30"].map((date, i) => ({
                date, download:100 * (i + 1), upload:50 * (i + 1), partial:true, unassigned:pair
            })), months:[]}
        const show = history => {
            session.meters = original.map(m => m.kind === "network" ? Object.assign({}, m, {history}) : m)
        }
        const partial = words.t("traffic.partial").arg(words.t("traffic.today"))
        try {
            show(sample)
            const cell = label(desk, "traffic.today")
            if (!cell || !cell.activeFocusOnTab || !cell.Accessible.description.includes(Units.number(pair[0], 0))
                || table.boundaryNote !== words.t("traffic.midnight").arg(table.transferNote(pair))) return false
            table.period = "days"
            if (table.rows.length !== 2 || table.rows.some(r => r.gap || r.unknown)
                || table.boundaryNote !== words.t("traffic.betweenDays")
                || !findVisible(table, item => item.text === words.t("traffic.marked").arg(table.rows[1].label)))
                return false
            table.period = "totals"
            show(Object.assign({}, sample, {partialMonth:true, unassignedMonth:pair}))
            if (table.boundaryNote !== words.t("traffic.monthChange").arg(table.transferNote(pair))) return false
            show(Object.assign({}, sample, {gapToday:true}))
            if (!findVisible(table, item => item.text === partial) || !table.boundaryNote) return false
            show(Object.assign({}, sample, {unassignedToday:null}))
            if (!findVisible(table, item => item.text === partial) || !table.rows[1].unknown
                || table.boundaryNote) return false
            show(null)
            return !table.boundaryNote && table.rows.length === 1
        } finally {
            table.period = "totals"
            session.meters = original
        }
    }

    function press(desk, key) {
        const text = desk.strings.t(key)
        const button = findVisible(desk, item => item.text === text && typeof item.clicked === "function")
        if (!button?.enabled) return false
        button.clicked()
        return true
    }

    // Let the layout and scroll position settle between opening and closing.
    property int memoryStep: 0
    function checkMemoryControls(desk, step) {
        const view = findVisible(desk, item => item instanceof Local.Details)
        const tasks = label(desk, "inspect.memory")
        const tracking = label(desk, "graph.trackApps")
        const expanded = step === 1
        const toggle = label(desk, expanded ? "hideTechnicalDetails" : "technicalDetails")
        if (!view || !(tasks instanceof Local.Press) || !(tracking instanceof Local.Setting)
            || !(toggle instanceof Local.Press) || !toggle.enabled || !toggle.Accessible.expandable
            || toggle.Accessible.expanded !== expanded || tasks.nextItemInFocusChain(true) !== tracking
            || !!label(desk, "Swap used") !== expanded || tracking.nextItemInFocusChain(true) !== toggle) return false
        const box = item => item.mapToItem(view, 0, 0, item.width, item.height)
        const a = box(tasks), b = box(tracking)
        if (tasks.implicitWidth + tracking.implicitWidth + view.gap <= view.width - 2 * view.gap) {
            const centers = (a.y + a.height / 2) - (b.y + b.height / 2)
            if (Math.floor(Math.abs(centers)) || a.x + a.width > b.x
                || Math.round(b.x + b.width) !== Math.round(view.width - view.gap)) return false
        } else if (b.y < a.y + a.height) return false
        if (box(toggle).y <= Math.max(a.y + a.height, b.y + b.height)
            || toggle.contentItem.implicitWidth > toggle.availableWidth + 1) return false
        // Keep the basic figures on a single row, even in the narrow tile.
        const values = ["Used", "Available", "Total"].map(key => label(desk, key))
        if (values.some(item => !item || box(item).y !== box(values[0]).y)) return false
        for (const key of ["low", "mean", "peak"]) {
            const caption = label(desk, key)
            if (!caption || caption.truncated || box(caption).x < 0) return false
        }
        if (step === 0) {
            toggle.forceActiveFocus()
            view.reveal(toggle)
        }
        if (!toggle.inView()) return false
        if (step < 2) toggle.clicked()
        return true
    }

    // All requests in this fixture go to simulated drives or disposable history.
    // Exercise a keyboard scroll and then clipping without a focus change (e.g.
    // a wheel scroll). A hidden activation may reveal but must never submit.
    function confirmAfterScroll(desk, button) {
        const view = findVisible(desk, item => item instanceof Local.Details)
        if (!view || !button?.enabled) return false
        button.forceActiveFocus()
        view.reveal(button)
        if (!button.inView()) return false
        view.scrollByKey(view.contentHeight)
        if (!button.inView() && button.activeFocus) return false
        button.forceActiveFocus()
        view.reveal(button)
        // Make clipping deterministic even when the test display is tall.
        view.contentY = button.mapToItem(view.contentItem, 0, button.height).y + 1
        if (button.inView()) return false
        button.clicked()
        if (desk.session.driveAction || desk.session.trendChange || !button.inView()) return false
        button.clicked()
        return true
    }

    function finish(success) {
        poll.stop()
        console.log(success ? "PANEL_PASS" : "PANEL_FAIL step " + stage)
        Qt.quit()
    }

    Timer {
        id: poll
        running: true
        repeat: true
        interval: 100
        onTriggered: {
            const desk = panel.desk
            const session = desk?.session
            const network = session?.meters.find(m => m.key === "network")
            if (++test.ticks > 175 || session?.failed) return test.finish(false)
            switch (test.stage) {
            case 0:
                if (panel.opened || desk) return test.finish(false)
                panel.open()
                break
            case 1:
                if (!session?.meters.length || !session.points.length) return
                if (desk.page !== "overview" || session.tasks) return test.finish(false)
                // The private display can have no keyboard. Both focus scopes
                // must still be ready for Escape before the first click.
                if (!desk.focus || !desk.parent.focus) return test.finish(false)
                if (!test.oneMark(desk) || !test.checkCursor(desk)) return test.finish(false)
                if (!test.checkOverview(desk.strings) || !test.checkTheme()) return test.finish(false)
                test.firstSessionWords = desk.strings
                if (!closeTest.run(desk.strings)) return test.finish(false)
                test.firstSession = session
                // Simulate an already confirmed wait without a wall-clock sleep.
                session.health = {status:"attention", issues:[{reason:"waitCpu", target:"cpu", value:6.2}], missing:[]}
                const warning = test.findVisible(desk, item => item.target === "cpu" && item.actionable)
                if (!warning || warning.description !== desk.strings.t("wait.cpu")) return test.finish(false)
                warning.activate()
                if (!test.label(desk, "health.tip.waitCpu")) return test.finish(false)
                break
            case 2:
                if (desk?.page !== "detail" || desk.selected !== "cpu" || test.firstSession !== session) return test.finish(false)
                if (!test.oneMark(desk)) return test.finish(false)
                if (test.label(desk, "cores") || !test.press(desk, "technicalDetails"))
                    return test.finish(false)
                break
            case 3:
                if (!test.label(desk, "cores") || !test.label(desk, "hideTechnicalDetails"))
                    return test.finish(false)
                desk.inspect("memory")
                break
            case 4:
                if (desk?.page !== "detail" || test.firstSession !== session) return test.finish(false)
                if (!test.checkLinks(desk, "overview")) return test.finish(false)
                if (!test.findVisible(desk, item => item.channel === "memory" && item.technical === false))
                    return test.finish(false)
                if (session.points.length < 2 || session.waiting) return
                const graph = test.findVisible(desk, item => item.channel === "memory" && item.ready)
                if (!graph || graph.nearest(graph.xAt(graph.start)).at !== graph.start) return test.finish(false)
                const last = graph.end
                graph.opacity = 0
                if (graph.series.length || graph.readings.length) return test.finish(false)
                graph.opacity = 1
                if (!graph.ready || graph.end !== last || graph.high !== 75) return test.finish(false)
                if (session.trackApps) {
                    if (!session.points[session.points.length - 1].apps) return
                    if (!test.findVisible(desk, item => typeof item.text === "string" && item.text.includes("Reader"))
                        || !test.label(desk, "graph.memoryHint")) return test.finish(false)
                    graph.select(0)
                    if (!test.label(desk, "graph.notTracked")) return test.finish(false)
                    panel.show("tasks")
                    break
                }
                graph.select(graph.series.length - 1)
                if (graph.pinned?.at !== graph.end || graph.value !== 75 || !test.pinHint(desk))
                    return test.finish(false)
                graph.step(-1)
                if (!(graph.pinned?.at < graph.end)) return test.finish(false)
                graph.pinned = null
                if (test.pinHint(desk)) return test.finish(false)
                if (!test.press(desk, "graph.trackApps") || !session.trackApps) return test.finish(false)
                return
            case 5:
                if (!session?.tasks) return
                if (!test.checkLinks(desk, "tasks")) return test.finish(false)
                if (session.trackApps) return test.finish(false)
                if (desk.page !== "tasks" || session !== test.firstSession || session.tasks.count !== 1)
                    return test.finish(false)
                if (session.query.mode !== "apps" || test.label(desk, "work.pid") || test.label(desk, "work.user"))
                    return test.finish(false)
                const group = session.tasks.rows[0]
                if (!group.group || !group.background || group.members !== 2 || group.canEnd || test.literal(desk))
                    return test.finish(false)
                const memorySort = test.findVisible(desk, item => item instanceof Local.TaskHeading && item.field === "memory")
                if (!memorySort) return test.finish(false)
                memorySort.sort()
                if (!memorySort.current || session.query.asc) return test.finish(false)
                session.change({ selected: group.key })
                break
            case 6:
                if (!session.tasks.detail || session.waiting) return
                if (!test.label(desk, "work.background")
                    || !test.press(desk, "work.showProcesses")) return test.finish(false)
                break
            case 7:
                if (session.tasks.count !== 3 || session.waiting) return
                const children = session.tasks.rows.slice(1)
                if (!children.every(row => row.child && row.background) || children[0].pid !== 732
                    || children[1].pid !== 731 || !test.literal(desk)) return test.finish(false)
                session.paused = true
                if (session.sentOp !== "checkpoint" || !session.waiting) return test.finish(false)
                test.firstPoint = session.points[0].at
                session.change({ search: "lark", selected: children[0].key, expanded: "" })
                break
            case 8:
                if (session.tasks.count !== 1 || !session.tasks.detail || !test.literal(desk)) return
                if (session.tasks.detail.pid !== 732 || !session.paused || session.points[0].at !== test.firstPoint)
                    return test.finish(false)
                if (test.label(desk, "work.threads") || !test.press(desk, "showDetails"))
                    return test.finish(false)
                break
            case 9:
                if (!test.label(desk, "work.threads") || !session.paused || session.points[0].at !== test.firstPoint)
                    return test.finish(false)
                session.checkpoint()
                if (!session.waiting || session.sentOp !== "checkpoint") return test.finish(false)
                session.paused = false
                break
            case 10:
                if (!session.points.length || session.points[0].at <= test.firstPoint) return
                session.change({ search: "", selected: "", mode: "apps" })
                break
            case 11:
                if (session.waiting || session.tasks.detail || session.sentRevision !== session.revision) return
                if (session.query.selected || session.tasks.count !== 1 || !session.tasks.rows[0].group
                    || !test.press(desk, "work.processes")) return test.finish(false)
                break
            case 12:
                if (session.waiting) return
                if (session.query.mode !== "processes" || !test.label(desk, "work.pid") || session.tasks.count !== 2)
                    return test.finish(false)
                desk.back()
                break
            case 13:
                if (desk?.page === "detail") desk.back()
                break
            case 14:
                if (desk?.page !== "overview" || session.tasks) return test.finish(false)
                host.sessionLocked = true
                break
            case 15:
                panel.show("tasks")
                if (panel.opened || panel.desk) return test.finish(false)
                host.sessionLocked = false
                panel.open()
                break
            case 16:
                if (!session?.meters.length) return
                if (desk.page !== "overview" || session === test.firstSession || session.tasks)
                    return test.finish(false)
                panel.show("tasks")
                break
            case 17:
                if (!session?.tasks) return
                if (desk.page !== "tasks" || session.query.mode !== "apps") return test.finish(false)
                desk.inspect("network")
                break
            case 18:
                if (network?.history === undefined || session.waiting) return
                if (test.label(desk, "graph.trackApps")) return test.finish(false)
                if (!network.history?.days?.length || !network.history.months?.length) return test.finish(false)
                if (session.points.length < 2 || network.history.today[0] <= network.history.days[0].download) {
                    session.dispatch("tick")
                    return
                }
                session.paused = true
                if (!test.checkTransfers(desk) || !test.checkBoundaries(desk)) return test.finish(false)
                if (!network.session?.started || !network.history?.started
                    || !test.label(desk, "traffic.totals")?.selected || !test.label(desk, "traffic.months")
                    || !test.label(desk, "traffic.today") || !test.label(desk, "traffic.month")
                    || !test.label(desk, "traffic.downloaded") || !test.label(desk, "traffic.uploaded")
                    || !test.press(desk, "traffic.days")) return test.finish(false)
                break
            case 19:
                const days = test.findVisible(desk, item => item.period === "days" && item.records)
                if (!session.paused || days?.rows[0].download !== network.history.today[0]) return test.finish(false)
                if (days.viewportHeight >= 440 && days.pageSize < 7) return test.finish(false)
                if (!test.label(desk, "traffic.days")?.selected || !test.findVisible(desk, item => typeof item.text === "string" && item.text.startsWith(desk.strings.t("traffic.observed")))
                    || !test.findVisible(desk, item => item.text === Qt.formatDate(
                        new Date(network.history.started * 1000), "d MMM yyyy"))
                    || !test.press(desk, "traffic.months")) return test.finish(false)
                break
            case 20:
                const months = test.findVisible(desk, item => item.period === "months" && item.records)
                if (!session.paused || months?.rows[0].download !== network.history.month[0]) return test.finish(false)
                if (!test.label(desk, "traffic.months")?.selected || test.label(desk, "traffic.today")
                    || !test.findVisible(desk, item => item.text === Qt.formatDate(
                        new Date(network.history.started * 1000), "MMM yyyy"))
                    || !test.press(desk, "traffic.totals")) return test.finish(false)
                break
            case 21:
                if (!test.label(desk, "traffic.totals")?.selected || !test.label(desk, "traffic.today")
                    || test.findVisible(desk, item => typeof item.text === "string" && item.text.startsWith(desk.strings.t("traffic.observed")))) return test.finish(false)
                desk.inspect("disk")
                break
            case 22:
                if (!test.checkStorage(desk)) return test.finish(false)
                if (!test.press(desk, "Write") || !test.findVisible(desk, item => item.channel === "Write" && item.rate))
                    return test.finish(false)
                if (!test.checkDiskLeaders(desk) || !test.checkGraphics(desk)) return test.finish(false)
                if (!test.press(desk, "insights")) return test.finish(false)
                break
            case 23:
                if (!session.insights || session.waiting) return
                if (!test.checkLinks(desk, "insights") || !test.label(desk, "health.title"))
                    return test.finish(false)
                if (!Number.isFinite(session.insights.at) || session.incidents[0]?.path !== "/build.slice"
                        || session.incidents[0]?.pressure !== 8.2)
                    return test.finish(false)
                desk.showBy("memory", session.incidents[0].path, session.incidents[0].name)
                break
            case 24:
                if (!session.tasks || session.waiting) return
                if (session.tasks.count !== 1 || session.tasks.rows[0].pid !== 731) return test.finish(false)
                desk.back()
                break
            case 25: {
                if (desk?.page !== "insights") return test.finish(false)
                if (!session.insights || session.waiting) return
                if (!test.findVisible(desk, item => item.text === desk.strings.t("work.processCount").arg("2")))
                    return test.finish(false)
                if (!test.label(desk, "computer.boot") || !test.label(desk, "memory")
                    || test.label(desk, "Kernel") || !test.press(desk, "technicalDetails"))
                    return test.finish(false)
                const lastReport = session.insights
                session.background = true
                session.background = false
                if (!session.resumePending || session.insights !== lastReport) return test.finish(false)
                const stale = test.findVisible(desk, item => item.text === desk.strings.t("viewTasks"))
                if (!stale || stale.enabled || test.findVisible(desk, item => item.target === "732:77" && item.actionable))
                    return test.finish(false)
                stale.clicked()
                if (desk.page !== "insights") return test.finish(false)
                break
            }
            case 26:
                if (session.waiting || session.resumePending) return
                if (!test.findVisible(desk, item => item.dataNow === session.insights && item.readings === 1))
                    return test.finish(false)
                if (!test.label(desk, "Kernel") || !test.press(desk, "hideTechnicalDetails"))
                    return test.finish(false)
                const leader = test.findVisible(desk, item => item.target === "732:77" && item.actionable)
                if (!leader || !leader.description.includes("<b>lark</b>")) return test.finish(false)
                session.change({limit: 1})
                leader.activate()
                break
            case 27:
                if (!session.tasks || session.waiting) return
                if (desk.page !== "tasks" || session.query.sort !== "memory" || session.query.asc
                    || session.query.mode !== "processes" || session.query.scope || session.query.mine
                    || session.tasks.detail?.key !== "732:77" || !session.tasks.detail.visible)
                    return test.finish(false)
                session.dispatch("tick")
                break
            case 28:
                if (session.waiting || session.sentRevision !== session.revision) return
                if (session.query.limit === 1) {
                    if (session.tasks?.offset !== 1 || !session.tasks.detail?.visible) return
                    if (session.tasks.rows[0]?.key !== "732:77" || session.query.selected !== "732:77")
                        return test.finish(false)
                    // Request a page that no longer exists. The next refresh
                    // should start on the page the helper actually returned.
                    session.change({limit:50, offset:50, selected:""})
                    return
                }
                if (session.tasks.offset !== 0 || session.query.offset !== 0 || session.query.selected)
                    return test.finish(false)
                desk.back()
                break
            case 29:
                if (desk.page !== "insights") return test.finish(false)
                if (!session.insights || session.waiting) return
                session.paused = true
                if (test.findVisible(desk, item => item.target === "732:77" && item.actionable)) return test.finish(false)
                desk.showBy("memory")
                break
            case 30:
                if (!session.tasks || session.waiting) return
                session.lastWindows = {items:[{pid:732, app:"org.example.Reader"}], limited:true}
                session.change({limit:50, selected:"", mode:"apps"})
                break
            case 31:
                if (session.waiting || session.revision !== session.sentRevision) return
                const reader = session.tasks.rows.find(row => row.displayName === "Reader")
                if (!reader || !test.label(desk, "work.windowsLimited")) return test.finish(false)
                session.change({selected:reader.key})
                break
            case 32:
                if (session.waiting || !session.tasks.detail) return
                if (session.tasks.detail.pss || test.label(desk, "work.memoryShare")
                    || !test.press(desk, "showDetails") || !test.press(desk, "work.memoryShare"))
                    return test.finish(false)
                desk.width = 430
                desk.height = 320
                break
            case 33:
                if (session.waiting || session.revision !== session.sentRevision) return
                const inspector = test.findVisible(desk, item => item.detailsOpen && item.selectedKey)
                const table = test.findVisible(desk, item => item instanceof ListView && !item.keyNavigationEnabled
                    && item.count === session.tasks.rows.length)
                const first = table?.itemAtIndex(0)
                if (!inspector || inspector.contentHeight <= inspector.height || !first
                    || first.itemRow.key !== session.tasks.rows[0].key || table.height < 2 * first.height)
                    return test.finish(false)
                if (session.tasks.detail?.pss?.bytes !== 155 * 1024) return test.finish(false)
                const partialShare = {bytes:1088 * 1024 ** 2, measured:1, total:2}
                session.tasks = Object.assign({}, session.tasks, {
                    detail:Object.assign({}, session.tasks.detail, {pss:partialShare})
                })
                const lowerBound = desk.strings.t("work.pssPartial").arg("1.0 GiB").arg("1").arg("2")
                if (!test.findVisible(inspector, item => item.text === lowerBound)
                    || !test.press(desk, "hideDetails")
                    || session.query.pss) return test.finish(false)
                desk.inspect("network")
                break
            case 34:
                if (session.waiting) return
                if (!network.recording || !network.history?.total) return test.finish(false)
                const view = test.findVisible(desk, item => item.channel === "network" && item.reveal)
                view.reveal(test.label(desk, "traffic.save"))
                break
            case 35:
                if (session.waiting) return
                // Send actual pointer events to this private test window. The
                // refresh begins after press and is still running at release.
                const stop = test.label(desk, "traffic.save")
                if (!stop.checked || !pointerEvents.mousePress(stop, stop.width / 2, stop.height / 2, Qt.LeftButton, 0, 0))
                    return test.finish(false)
                session.dispatch("tick")
                if (!session.waiting || !stop.enabled || !pointerEvents.mouseRelease(
                    stop, stop.width / 2, stop.height / 2, Qt.LeftButton, 0, 0) || !session.historyChange)
                    return test.finish(false)
                break
            case 36:
                if (session.waiting) return
                if (network.recording !== false || test.label(desk, "traffic.save").checked || !network.history?.total || !test.label(desk, "traffic.stopped")
                    || test.label(desk, "traffic.unavailable") || !test.press(desk, "traffic.days"))
                    return test.finish(false)
                test.savedTotal = network.history.total[0]
                session.dispatch("tick")
                break
            case 37:
                if (session.waiting) return
                const stopped = test.findVisible(desk, item => item.period === "days" && item.records)
                if (!stopped || stopped.rows[0].download !== test.savedTotal || !test.press(desk, "traffic.months")
                    || stopped.rows[0].download !== test.savedTotal || !test.press(desk, "traffic.totals")
                    || !test.press(desk, "traffic.save")) return test.finish(false)
                break
            case 38:
                if (session.waiting) return
                if (!network.recording || !test.label(desk, "traffic.save").checked || network.history?.total[0] !== test.savedTotal
                    || !network.history?.partial || !test.label(desk, "traffic.months")
                    || !test.findVisible(desk, item => item.text === desk.strings.t("traffic.partial")
                        .arg(desk.strings.t("traffic.today"))))
                    return test.finish(false)
                session.dispatch("tick")
                if (!test.press(desk, "pause")) return test.finish(false)
                break
            case 39:
                if (session.waiting) return
                if (!session.paused || session.historyChange) return test.finish(false)
                if (!desk.tuning) { desk.toggleOptions(); return }
                // DesktopEntries loads asynchronously on first use.
                if (!desk.windowAvailable) return
                if (panel.moduleName !== "starbay.systems" || !test.versionLabels(desk.strings)
                    || !test.findVisible(desk, item => item.objectName === "openWindow")
                    || !test.findVisible(desk, item => item.text === "Systems " + Product.release)) return test.finish(false)
                desk.back()
                if (desk.tuning || desk.page !== "detail") return test.finish(false)
                panel.close()
                break
            case 40:
                if (panel.opened || panel.desk || host.activePopout) return test.finish(false)
                tile.active = true
                break
            case 41:
                if (!tile.item.session.meters.length) return
                if (!tile.item.splitOverview) return test.finish(false)
                tile.item.inspect("memory")
                tile.item.session.trackApps = true
                tile.item.session.dispatch("tick")
                tile.item.session.dismiss()
                break
            case 42:
                if (tile.item.session.waiting || tile.item.session.points.length < 2) return
                if (test.dismissed || tile.item.summary !== (test.memoryStep < 3) || !tile.item.session.trackApps
                    || tile.item.channel !== "memory" || !test.checkMemoryControls(tile.item, test.memoryStep % 3))
                    return test.finish(false)
                if (++test.memoryStep === 3) tile.width = 460
                if (test.memoryStep < 6) return
                tile.item.go("tasks")
                tile.width = 1104
                break
            case 43:
                tile.item.back()
                if (!tile.item.splitOverview || tile.item.channel !== "memory") return test.finish(false)
                tile.item.inspect("network")
                const rail = test.findVisible(tile.item, item => typeof item.choose === "function")
                if (!rail || rail.session.meters[rail.currentIndex]?.key !== "network") return test.finish(false)
                tile.item.back()
                if (tile.item.channel !== "cpu" || rail.currentIndex !== 0) return test.finish(false)
                if (!test.press(tile.item, "graph.trackApps") || !tile.item.session.trackApps) return test.finish(false)
                tile.width = 440
                tile.height = 380
                tile.item.toggleOptions()
                break
            case 44:
                if (tile.item.summary || !tile.item.session.trackApps || tile.item.channel !== "cpu")
                    return test.finish(false)
                const hint = test.findVisible(tile.item, item => item.text === tile.item.strings.t("options.hint"))
                if (!tile.item.optionsPage || !hint || hint.truncated || !test.press(tile.item, "options.done")
                    || tile.item.tuning || tile.item.channel !== "cpu" || !tile.item.session.trackApps)
                    return test.finish(false)
                tile.height = 680
                tile.item.toggleOptions()
                if (tile.item.optionsPage || test.label(tile.item, "openWindow")) return test.finish(false)
                // Exercise the action on a receiver that only counts requests.
                tile.item.standalone = false
                if (test.label(tile.item, "openWindow")) return test.finish(false)
                tile.item.windowAvailable = true
                if (!test.press(tile.item, "openWindow") || test.windowRequests !== 1) return test.finish(false)
                tile.active = false
                panel.open()
                break
            case 45:
                if (!session?.meters.length) return
                desk.inspect("disk")
                break
            case 46: {
                if (session.waiting) return
                const confirm = test.storageItem(desk, "confirm")
                if (confirm) {
                    if (!test.confirmAfterScroll(desk, confirm) || session.driveAction?.op !== "mount"
                            || session.canPause || !test.storageItem(desk, "pending")) return test.finish(false)
                    break
                }
                const health = test.storageItem(desk, "health-toggle-nvme0n1")
                if (!health?.enabled || !test.storageItem(desk, "health-nvme0n1")?.text.includes("41")
                    || test.storageItem(desk, "health-sda")?.text.includes("°C")
                    || !test.storageItem(desk, "health-sda")?.text.includes(desk.strings.t("driveHealth.stale"))
                    || !test.label(desk, "driveHealth.backup") || test.storageItem(desk, "health-toggle-sdc"))
                    return test.finish(false)
                health.clicked()
                if (!test.storageItem(desk, "health-report-nvme0n1")?.text.includes("NVMe")
                    || test.storageItem(desk, "health-wear-nvme0n1")?.value !== "7%") return test.finish(false)
                health.clicked()
                const mount = test.storageItem(desk, "mount-sdb2")
                if (!mount?.enabled || test.storageItem(desk, "mount-sdc") || test.storageItem(desk, "unmount-nvme0n1"))
                    return test.finish(false)
                mount.clicked()
                if (!test.storageItem(desk, "target")?.text.includes("/dev/sdb2")
                        || test.storageItem(desk, "cancel")?.nextItemInFocusChain(true)?.objectName !== "storage-confirm")
                    return test.finish(false)
                desk.back()
                if (test.storageItem(desk, "prompt") || session.driveAction || desk.channel !== "disk")
                    return test.finish(false)
                mount.clicked()
                if (!test.checkGap(session) || test.storageItem(desk, "confirm") || session.driveAction)
                    return test.finish(false)
                test.storageItem(desk, "mount-sdb2").clicked()
                const old = session.meters
                session.meters = old.map(m => m.kind === "disk"
                    ? Object.assign({}, m, {devices:m.devices.filter(d => d.name !== "sdb")}) : m)
                if (test.storageItem(desk, "confirm") || session.driveAction) return test.finish(false)
                session.meters = old
                test.storageItem(desk, "mount-sdb2").clicked()
                return // Let the confirmation and its viewport finish layout.
            }
            case 47: {
                if (session.driveAction || session.waiting) return
                const confirm = test.storageItem(desk, "confirm")
                if (confirm) {
                    if (!test.confirmAfterScroll(desk, confirm) || session.driveAction?.op !== "unmount")
                        return test.finish(false)
                    break
                }
                if (session.driveResult?.message !== "storage.mounted" || !session.refreshTicket
                        || !test.storageItem(desk, "unmount-sdb2") || test.storageItem(desk, "mount-sdb2")
                        || !test.storageItem(desk, "space-2")
                        || !test.storageItem(desk, "result")?.text.includes(desk.strings.t("storage.mounted")))
                    return test.finish(false)
                test.storageItem(desk, "unmount-sda1").clicked()
                if (!test.label(desk, "storage.closeFiles")) return test.finish(false)
                return
            }
            case 48:
                if (session.driveAction || session.waiting) return
                if (session.driveResult?.message !== "storage.busy" || !session.canPause) return test.finish(false)
                session.togglePause()
                if (test.storageItem(desk, "unmount-sda1")?.enabled) return test.finish(false)
                const near = new Date(2026, 11, 31, 23, 59, 59).getTime()
                if (schedule.running || schedule.delay(near - 600000) !== 300000
                        || schedule.delay(near - 3000) !== 3000 || schedule.delay(near) !== 1250
                        || schedule.delay(near + 1001) !== 300000
                        || !test.checkSleepSchedule(near)) return test.finish(false)
                test.firstPoint = session.points[0].at
                break
            case 49:
                if (session.waiting) return
                if (!session.paused || session.sentOp !== "checkpoint" || session.points[0].at !== test.firstPoint)
                    return test.finish(false)
                session.togglePause()
                desk.inspect("memory")
                break
            case 50: {
                if (session.waiting) return
                const ranges = test.findVisible(desk, item => item.objectName === "trend-ranges")
                if (!ranges?.enabled || session.trends?.recording !== false) return test.finish(false)
                ranges.changed("3600")
                break
            }
            case 51:
                if (session.waiting) return
                if (session.trendData?.rows.length !== 60 || !test.label(desk, "trends.off"))
                    return test.finish(false)
                session.dispatch("tick")
                if (!test.press(desk, "trends.save") || session.canPause) return test.finish(false)
                break
            case 52:
                if (session.waiting) return
                if (!session.trends?.recording || session.trendData?.rows[59].average !== 75
                        || !test.findVisible(desk, item => item.objectName === "trend-plot"))
                    return test.finish(false)
                session.trendSpan = 604800
                break
            case 53:
                if (session.waiting) return
                if (session.trendData?.rows.length !== 168 || !test.press(desk, "trends.clear"))
                    return test.finish(false)
                break
            case 54:
                if (!test.label(desk, "trends.confirm")) return test.finish(false)
                desk.back()
                if (!session.trends.recording || !session.trendSpan || !test.press(desk, "trends.clear"))
                    return test.finish(false)
                if (!test.checkGap(session) || test.label(desk, "trends.confirm")) return test.finish(false)
                // Even an erase already queued behind the interrupted poll
                // needs a new confirmation. The next explicit one can run.
                session.waiting = true
                session.setTrends({clearTrends:true})
                if (session.trendChange?.ticket !== 0 || !test.checkGap(session) || session.trendChange
                    || session.notice !== "trends.failed" || !test.press(desk, "trends.clear")) return test.finish(false)
                break
            case 55:
                if (!test.confirmAfterScroll(desk, test.label(desk, "trends.erase"))) return test.finish(false)
                break
            case 56:
                if (session.waiting) return
                if (session.trends.recording || session.trendData?.rows.some(r => r.count > 0))
                    return test.finish(false)
                desk.back()
                if (session.trendSpan || desk.channel !== "memory") return test.finish(false)
                desk.inspect("network")
                break
            case 57:
                if (session.networkAppsEnabled || !test.press(desk, "networkApps.toggle"))
                    return test.finish(false)
                break
            case 58: {
                if (session.waiting || session.networkApps?.warming) return
                const status = test.findVisible(desk, item => item.objectName === "network-apps-status")
                if (!session.networkApps?.partial || !status?.text.includes(desk.strings.t("networkApps.partial"))
                        || session.points.some(point => point.networkApps)) return test.finish(false)
                if (!session.paused) {
                    if (!test.findVisible(desk, item => item.objectName === "network-apps-name-0" && item.text === "Atlas"))
                        return test.finish(false)
                    session.networkApps = Object.assign({}, session.networkApps, {rows:[], total:0})
                    session.togglePause()
                    return
                }
                if (!status.text.includes(desk.strings.t("paused"))) return test.finish(false)
                session.togglePause()
                desk.inspect("memory")
                break
            }
            case 59:
                if (session.waiting) return
                if (session.networkApps || session.networkAppsEnabled) return test.finish(false)
                desk.go("tasks")
                break
            case 60: {
                if (session.waiting || !session.tasks) return
                const tabs = test.findVisible(desk, item => item.objectName === "task-modes")
                if (!tabs) return test.finish(false)
                tabs.changed("startup")
                break
            }
            case 61: {
                if (session.waiting || !session.tasks?.startup) return
                const sources = test.findVisible(desk, item => item.objectName === "taskSources")
                if (!sources || sources.rows.length !== 64 || sources.report.total !== 66
                        || !sources.note().includes(desk.strings.t("sources.startupPartial"))
                        || !sources.note().includes(desk.strings.t("sources.startupLimit").arg(64).arg(66))
                        || session.tasks.detail || session.lastWindows)
                    return test.finish(false)
                session.change({search:"systemd"})
                break
            }
            case 62: {
                if (session.waiting) return
                const sources = test.findVisible(desk, item => item.objectName === "taskSources")
                if (sources?.rows.length !== 1 || sources.rows[0].name !== "Audio") return test.finish(false)
                test.findVisible(desk, item => item.objectName === "task-modes").changed("services")
                break
            }
            case 63: {
                if (session.waiting || session.sentRevision !== session.revision || !session.tasks?.services) return
                const services = test.findVisible(desk, item => item.objectName === "taskSources")
                if (!session.query.search) {
                    // A routine refresh keeps the rows. A new filter invalidates them immediately.
                    session.dispatch("tick")
                    if (!session.waiting || !services.resultsReady || !services.rows.length) return test.finish(false)
                    session.change({search:"pipewire"})
                    if (services.resultsReady || services.report || services.rows.length || services.note())
                        return test.finish(false)
                    return
                }
                services.focusFirst()
                if (services.currentKey !== "732:77" || services.rows[0].unit !== "pipewire.service")
                    return test.finish(false)
                for (let column = 0; column < 3; ++column) {
                    const label = test.findVisible(services, item => item.objectName === "service-heading-" + column)
                    const value = test.findVisible(services, item => item.objectName === "service-value-" + column)
                    if (!label || !value || Math.abs(label.mapToItem(desk, label.width, 0).x
                            - value.mapToItem(desk, value.width, 0).x) > 1) return test.finish(false)
                }
                services.follow(0, services.rowKey({key:"732:1", unit:"pipewire.service"}))
                if (session.query.mode !== "services") return test.finish(false)
                services.follow(0, services.selection)
                break
            }
            case 64: {
                if (session.waiting || !session.tasks?.detail) return
                const parent = test.findVisible(desk, item => item.target === "731:77" && !!item.activate)
                if (!parent || session.query.mode !== "processes" || session.query.selected !== "732:77")
                    return test.finish(false)
                parent.activate()
                break
            }
            case 65:
                if (session.waiting || session.sentRevision !== session.revision) return
                if (session.query.selected !== "731:77" || session.tasks?.detail?.relations?.children[0]?.key !== "732:77")
                    return test.finish(false)
                desk.go("insights")
                break
            case 66: {
                if (session.waiting || !session.insights) return
                const drive = test.findVisible(desk, item => item.objectName === "health-drive")
                if (!drive) return test.finish(false)
                drive.activate()
                break
            }
            case 67:
                if (desk.channel !== "disk" || !desk.returnToReport) return test.finish(false)
                desk.back()
                break
            case 68: {
                if (session.waiting || !session.insights) return
                const drive = test.findVisible(desk, item => item.objectName === "health-drive")
                if (desk.page !== "insights" || !drive?.focus) return test.finish(false)
                session.health = {status:"attention",issues:[
                    {reason:"space",target:"disk",name:"Media",value:3000},
                    {reason:"drive",target:"disk",name:drive.issue.name,value:null}]}
                break
            }
            case 69:
                if (!test.findVisible(desk, item => item.objectName === "health-drive" && item.focus))
                    return test.finish(false)
                session.health = {status:"attention",issues:[{reason:"space",target:"disk",name:"Media",value:3000}]}
                session.announce("trends.changed")
                break
            case 70:
                if (test.findVisible(desk, item => item.objectName === "health-space" && item.focus)
                    || !test.findVisible(desk, item => item.objectName === "status-notice" && !item.truncated))
                    return test.finish(false)
                desk.inspect("memory")
                session.trendSpan = 3600
                break
            case 71: {
                if (session.waiting || !session.trendData) return
                const save = test.findVisible(desk, item => item.objectName === "trend-save")
                if (!save?.enabled || save.checked) return test.finish(false)
                save.activate()
                break
            }
            case 72: {
                if (session.waiting || !session.trends.recording) return
                const chart = test.findVisible(desk, item => item.objectName === "trend-plot")
                if (!chart) return test.finish(false)
                chart.forceActiveFocus()
                const page = test.findVisible(desk, item => item instanceof Local.ResourceHistory)
                if (!page?.navigate({key:Qt.Key_Right,modifiers:0})) return test.finish(false)
                break
            }
            case 73: {
                const page = test.findVisible(desk, item => item instanceof Local.ResourceHistory)
                if (!page || page.pinned < 0 || !test.findVisible(desk, item => item.objectName === "trend-reading"))
                    return test.finish(false)
                desk.back()
                if (page.pinned >= 0 || !session.trendSpan) return test.finish(false)
                if (!test.checkRollingSamples(session)) return test.finish(false)
                panel.close()
                tile.width = 462
                tile.height = 424
                tile.active = true
                break
            }
            case 74: {
                const source = tile.item.session
                if (!source.meters.length || source.waiting) return
                source.paused = true
                const cards = [1, 2].map(i => ({kind:"gpu", key:"gpu:" + i, name:"Card " + i, value:0, facts:[]}))
                source.meters = source.meters.slice(0, 2).concat(cards, source.meters.slice(2))
                break
            }
            case 75: {
                const list = test.findVisible(tile.item, item => item instanceof Local.Readouts)
                if (list?.count !== 6 || list.contentHeight > list.height || list.rowSize >= list.preferredRowSize)
                    return test.finish(false)
                tile.height = 380
                break
            }
            case 76: {
                const list = test.findVisible(tile.item, item => item instanceof Local.Readouts)
                if (!list || list.contentHeight <= list.height) return test.finish(false)
                list.currentIndex = list.count - 1
                list.choose()
                if (tile.item.channel !== "network") return test.finish(false)
                tile.width = 1104
                tile.height = 680
                tile.item.go("tasks")
                tile.item.session.change({mode:"processes", selected:"731:77"})
                break
            }
            case 77: {
                const source = tile.item.session
                if (source.waiting || !source.tasks?.detail) return
                source.intervalMs = 5000
                // Put the fixture task near the bottom of a full page. The
                // prompt must keep the original row and Cancel in view.
                const detail = Object.assign({}, source.tasks.detail, {canEnd:true})
                const rows = Array.from({length:50}, (_, i) =>
                    Object.assign({}, detail, {key:(900 + i) + ":77", pid:900 + i}))
                rows[45] = detail
                source.tasks = {count:51, offset:0, rows, detail}
                test.findVisible(tile.item, item => item instanceof Local.Worklist).focusRows()
                break
            }
            case 78: {
                const inspector = test.findVisible(tile.item, item => item instanceof Local.WorkInspector)
                inspector.ask(false)
                if (!inspector.valid) return test.finish(false)
                break
            }
            case 79:
                tile.width = 440
                tile.height = 380
                break
            case 80: {
                const list = test.findVisible(tile.item, item => item instanceof ListView && item.count === 50)
                const row = list?.itemAtIndex(45)
                const cancel = test.findVisible(tile.item, item => item.text === tile.item.strings.t("work.cancel") && item.focus)
                if (row?.itemRow?.key !== "731:77" || !cancel) return test.finish(false)
                const y = row.mapToItem(list, 0, 0).y
                if (y < 0 || y + row.height > list.height) return test.finish(false)
                cancel.clicked()
                tile.active = false
                panel.open()
                break
            }
            case 81: {
                if (!session?.meters.length || session.waiting) return
                test.overviewHeight = desk.QsWindow.window.contentHeight
                const close = test.findVisible(desk, item => item instanceof Local.Press && item.text === "×")
                if (!close || !fade.checkClose(desk, () => pointerEvents.mouseClick(
                    close, close.width / 2, close.height / 2, Qt.LeftButton, 0, 0))) return test.finish(false)
                break
            }
            case 82:
                if (fade.popup.visible || fade.view) return
                fade.popup = null
                panel.show("tasks")
                break
            case 83: {
                if (!session?.tasks || session.waiting) return
                if (!test.checkGap(session) || !test.checkPollIntervals(session)) return test.finish(false)
                const popup = desk.QsWindow.window
                if (!fade.checkClose(desk, () => popup.close())) return test.finish(false)
                fade.popup = null
                // Reopen before the outgoing Tasks surface can unmap.
                panel.open()
                if (!panel.opened || panel.desk?.page !== "overview" || panel.desk === desk
                    || panel.desk.session.meters.length || popup.contentHeight !== test.overviewHeight)
                    return test.finish(false)
                break
            }
            case 84:
                if (!session?.meters.length || session.waiting) return
                if (!desk.focus || !desk.parent.focus || desk.QsWindow.window.contentHeight !== test.overviewHeight)
                    return test.finish(false)
                if (!fade.checkClose(desk, () => panel.togglePanel())) return test.finish(false)
                fade.popup = null
                host.sessionLocked = true
                break
            case 85:
                if (fade.view || panel.desk || panel.opened) return test.finish(false)
                host.sessionLocked = false
                panel.open()
                break
            case 86:
                if (!session?.meters.length || session.waiting) return
                desk.inspect("network")
                break
            case 87:
                if (session.waiting || network?.historyReadOnly) return
                // Close in the same event as the click, before the current
                // sample can reply. Only a fresh session can prove it stuck.
                test.recordingRevision = network.recordingRevision
                session.dispatch("tick")
                if (!network?.recording || !test.press(desk, "traffic.save") || session.historyChange?.ticket !== 0
                        || session.historyChange.recordingRevision !== test.recordingRevision
                        || !fade.checkClose(desk, () => panel.close())) return test.finish(false)
                break
            case 88:
                if (fade.popup.visible || fade.view) return
                fade.popup = null
                panel.open()
                break
            case 89:
                if (!session?.meters.length || session.waiting) return
                if (network?.recording !== false || !session.trends?.recording) return test.finish(false)
                desk.inspect("memory")
                session.trendSpan = 3600
                break
            case 90:
                if (session.waiting || !session.trendData) return
                session.dispatch("tick")
                if (!test.press(desk, "trends.save") || session.trendChange?.ticket !== 0
                        || !fade.checkClose(desk, () => panel.close())) return test.finish(false)
                // Reopening immediately must not destroy the pending writer.
                fade.popup = null
                panel.open()
                break
            case 91:
                if (!session?.meters.length || session.waiting) return
                if (session.trends?.recording !== false || network?.recording !== false) return test.finish(false)
                desk.inspect("network")
                session.waiting = true
                session.saveHistory(true)
                if (session.historyChange?.ticket !== 0 || !test.checkGap(session) || session.historyChange
                    || session.notice !== "traffic.settingFailed") return test.finish(false)
                // Neither a different page nor a different range can
                // authorize a queued opt-in during teardown.
                session.dispatch("tick")
                session.saveHistory(true)
                desk.inspect("memory")
                session.trendSpan = 3600
                session.setTrends({recordTrends:true})
                if (session.historyChange?.ticket !== 0 || session.trendChange?.ticket !== 0) return test.finish(false)
                session.trendSpan = 86400
                panel.close()
                panel.open()
                break
            case 92:
                if (!session?.meters.length || session.waiting) return
                if (session.trends?.recording !== false || network?.recording !== false) return test.finish(false)
                desk.inspect("network")
                // The incoming tick has the new revision. A click based on
                // an older displayed meter must retain that older revision.
                session.meters = session.meters.map(m => m === network
                    ? Object.assign({}, m, {recordingRevision:test.recordingRevision}) : m)
                session.dispatch("tick")
                session.saveHistory(true)
                if (session.historyChange?.recordingRevision !== test.recordingRevision) return test.finish(false)
                break
            case 93:
                if (session.waiting) return
                if (network.recording !== false || session.notice !== "traffic.settingFailed") return test.finish(false)
                session.saveHistory(true)
                break
            case 94:
                if (session.waiting) return
                if (!network.recording) return test.finish(false)
                session.networkAppsEnabled = true
                test.networkPoll = session.networkTicket
                test.firstPoint = session.points
                session.saveHistory(false)
                if (!test.networkPoll || session.historyChange?.ticket !== 0) return test.finish(false)
                session.background = true
                break
            case 95:
                if (session.waiting) return
                // Only a settings write and suspension may follow the busy
                // app scan. The hidden reply must leave the snapshot frozen.
                if (session.sentOp !== "suspend" || session.serial !== test.networkPoll + 2
                        || session.networkTicket !== test.networkPoll || session.historyChange
                        || session.points !== test.firstPoint || !network.recording) return test.finish(false)
                session.background = false
                if (session.sentOp !== "restart") return test.finish(false)
                break
            case 96:
                if (session.waiting) return
                if (network.recording !== false || session.resumePending
                        || !session.points[session.points.length - 1].afterGap) return test.finish(false)
                session.networkAppsEnabled = false
                session.saveHistory(true)
                break
            case 97:
                if (session.waiting) return
                if (!network.recording) return test.finish(false)
                session.togglePause()
                session.togglePause()
                if (!session.waiting || session.sentOp !== "checkpoint" || !session.fresh || !session.pausePending
                    || test.label(desk, "traffic.save")?.enabled !== false) return test.finish(false)
                session.saveHistory(false)
                if (session.historyChange) return test.finish(false)
                break
            case 98:
                if (session.waiting) return
                if (session.sentOp !== "restart" || session.pausePending || !network.recording) return test.finish(false)
                // A genuinely stale stop can still fail while the panel
                // drains. Reopen immediately and check the visible result.
                session.meters = session.meters.map(m => m === network
                    ? Object.assign({}, m, {recordingRevision:test.recordingRevision}) : m)
                session.dispatch("tick")
                if (!test.press(desk, "traffic.save") || session.historyChange?.ticket !== 0) return test.finish(false)
                panel.close()
                panel.open()
                break
            case 99:
                if (!session?.meters.length || session.waiting) return
                if (!network.recording || session.notice !== "traffic.settingFailed"
                    || !test.label(desk, "traffic.settingFailed") || panel.pendingNotice) return test.finish(false)
                desk.inspect("memory")
                session.trendSpan = 3600
                session.setTrends({recordTrends:true})
                break
            case 100:
                if (session.waiting) return
                if (!network.recording || !session.trends?.recording) return test.finish(false)
                // Queue both stops behind one reading, then leave both
                // original pages and ranges before the reply arrives.
                desk.inspect("network")
                session.dispatch("tick")
                session.saveHistory(false)
                desk.inspect("memory")
                session.trendSpan = 3600
                session.setTrends({recordTrends:false})
                if (session.historyChange?.ticket !== 0 || session.trendChange?.ticket !== 0) return test.finish(false)
                desk.go("tasks")
                panel.close()
                panel.open()
                break
            case 101:
                if (!session?.meters.length || session.waiting) return
                if (session.notice || session.trends?.recording !== false || network?.recording !== false) return test.finish(false)
                desk.inspect("memory")
                session.trendSpan = 3600
                session.setTrends({recordTrends:true})
                break
            case 102:
                if (session.waiting) return
                if (!session.trends.recording) return test.finish(false)
                // A workspace switch can also interrupt a manual resume.
                session.togglePause()
                session.togglePause()
                session.setTrends({recordTrends:false})
                if (session.sentOp !== "checkpoint" || session.trendChange
                    || test.label(desk, "trends.save")?.enabled !== false) return test.finish(false)
                desk.inspect("network")
                session.background = true
                break
            case 103:
                if (session.waiting) return
                // The checkpoint already yielded the writer. No settings
                // request or live reading should follow it while hidden.
                if (session.trendChange || session.sentOp !== "checkpoint" || !session.trends.recording)
                    return test.finish(false)
                session.background = false
                break
            case 104:
                if (session.waiting) return
                if (session.sentOp !== "restart" || session.pausePending || !session.trends.recording || session.trendData)
                    return test.finish(false)
                session.saveHistory(true)
                break
            case 105:
                if (session.waiting) return
                if (!network.recording || network.historyReadOnly) return test.finish(false)
                session.togglePause()
                break
            case 106:
                if (session.waiting) return
                // Let a second, standalone view acquire the writer released
                // by the completed checkpoint. The frozen meter is writable.
                if (!session.paused || network.historyReadOnly) return test.finish(false)
                tile.active = true
                break
            case 107: {
                const writer = tile.item.session
                if (writer.waiting || !writer.meters.length) return
                if (writer.meters.find(m => m.kind === "network")?.historyReadOnly !== false) return test.finish(false)
                session.togglePause()
                session.saveHistory(false)
                if (session.sentOp !== "restart" || !session.waiting || session.historyChange
                    || test.label(desk, "traffic.save")?.enabled !== false) return test.finish(false)
                break
            }
            case 108:
                if (session.waiting) return
                session.saveHistory(false)
                if (session.pausePending || session.historyChange || !network.historyReadOnly || !network.recording
                    || !test.label(desk, "traffic.readOnly") || test.label(desk, "traffic.save")?.enabled !== false)
                    return test.finish(false)
                panel.close()
                tile.item.inspect("network")
                break
            case 109: {
                const writer = tile.item.session
                if (writer.waiting) return
                // An explicit stop, unlike an opt-in or erase, survives a gap.
                writer.waiting = true
                if (!test.press(tile.item, "traffic.save") || writer.historyChange?.ticket !== 0
                    || !test.checkGap(writer) || writer.historyChange?.ticket !== writer.serial) return test.finish(false)
                break
            }
            case 110:
                if (tile.item.session.waiting) return
                if (tile.item.session.meters.find(m => m.kind === "network")?.recording !== false)
                    return test.finish(false)
                tile.active = false
                return test.finish(true)
            }
            test.stage++
        }
    }
}
