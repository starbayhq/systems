pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell.Hyprland
import QtQuick.Controls as Controls
import qs.Commons as C
import qs.Ui as Ui
import "Units.js" as Units
import "Overview.js" as Overview

Flickable {
    id: report
    required property var session
    signal inspect(string key)
    signal inspectJobs(string field, string scope, string name)
    signal inspectProcess(string field, string key)
    readonly property var words: session.strings
    readonly property var dataNow: session.insights
    readonly property int gap: C.Style.space(12)
    readonly property bool slim: width < C.Style.space(660)
    readonly property bool roomy: !slim && height >= C.Style.space(420)
    readonly property bool tall: roomy && height >= C.Style.space(610)
    readonly property bool loaded: !!dataNow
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
    property double firstReading: 0
    property double lastReading: 0
    onDataNowChanged: {
        // Time spent off screen cannot count toward a clear five minutes.
        readings = !dataNow ? 0 : dataNow.afterGap ? 1 : readings + 1
        lastReading = Date.now()
        if (readings === 1) firstReading = lastReading
        if (followingWarning) positionWarning.restart()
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

    contentWidth: width
    contentHeight: stack.height
    clip: true
    activeFocusOnTab: activeFocus || contentHeight > height
    boundsBehavior: Flickable.StopAtBounds
    ScrollEdge { id: edge; viewport: report }
    Controls.ScrollBar.vertical: Controls.ScrollBar {
        policy: report.contentHeight > report.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
        onPressedChanged: if (pressed) report.followingWarning = false
    }
    function scroll(n, manual = true) {
        if (manual) followingWarning = false
        contentY = Math.max(0, Math.min(contentHeight - height, contentY + n))
    }
    function reveal(item) {
        const top = item.mapToItem(stack, 0, 0).y
        if (top < contentY) scroll(top - contentY, false)
        else if (top + item.height > contentY + height - edge.height)
            scroll(top + item.height - contentY - height + edge.height, false)
    }

    // Several warnings can open Storage. Remember the actual warning and
    // its position, not the delegate index or a copy of the old readings.
    property var originWarning: null
    property bool followingWarning: false
    property Item warningFocus
    function openWarning(key, row) {
        followingWarning = false
        warningFocus = null
        cancelFlick()
        originWarning = row?.issue ? {key, reason:row.issue.reason, name:row.issue.name,
            scroll:contentY, offset:row.mapToItem(stack, 0, 0).y - contentY} : null
        inspect(key)
    }
    function restoreOrigin() {
        if (!originWarning) return
        followingWarning = true
        warningFocus = report
        positionWarning.restart()
    }
    onMovementStarted: followingWarning = false
    onContentHeightChanged: if (followingWarning) positionWarning.restart()
    Connections {
        target: report.followingWarning ? report.warningFocus : null
        function onYChanged() { positionWarning.restart() }
    }
    Timer {
        id: positionWarning
        interval: 0
        onTriggered: report.placeWarning()
    }
    function placeWarning() {
        if (!followingWarning || !visible) return
        // Don't take focus back after Tab or another deliberate selection.
        if (warningFocus?.visible && !warningFocus.focus) {
            followingWarning = false
            return
        }
        const origin = originWarning
        let row = null
        for (const child of notes.children) {
            if (child instanceof JumpRow && child.visible && child.target === origin.key
                && child.issue?.reason === origin.reason && child.issue.name === origin.name) {
                row = child
                break
            }
        }
        // A disappearing alert must not leave Enter pointed at its replacement.
        warningFocus = row || report
        if (!warningFocus.focus) warningFocus.forceActiveFocus()
        const maxOffset = Math.max(0, height - edge.height - (row?.height || 0))
        const y = row ? row.mapToItem(stack, 0, 0).y - Math.min(origin.offset, maxOffset) : origin.scroll
        scroll(y - contentY, false)
        if (!row && dataNow) followingWarning = false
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
        const ram = bytes => Units.memory(bytes).replace(" ", "\u00a0")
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
        if (!snapshot.observed) return words.t("notMeasured")
        const parts = []
        if (!recent.length && expanded) {
            const fullWindow = lastReading - firstReading >= 300000
            parts.push(words.t(readings < 2 ? "checking" : fullWindow ? "insights.clearFive" : "nothingFound"))
        }
        if (expanded) {
            parts.push(snapshot.observed === 1 ? words.t("checkedOne")
                : words.t("checked").arg(Units.pretty(snapshot.observed, "")))
            if (recent.length) parts.push(words.t("kept"))
            else if (readings >= 2) parts.push(words.t("noEvents"))
        }
        if (snapshot.partial) parts.push(words.t("someMissing"))
        return parts.join(" ")
    }

    function evidence(entry) {
        if (!entry) return ""
        const lines = []
        const counters = entry.resource === "memory" ? ["oomKill", "max", "high"]
            : entry.resource === "cpu" ? ["throttled"] : []
        for (const key of counters) {
            if (entry.events?.[key] > 0)
                lines.push(words.t("observed." + key)
                    .arg(Units.pretty(entry.events[key], "")).arg(Units.pretty(entry.seconds, "sec")))
        }
        if (entry.pressure != null)
            lines.push(words.t("stall").arg(words.t(entry.resource)).arg(Units.pretty(entry.pressure, "%")))
        if (entry.resource === "memory") {
            if (entry.current != null) lines.push(words.t("inUse").arg(Units.memory(entry.current)))
            if (entry.high != null) lines.push(words.t("soft").arg(Units.memory(entry.high)))
            if (entry.limit != null) lines.push(words.t("hard").arg(Units.memory(entry.limit)))
        }
        if (entry.resource === "cpu" && entry.quota != null)
            lines.push(words.t("quota").arg(Units.pretty(entry.quota,"",2)))
        return lines.join("   ·   ")
    }

    component Note: Ink {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        font.pixelSize: C.Style.font.bodySmall
        opacity: .85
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
            RowLayout {
                id: activityHeading
                Layout.fillWidth: true
                spacing: report.gap
                Heading {
                    Layout.minimumWidth: 0
                    elide: Text.ElideRight
                    text: report.words.t("health.title")
                }
                Press {
                    id: details
                    text: report.words.t(report.expanded ? "hideTechnicalDetails" : "technicalDetails")
                    onActiveFocusChanged: if (activeFocus) report.reveal(details)
                    onClicked: report.expanded = !report.expanded
                }
            }
            HealthNotes {
                id: notes
                session: report.session
                expanded: report.expanded
                onInspect: (key, row) => report.openWarning(key, row)
                onReveal: item => report.reveal(item)
                onIssuesChanged: if (report.followingWarning) positionWarning.restart()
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
                model: report.findings.length
                ColumnLayout {
                    id: finding
                    required property int index
                    readonly property var event: report.findings[index]
                    Layout.fillWidth: true
                    spacing: C.Style.space(4)
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: report.gap
                        Ink {
                            Layout.fillWidth: true
                            font.bold: true
                            text: finding.event?.name || ""
                            elide: Text.ElideMiddle
                        }
                        Ink {
                            text: Qt.formatTime(new Date(finding.event?.time ?? 0), "hh:mm:ss")
                            opacity: .85
                        }
                    }
                    Ink {
                        Layout.fillWidth: true
                        maximumLineCount: 4
                        wrapMode: Text.Wrap
                        text: !finding.event ? "" : report.words.t("finding." +
                            (finding.event.reason === "pressure" ? finding.event.resource : finding.event.reason))
                    }
                    Note {
                        visible: !!text
                        text: finding.event ? report.words.t(finding.event.reason === "pressure"
                            ? "health.groupWait" : "health.tip." + finding.event.reason) : ""
                    }
                    Note {
                        visible: report.expanded
                        text: visible ? report.evidence(finding.event) : ""
                    }
                    Note {
                        visible: report.expanded
                        text: finding.event?.path || ""
                        wrapMode: Text.WrapAnywhere
                    }
                    Press {
                        id: viewTasks
                        text: report.words.t("viewTasks")
                        enabled: !report.session.paused && !!finding.event?.path
                        opacity: enabled ? 1 : 0.5
                        onActiveFocusChanged: if (activeFocus) report.reveal(viewTasks)
                        onClicked: {
                            const entry = finding.event
                            if (entry?.path && !report.session.paused)
                                report.inspectJobs(entry.resource === "disk" ? "io" : entry.resource, entry.path, entry.name)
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
                    opacity: .82
                    text: count === 1 ? report.words.t("work.oneProcess")
                        : report.words.t("work.processCount").arg(Units.number(count, 0))
                }
            }
            Repeater {
                model: ["cpu", "memory", "io"]
                ColumnLayout {
                    id: resource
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
                        opacity: .82
                        leftPadding: C.Style.space(10)
                        bottomPadding: C.Style.space(3)
                    }
                    // Fixed row slots retain keyboard focus across live samples.
                    Repeater {
                        model: report.roomy || report.expanded ? 3 : 1
                        JumpRow {
                            id: leader
                            required property int index
                            readonly property var task: resource.tasks[index]
                            visible: !index || !!task
                            Layout.fillWidth: true
                            implicitHeight: reading.implicitHeight + C.Style.space(report.tall ? 16 : 9)
                            target: report.session.paused ? "" : task?.key || ""
                            description: resource.caption + " " + name.text + " " + amount.text
                            onFollow: key => report.inspectProcess(resource.modelData, key)
                            onActiveFocusChanged: if (activeFocus) report.reveal(leader)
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
                                    text: {
                                        if (!report.loaded) return report.words.t("loading")
                                        if (!leader.task && report.readings < 2 && resource.modelData !== "memory")
                                            return report.words.t("sampling")
                                        if (!leader.task) return report.words.t("noActivity")
                                        if (!report.expanded) return leader.task.name
                                        return leader.task.name + " · " + report.words.t("work.pid") + " " + leader.task.pid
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
                                    opacity: .86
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
