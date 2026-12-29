pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell.Hyprland
import QtQuick.Controls as Controls
import qs.Commons as C
import qs.Ui as Ui
import "Units.js" as Units
import "Overview.js" as Overview
import "Tone.js" as Tone

Flickable {
    id: report
    required property var session
    signal inspect(string key)
    signal inspectJobs(string field, string scope, string name, string key, var origin)
    readonly property var words: session.strings
    readonly property var dataNow: session.insights
    readonly property color secondary: Tone.secondary(C.Color.menu.text, C.Color.menu.background, .82)
    readonly property int gap: C.Style.space(12)
    readonly property bool slim: width < Math.max(C.Style.space(660), C.Style.font.bodySmall * 44)
    readonly property bool roomy: !slim && height >= C.Style.space(420)
    readonly property bool tall: roomy && height >= C.Style.space(610)
    readonly property bool loaded: !!dataNow
    readonly property bool live: loaded && !session.paused && !session.pausePending
    readonly property var recent: loaded ? session.incidents : []
    property bool expanded: false
    readonly property var displays: Hyprland.monitors.values.map(output => output.lastIpcObject)
        .filter(screen => screen?.width > 0 && screen.height > 0 && !screen.disabled)
    readonly property string displayText: displays.map(screen => {
        // Connector names distinguish identical displays without collecting serials.
        const connector = expanded || displays.length > 1 ? screen.name : ""
        const mode = screen.width + " × " + screen.height
        const hz = screen.refreshRate > 0 ? Units.number(screen.refreshRate, expanded ? 2 : 0) + " Hz" : ""
        const scale = screen.scale > 0 ? words.t("computer.scale").arg(Units.number(screen.scale * 100, 0)) : ""
        return [connector, mode, hz, scale].filter(Boolean).join(" · ")
    }).join("\n")
    property int readings: 0
    property double coverageStart: NaN
    onDataNowChanged: {
        // Use the same elapsed seconds as incident expiry. Wall-clock
        // adjustments and gaps off screen cannot earn a clear five minutes.
        readings = !dataNow ? 0 : dataNow.afterGap ? 1 : readings + 1
        // Group access can fail independently of process CPU and I/O.
        if (!dataNow?.observed || dataNow.partial) coverageStart = NaN
        else if (readings === 1 || !Number.isFinite(coverageStart) || dataNow.at < coverageStart)
            coverageStart = dataNow.at ?? NaN
        if (anchor) reposition.restart()
    }
    function bootTime(boot, uptime) {
        // Prefer Linux's timestamp over the rounded uptime. The latter can
        // straddle a minute boundary as the interval between replies changes.
        if (boot > 0 && boot * 1000 <= Date.now()) return new Date(boot * 1000)
        return Number.isFinite(uptime) ? new Date(Date.now() - uptime * 1000) : null
    }
    readonly property var profile: computerFacts()
    readonly property var findings: {
        if (expanded) return recent
        const extra = tall ? Math.floor((height - C.Style.space(510)) / C.Style.space(90)) : 0
        return recent.slice(0, 2 + extra)
    }
    onFindingsChanged: if (anchor) reposition.restart()

    contentWidth: width
    contentHeight: stack.height
    clip: true
    activeFocusOnTab: activeFocus || contentHeight > height
    boundsBehavior: Flickable.StopAtBounds
    ScrollEdge { id: edge; viewport: report }
    Controls.ScrollBar.vertical: Controls.ScrollBar {
        id: bar
        policy: report.contentHeight > report.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
    }
    onContentYChanged: if (moving || bar.pressed) releaseHidden()
    function scroll(n, manual = true) {
        contentY = Math.max(0, Math.min(contentHeight - height, contentY + n))
        if (manual) releaseHidden()
    }
    function releaseHidden() {
        const control = Window.window?.activeFocusItem
        for (let parent = control?.parent; parent; parent = parent.parent) {
            if (parent !== stack) continue
            const y = control.mapToItem(report, 0, 0).y
            if (y < -.5 || y + control.height > height + .5) {
                anchor = null
                forceActiveFocus()
            } else if (control === tracked) anchor = position(control)
            return
        }
    }
    function reveal(item) {
        const top = item.mapToItem(stack, 0, 0).y
        if (top < contentY) scroll(top - contentY, false)
        else if (top + item.height > contentY + height - edge.height)
            scroll(top + item.height - contentY - height + edge.height, false)
    }

    // A refresh can reorder both lists before a key or mouse release. Keep
    // the identity and viewport position only, never a stale action target.
    property var originWarning: null
    property var anchor: null
    property Item tracked
    onActiveFocusChanged: if (activeFocus && tracked !== report) anchor = null
    function position(item) {
        return {key:item.reportKey, expanded, scroll:contentY, offset:item.mapToItem(stack, 0, 0).y - contentY}
    }
    function track(item) {
        reveal(item)
        tracked = item
        anchor = position(item)
    }
    function current(item) {
        if (!item.activeFocus) return true
        if (item === tracked && anchor && anchor.key !== item.reportKey) return false
        // Layout can move a focused control before the queued scroll.
        // Use the first key to reveal it if it's entirely off screen.
        const y = item.mapToItem(report, 0, 0).y
        if (y < height && y + item.height > 0) return true
        reveal(item)
        return false
    }
    function openWarning(key, row) {
        if (!current(row)) return
        anchor = null
        cancelFlick()
        originWarning = position(row)
        inspect(key)
    }
    function restoreOrigin(origin = originWarning) {
        if (!origin) return
        expanded = origin.expanded
        anchor = origin
        tracked = report
        reposition.restart()
    }
    function findLink(key) {
        for (const child of notes.children) {
            if (child.visible && child.reportKey === key) return child
        }
        for (let i = 0; i < groups.count; ++i) {
            const button = groups.itemAt(i)?.link
            if (button?.visible && button.reportKey === key) return button
        }
        for (let i = 0; i < resources.count; ++i) {
            const rows = resources.itemAt(i)?.links
            for (let j = 0; j < rows?.count; ++j) {
                const row = rows.itemAt(j)
                if (row?.visible && row.reportKey === key) return row
            }
        }
        return null
    }
    onContentHeightChanged: if (anchor) reposition.restart()
    onHeightChanged: if (anchor) reposition.restart()
    Connections {
        target: report.anchor ? report.tracked : null
        function onYChanged() { reposition.restart() }
    }
    Timer {
        id: reposition
        interval: 0
        onTriggered: report.placeLink()
    }
    function placeLink() {
        if (!anchor || !visible || !loaded || moving || bar.pressed) return
        // Don't take focus back after Tab or another deliberate selection.
        if (tracked?.visible && !tracked.focus) {
            anchor = null
            return
        }
        const origin = anchor
        const row = findLink(origin.key)
        tracked = row || report
        if (!tracked.focus) tracked.forceActiveFocus()
        const maxOffset = Math.max(0, height - edge.height - (row?.height || 0))
        const y = row ? row.mapToItem(stack, 0, 0).y - Math.max(0, Math.min(origin.offset, maxOffset)) : origin.scroll
        scroll(y - contentY, false)
        anchor = row ? origin : null
    }
    Keys.onDownPressed: scroll(C.Style.space(46))
    Keys.onUpPressed: scroll(-C.Style.space(46))
    Keys.onPressed: event => {
        if (event.key === Qt.Key_PageDown) scroll(height * .85)
        else if (event.key === Qt.Key_PageUp) scroll(-height * .85)
        else if (event.key === Qt.Key_Home) scroll(-contentHeight)
        else if (event.key === Qt.Key_End) scroll(contentHeight)
        else return
        event.accepted = true
    }

    function computerFacts() {
        const rows = []
        const add = (label, value, note = "", wide = false) => {
            if (value) rows.push({label, value: note ? value + " · " + note : value, wide})
        }
        const system = dataNow?.profile || []
        const field = key => system.find(pair => pair[0] === key)?.[1]
        add("systemOS", field("Distribution"))
        const started = bootTime(Number(field("Boot time")), dataNow?.uptime ?? session.uptime)
        if (started)
            add("computer.boot", started.toLocaleString(Qt.locale(C.I18n.formatLocale), "d MMM yyyy, hh:mm"))

        const meters = dataNow?.meters ?? session.meters
        add("Model", field("Model"))
        if (field("Motherboard") !== field("Model")) add("Motherboard", field("Motherboard"))
        const cpu = meters.find(m => m.kind === "cpu")
        const cores = Overview.fact(cpu, "Physical cores")
        const count = cores === 1 ? words.t("computer.oneCore")
            : cores > 1 ? words.t("computer.cores").arg(Units.number(cores, 0)) : ""
        const processor = (cpu?.name || "").replace(/\((R|TM)\)/gi, "")
            .replace(/\s+Processor$/i, "").replace(/\s+/g, " ").trim()
        add("cpu", processor || count, processor && !/\d+-core\b/i.test(processor) ? count : "")

        const memory = meters.find(m => m.kind === "memory")
        const total = Overview.fact(memory, "Total")
        const available = Overview.fact(memory, "Available")
        if (total > 0)
            add("memory", ram(total), available == null ? "" : words.t("availableBytes").arg(ram(available)))

        const disk = meters.find(m => m.kind === "disk")
        const volumes = disk?.volumes || []
        const main = Overview.primaryVolume(volumes)
        const devices = disk?.devices || []
        const compact = !expanded && main && !main.readOnly && (main.home || main.root)
            && volumes.every(v => v === main || Overview.startup(v))
            && (!devices.length || (devices.length === 1 && devices[0].volumes.includes(volumes.indexOf(main))))
        if (compact) add("disk", freeSpace(main))

        const graphics = meters.filter(m => m.kind === "gpu")
        if (graphics.length) rows.push({label:"gpu", wide:true,
            lines:graphics.map(gpu => [gpu.name, Overview.gpuRole(gpu, words)])})
        add(displays.length > 1 ? "computer.displaysTitle" : "computer.screen", displayText, "", true)
        const battery = meters.find(m => m.kind === "battery")
        if (battery) {
            const status = Overview.fact(battery, "Status")
            const charge = Number.isFinite(battery.value) ? Overview.value(battery, words, false) : ""
            add("battery", charge || status, charge && status || "", true)
        }
        if (disk && !compact) {
            const lines = storageLines(disk)
            if (lines.length) rows.push({label:"disk", lines, wide:true})
        }
        if (expanded) {
            for (const [label, value] of system)
                if (!["Distribution", "Boot time", "Model", "Motherboard"].includes(label)) add(label, value)
            const threads = Overview.fact(cpu, "Logical CPUs")
            if (threads > 0) add("Logical CPUs", Units.number(threads, 0))
            const swap = Overview.fact(memory, "Swap total")
            const swapped = Overview.fact(memory, "Swap used")
            if (swap > 0)
                add("computer.swap", ram(swap), swapped == null ? "" : words.t("inUse").arg(ram(swapped)))
        }
        return rows
    }

    function ram(bytes) {
        return Units.memory(bytes).replace(" ", "\u00a0")
    }
    function storageBytes(value) {
        return Units.friendly(value, "B").replace(" ", "\u00a0")
    }
    function freeSpace(volume) {
        if (volume.readOnly) return words.t("storage.readOnly")
        if (!Number.isFinite(volume.available)) return words.t("storage.unavailable")
        const free = storageBytes(volume.available)
        return volume.total > 0 ? words.t("spaceFree").arg(free).arg(storageBytes(volume.total))
                                : words.t("storage.free").arg(free)
    }
    function storageLines(disk) {
        const volumes = disk.volumes || []
        const devices = disk.devices || []
        const lines = []
        // A filesystem can span drives. Show its available space only once.
        const owners = volumes.map(() => [])
        for (const device of devices)
            for (const index of device.volumes) owners[index]?.push(device)
        const label = v => expanded && v.path ? v.path.replace(/\s+/g, " ") : Overview.volumeLabel(v, words)
        for (const device of devices) {
            const model = Overview.driveName(device, devices, words, expanded)
            const name = device.usb ? model + " · " + words.t("storage.usb") : model
            const mounted = device.volumes.filter(i => volumes[i])
            if (!mounted.length) {
                const size = device.size > 0 ? storageBytes(device.size) : ""
                lines.push([name, [size, Overview.driveState(device, words)].filter(Boolean).join(" · ")])
            }
            const hideStartup = !expanded && mounted.some(i => !Overview.startup(volumes[i]))
            for (const i of mounted) {
                const volume = volumes[i]
                if (hideStartup && Overview.startup(volume)) continue
                const first = owners[i][0]
                if (first.name !== device.name) {
                    lines.push([name, words.t("storage.sharedWith").arg(Overview.driveName(first, devices, words, expanded))])
                    continue
                }
                const what = expanded || !volume.home || !volume.root ? label(volume) : ""
                const shared = owners[i].length > 1 ? words.t("storage.shared") : ""
                lines.push([[name, what, shared].filter(Boolean).join(" · "), freeSpace(volume)])
            }
        }
        // Keep home visible even if Linux cannot identify the backing device.
        volumes.forEach((volume, index) => {
            if (!owners[index].length && (expanded || !Overview.startup(volume)))
                lines.push([label(volume), freeSpace(volume)])
        })
        return lines
    }

    function summarize() {
        const snapshot = dataNow
        if (!snapshot) return words.t("loading")
        if (!snapshot.observed) return words.t(recent.length ? "insights.noCurrent" : "notMeasured")
        const parts = []
        if (!recent.length && expanded) {
            const elapsed = snapshot.at - coverageStart
            if (!snapshot.partial) parts.push(words.t(!elapsed ? "checking"
                : elapsed >= 300 ? "insights.clearFive" : "nothingFound"))
        }
        if (expanded) {
            parts.push(snapshot.observed === 1 ? words.t("checkedOne")
                : words.t("checked").arg(Units.pretty(snapshot.observed, "")))
            if (recent.length) parts.push(words.t("kept"))
            else if (snapshot.at > coverageStart) parts.push(words.t("noEvents"))
        }
        if (snapshot.partial) parts.push(words.t("someMissing"))
        return parts.join(" ")
    }

    function evidence(entry, compact = false) {
        if (!entry) return ""
        const lines = []
        const counters = entry.resource === "memory" ? ["oomKill", "max", "high"]
            : entry.resource === "cpu" ? ["throttled"] : []
        for (const key of counters) {
            if (entry.events?.[key] > 0 && (!compact || key === entry.reason)) {
                const duration = entry.seconds > 0 && entry.seconds < 1
                    ? words.t("insights.milliseconds").arg(entry.seconds < .001 ? "<1" : Units.number(entry.seconds * 1000, 0))
                    : Units.pretty(entry.seconds, "sec")
                lines.push(words.t("observed." + key)
                    .arg(Units.pretty(entry.events[key], "")).arg(duration.replace(" ", "\u00a0")))
            }
        }
        if (entry.pressure != null && (!compact || entry.reason === "pressure"))
            lines.push(words.t("stall").arg(words.t(entry.resource)).arg(Units.pretty(entry.pressure, "%")))
        if (entry.resource === "memory") {
            if (entry.current != null && !compact) lines.push(words.t("inUse").arg(ram(entry.current)))
            if (entry.high != null && (!compact || entry.reason === "high"))
                lines.push(words.t("soft").arg(ram(entry.high)))
            if (entry.limit != null && (!compact || entry.reason === "max" || entry.reason === "oomKill"))
                lines.push(words.t("hard").arg(ram(entry.limit)))
        }
        if (entry.resource === "cpu" && entry.quota != null)
            lines.push(entry.quota === 1 ? words.t("insights.oneCore")
                : words.t("quota").arg(Units.pretty(entry.quota, "", entry.quota < .01 ? 3 : 2)))
        return lines.join(" · ")
    }

    component Note: Ink {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        font.pixelSize: C.Style.font.bodySmall
        color: report.secondary
        wrapMode: Text.Wrap
        maximumLineCount: 8
    }
    component Heading: Ui.PanelSectionHeader {
        Layout.fillWidth: true
        color: C.Color.menu.text
        fontFamily: C.Style.font.menuFamily
        fontSize: C.Style.font.subtitle
    }

    GridLayout {
        id: stack
        width: report.width
        height: report.slim ? implicitHeight : Math.max(report.height, implicitHeight)
        columns: report.slim ? 1 : 3
        columnSpacing: report.gap * 2
        rowSpacing: report.gap
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: false
            Layout.preferredWidth: 1
            Layout.minimumWidth: 0
            Layout.maximumWidth: report.slim ? Infinity : C.Style.space(440)
            Layout.alignment: Qt.AlignTop
            spacing: report.tall ? C.Style.space(16) : report.gap
            Layout.rightMargin: report.slim ? report.gap : 0
            GridLayout {
                id: activityHeading
                Layout.fillWidth: true
                columns: healthHeading.implicitWidth + details.implicitWidth + report.gap <= width ? 2 : 1
                columnSpacing: report.gap
                rowSpacing: C.Style.space(6)
                Heading {
                    id: healthHeading
                    Layout.minimumWidth: 0
                    elide: Text.ElideRight
                    text: report.words.t("health.title")
                }
                Press {
                    id: details
                    text: report.words.t(report.expanded ? "hideTechnicalDetails" : "technicalDetails")
                    onActiveFocusChanged: if (activeFocus) {
                        report.anchor = null
                        report.reveal(details)
                    }
                    onClicked: report.expanded = !report.expanded
                }
            }
            HealthNotes {
                id: notes
                session: report.session
                expanded: report.expanded
                onInspect: (key, row) => report.openWarning(key, row)
                onReveal: item => report.track(item)
                onIssuesChanged: if (report.anchor) reposition.restart()
            }
            Ui.PanelSectionHeader {
                visible: report.recent.length > 0 || report.expanded
                fontFamily: C.Style.font.menuFamily
                fontSize: C.Style.font.body
                color: C.Color.menu.text
                text: report.words.t("constraints")
            }
            Ink {
                Layout.fillWidth: true
                visible: !!text
                maximumLineCount: 8
                wrapMode: Text.Wrap
                text: report.summarize()
            }
            Repeater {
                id: groups
                model: report.findings.length
                ColumnLayout {
                    id: finding
                    property alias link: viewTasks
                    required property int index
                    readonly property var event: report.findings[index]
                    Layout.fillWidth: true
                    spacing: C.Style.space(4)
                    RowLayout {
                        id: groupName
                        Layout.fillWidth: true
                        spacing: report.gap
                        Ink {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            font.bold: true
                            text: finding.event?.name || ""
                            elide: Text.ElideMiddle
                        }
                        Ink {
                            id: stamp
                            text: Qt.formatTime(new Date(finding.event?.time ?? 0), "hh:mm:ss")
                            color: report.secondary
                        }
                    }
                    Ink {
                        id: reason
                        Layout.fillWidth: true
                        maximumLineCount: 4
                        wrapMode: Text.Wrap
                        text: !finding.event ? "" : report.words.t("finding." +
                            (finding.event.reason === "pressure" ? finding.event.resource : finding.event.reason))
                    }
                    Note {
                        id: proof
                        visible: !!text
                        text: report.evidence(finding.event, !report.expanded)
                        maximumLineCount: 16
                        font.features: ({ "tnum": 1 })
                    }
                    Note {
                        id: advice
                        visible: !!text
                        text: !finding.event ? "" : report.words.t(finding.event.empty ? "insights.empty"
                            : finding.event.reason === "pressure" ? "health.groupWait" : "health.tip." + finding.event.reason)
                    }
                    Note {
                        visible: report.expanded
                        text: finding.event?.path || ""
                        wrapMode: Text.WrapAnywhere
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: report.gap
                        Press {
                            id: viewTasks
                            readonly property string path: finding.event?.path || ""
                            readonly property string reportKey: finding.event
                                ? ["group", finding.event.resource, finding.event.reason, finding.event.path].join("/") : ""
                            property string pressedKey: ""
                            text: report.words.t("viewTasks")
                            Accessible.name: [text, finding.event?.name, stamp.text].join(" · ")
                            Accessible.description: [reason.text, proof.text, advice.text].filter(Boolean).join(" ")
                            enabled: report.live && !!finding.event?.path
                            opacity: enabled ? 1 : 0.5
                            onActiveFocusChanged: if (activeFocus) report.track(viewTasks)
                            onPressed: pressedKey = reportKey
                            onCanceled: pressedKey = ""
                            onClicked: {
                                const changed = pressedKey && pressedKey !== reportKey
                                pressedKey = ""
                                if (!enabled || changed || !report.current(viewTasks)) return
                                const entry = finding.event
                                report.inspectJobs(entry.resource === "disk" ? "io" : entry.resource,
                                    entry.path, entry.name, "", report.position(viewTasks))
                            }
                        }
                        Ink {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            font.pixelSize: C.Style.font.bodySmall
                            color: report.secondary
                            elide: Text.ElideMiddle
                            Accessible.ignored: true
                            text: viewTasks.activeFocus && finding.y + groupName.y < report.contentY
                                ? finding.event?.name || "" : ""
                        }
                    }
                }
            }
            Note {
                visible: report.recent.length > report.findings.length
                text: visible ? report.words.t("insights.moreFindings")
                    .arg(Units.number(report.findings.length, 0)).arg(Units.number(report.recent.length, 0)) : ""
            }
            Ui.PanelSeparator { Layout.fillWidth: true; foreground: C.Color.menu.text }
            RowLayout {
                Layout.fillWidth: true
                spacing: report.gap
                Ui.PanelSectionHeader {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    elide: Text.ElideRight
                    fontFamily: C.Style.font.menuFamily
                    fontSize: C.Style.font.body
                    color: C.Color.menu.text
                    text: report.words.t("busiest")
                }
                Ink {
                    readonly property int count: report.dataNow?.count ?? 0
                    visible: count > 0
                    font.pixelSize: C.Style.font.bodySmall
                    color: report.secondary
                    text: count === 1 ? report.words.t("work.oneProcess")
                        : report.words.t("work.processCount").arg(Units.number(count, 0))
                }
            }
            Repeater {
                id: resources
                model: ["cpu", "memory", "io"]
                ColumnLayout {
                    id: resource
                    property alias links: leaders
                    required property string modelData
                    required property int index
                    readonly property string caption: report.words.t("usage." + modelData)
                    readonly property var tasks: {
                        const rows = report.dataNow?.busiest?.[modelData]
                        if (rows) return rows
                        const first = report.dataNow?.leaders?.[modelData]
                        return first ? [first] : []
                    }
                    Layout.fillWidth: true
                    spacing: 0
                    Ink {
                        text: resource.caption
                        font.pixelSize: C.Style.font.bodySmall
                        color: report.secondary
                        leftPadding: C.Style.space(10)
                        bottomPadding: C.Style.space(3)
                    }
                    // Keep the same slots and transfer focus by process key when ranks change.
                    Repeater {
                        id: leaders
                        model: report.roomy || report.expanded ? 3 : 1
                        JumpRow {
                            id: leader
                            required property int index
                            readonly property var task: resource.tasks[index]
                            readonly property string reportKey: task ? "task/" + resource.modelData + "/" + task.key : ""
                            visible: !index || !!task
                            Layout.fillWidth: true
                            implicitHeight: reading.implicitHeight + C.Style.space(report.tall ? 16 : 9)
                            target: report.live ? task?.key || "" : ""
                            description: resource.caption + " " + name.text + " " + amount.text
                            onFollow: key => {
                                if (report.live && report.current(leader))
                                    report.inspectJobs(resource.modelData, "", "", key, report.position(leader))
                            }
                            onActiveFocusChanged: if (activeFocus) report.track(leader)
                            RowLayout {
                                id: reading
                                anchors.fill: parent
                                anchors.leftMargin: leader.inset
                                anchors.rightMargin: leader.inset + C.Style.space(20)
                                spacing: report.gap
                                Ink {
                                    id: name
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    elide: Text.ElideMiddle
                                    readonly property bool stackPid: report.expanded && leader.width < C.Style.font.body * 24
                                    maximumLineCount: stackPid ? 2 : 1
                                    text: {
                                        if (!report.dataNow) return report.words.t("loading")
                                        if (!leader.task && report.readings < 2 && resource.modelData !== "memory")
                                            return report.words.t("sampling")
                                        if (!leader.task && report.dataNow.unavailable?.includes(resource.modelData))
                                            return report.words.t("noReading")
                                        if (!leader.task) return report.words.t("noActivity")
                                        if (!report.expanded) return leader.task.name
                                        return leader.task.name + (stackPid ? "\n" : " · ")
                                            + report.words.t("work.pid") + " " + leader.task.pid
                                    }
                                }
                                Ink {
                                    id: amount
                                    readonly property var usage: leader.task?.value
                                    visible: !!leader.task
                                    font.bold: true
                                    font.features: ({ "tnum": 1 })
                                    text: {
                                        if (!visible) return ""
                                        if (resource.modelData === "memory") return Units.memory(usage)
                                        if (resource.modelData === "cpu") return Units.pretty(usage, "%")
                                        return Units.friendly(usage, "B/s")
                                    }
                                }
                            }
                        }
                    }
                    Ui.PanelSeparator {
                        visible: resource.index < 2
                        Layout.fillWidth: true
                        foreground: C.Color.menu.text
                    }
                }
            }
            Note { text: report.words.t(report.expanded ? "leaderHint" : "usageHint") }
        }
        Rectangle {
            visible: computer.visible
            Layout.fillHeight: !report.slim
            Layout.fillWidth: report.slim
            implicitWidth: 1
            implicitHeight: 1
            color: Qt.alpha(C.Color.menu.text, .14)
        }
        ColumnLayout {
            id: computer
            visible: report.profile.length > 0
            Layout.fillWidth: true
            Layout.fillHeight: false
            Layout.preferredWidth: 1
            Layout.minimumWidth: 0
            Layout.alignment: Qt.AlignTop
            spacing: report.roomy ? C.Style.space(16) : report.gap
            Heading {
                text: report.words.t("about")
                Layout.preferredHeight: report.slim ? implicitHeight : activityHeading.implicitHeight
                verticalAlignment: Text.AlignVCenter
            }
            GridLayout {
                id: hardware
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.rightMargin: report.gap
                columns: width < C.Style.space(300) ? 1 : 2
                columnSpacing: report.gap * 2
                rowSpacing: C.Style.space(report.roomy ? 24 : 16)
                Repeater {
                    model: report.profile.length
                    FactCell {
                        id: fact
                        required property int index
                        readonly property var row: report.profile[index]
                        readonly property string label: row?.label || ""
                        Layout.preferredWidth: 1
                        Layout.alignment: Qt.AlignTop
                        Layout.columnSpan: row?.wide ? hardware.columns : 1
                        caption: label ? report.words.t(label) : ""
                        value: row?.value || ""
                        Repeater {
                            id: devices
                            model: fact.row?.lines?.length || 0
                            // Keep every reading in a group on the same side of its label.
                            readonly property bool stacked: {
                                for (let i = 0; i < count; ++i)
                                    if (itemAt(i)?.naturalWidth > fact.width) return true
                                return false
                            }
                            GridLayout {
                                id: device
                                required property int index
                                readonly property var pair: fact.row?.lines?.[index]
                                readonly property real naturalWidth: title.implicitWidth
                                    + (note.text ? columnSpacing + note.implicitWidth : 0)
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.topMargin: index ? C.Style.space(5) : 0
                                columnSpacing: report.gap
                                rowSpacing: C.Style.space(1)
                                columns: devices.stacked ? 1 : 2
                                Ink {
                                    id: title
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    text: device.pair?.[0] || device.pair?.[1] || report.words.t("noReading")
                                    font.bold: true
                                    wrapMode: Text.Wrap
                                    maximumLineCount: 32
                                }
                                Ink {
                                    id: note
                                    Layout.fillWidth: devices.stacked
                                    Layout.preferredWidth: devices.stacked ? 1 : implicitWidth
                                    text: device.pair?.[0] && device.pair[1] || ""
                                    visible: text.length > 0
                                    color: report.secondary
                                    font.features: ({ "tnum": 1 })
                                    wrapMode: Text.Wrap
                                    maximumLineCount: 32
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
