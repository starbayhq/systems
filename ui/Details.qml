pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import qs.Commons as C
import qs.Ui as Ui
import "Overview.js" as Overview
import "Tone.js" as Tone
import "Units.js" as Units

Flickable {
    id: view
    required property var session
    required property string channel
    property var summaryIssue: null
    signal inspectJobs(string field)
    signal engaged()
    onTechnicalChanged: {
        if (technical) engaged()
        if (channel.startsWith("gpu:")) session.gpuTechnical = technical
    }
    readonly property var words: session.strings
    readonly property color accent: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
    readonly property var item: session.meters.find(m => m.key === channel)
    readonly property bool supportsHistory: !!session.trends && ["cpu","memory","gpu"].includes(kind)
    readonly property bool historical: supportsHistory && session.trendSpan > 0
    onHistoricalChanged: {
        revealAfterLayout.stop()
        contentY = 0
        if (historical) graph.pinned = null
    }
    readonly property string kind: item?.kind ?? ""
    readonly property string column: ({cpu:"cpu",memory:"memory",disk:"io"})[kind] ?? ""
    readonly property var facts: item?.facts || []
    property bool technical: false
    readonly property var everyday: ({
        cpu: ["Temperature"],
        memory: ["Used", "Available", "Total"],
        gpu: ["Temperature"],
        disk: ["Read", "Write"],
        network: ["Download", "Upload"],
        battery: ["Status"]
    })[kind] || []
    readonly property var rateLabels: ({
        Read: "readRateLabel", Write: "writeRateLabel",
        Download: "downloadRate", Upload: "uploadRate"
    })
    readonly property var summary: facts.filter(fact => everyday.includes(fact[0]))
    readonly property var graphicsMemory: {
        if (kind !== "gpu" || technical || item?.sleeping) return null
        const used = facts.find(f => f[0] === "VRAM used")?.[1]
        const total = facts.find(f => f[0] === "VRAM total")?.[1]
        if (!Number.isFinite(used) || !Number.isFinite(total) || total <= 0 || used < 0 || used > total)
            return null
        return {used, total}
    }
    readonly property bool transfers: kind === "network" || kind === "disk"
    property string direction: ""
    readonly property string rateField: transfers && everyday.includes(direction) ? direction : ""
    readonly property real currentValue: (rateField ? Overview.fact(item, rateField) : item?.value) ?? NaN
    readonly property bool rateSummary: transfers && !technical
    readonly property var received: technical && kind === "network" ? Overview.fact(item, "Received") : null
    readonly property var sent: technical && kind === "network" ? Overview.fact(item, "Sent") : null
    readonly property bool showCounters: Number.isFinite(received) || Number.isFinite(sent)
    readonly property var displayed: showCounters ? facts.filter(f => f[0] !== "Received" && f[0] !== "Sent")
        : technical ? facts : rateSummary ? [] : summary
    readonly property bool hasDetails: facts.length > summary.length || !!item?.cores?.length
        || !!item?.drives?.length || !!item?.interfaces?.length || !!item?.volumes?.length || !!item?.devices?.length
    readonly property bool slim: width < C.Style.space(504)
    readonly property string unit: Units.suffix(kind)
    readonly property int gap: C.Style.space(14)
    contentWidth: width
    contentHeight: stack.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollEdge { viewport: view }
    Controls.ScrollBar.vertical: Controls.ScrollBar {
        policy: view.contentHeight > view.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
    }
    onChannelChanged: {
        revealAfterLayout.stop()
        technical = false
        direction = ""
        contentY = 0
    }
    function cancelOverlay() {
        if (!historical) return capacity.cancel()
        if (!history.item?.cancel()) session.trendSpan = 0
        return true
    }
    function formatValue(value, unit) {
        if (unit === "B" && (kind === "memory" || kind === "gpu")) return Units.memory(value)
        return Units.friendly(value, unit)
    }
    Timer {
        id: revealAfterLayout
        interval: 0
        onTriggered: {
            if (!disclosure.visible) return
            stack.ensurePolished()
            // Keep the control in reach, including when collapsing a long list.
            if (view.technical) view.scrollBy(factDivider.y - view.gap - view.contentY)
            else {
                view.scrollBy(0)
                view.reveal(disclosure)
            }
        }
    }
    function scrollBy(n) { contentY = Math.min(Math.max(contentHeight-height, 0), Math.max(0, contentY+n)) }
    function scrollByKey(n) {
        scrollBy(n)
        // Keep a control focused while it can still be seen. Scrolling to
        // reveal a new Tab target must never immediately take that focus away.
        const control = view.Window.window?.activeFocusItem
        if (control instanceof Press && !control.inView()) forceActiveFocus()
    }
    function reveal(button) {
        const top = button.mapToItem(contentItem, 0, 0).y - contentY
        if (top < gap || button.height > height - gap * 2) scrollBy(top - gap)
        else if (top + button.height > height - gap) scrollBy(top + button.height + gap - height)
    }
    function revealGraph() {
        const extent = stats.y + stats.height - chart.y
        if (extent + gap * 2 > height || chart.y < contentY + gap) reveal(chart)
        else reveal(stats)
    }
    Keys.onDownPressed: scrollByKey(C.Style.space(46))
    Keys.onUpPressed: scrollByKey(-C.Style.space(46))
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Escape && cancelOverlay()) event.accepted = true
        else if (event.key === Qt.Key_PageUp) scrollByKey(-height * .85)
        else if (event.key === Qt.Key_PageDown) scrollByKey(height * .85)
        else if (historical && activeFocus && history.item?.navigate(event)) event.accepted = true
        else if (!historical && (activeFocus || graph.activeFocus) && graph.ready && !event.modifiers) {
            const key = C.Util.readingKey(event)
            if (key === Qt.Key_Left || key === Qt.Key_Right) graph.step(key === Qt.Key_Left ? -1 : 1)
            else if (key === Qt.Key_Home || key === Qt.Key_End) graph.select(key === Qt.Key_Home ? 0 : graph.series.length - 1)
            else if (key === Qt.Key_Escape && graph.pinned) graph.pinned = null
            else return
        } else return
        event.accepted = true
    }

    ColumnLayout {
        id: stack
        x: view.gap
        width: Math.max(view.width - view.gap*2, 0)
        spacing: view.transfers ? C.Style.space(9) : view.gap
        RowLayout {
            id: headline
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                spacing: C.Style.space(5)
                Ink {
                    Layout.fillWidth: true
                    text: view.item ? Overview.label(view.item, view.session.meters, view.words) : view.words.t("removed")
                    font.bold: true
                    font.pixelSize: C.Style.font.heading
                }
                Ink {
                    Layout.fillWidth: true
                    text: {
                        const total = view.kind === "memory" ? Overview.fact(view.item, "Total") : null
                        return Number.isFinite(total) ? view.words.t("memoryTotal").arg(view.formatValue(total, "B"))
                            : view.item?.name || ""
                    }
                    opacity: 0.82
                    visible: !!text
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                }
            }
            Ink {
                visible: !!view.item && !view.historical
                Layout.maximumWidth: stack.width * .72
                text: Overview.value(view.item, view.words, view.session.points.length < 2)
                font.bold: true
                font.pixelSize: C.Style.font.display
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: C.Style.font.body
                font.features: ({ "tnum": 1 })
            }
        }
        HealthNotes {
            id: notes
            session: view.session
            channel: view.channel
            summaryIssue: view.summaryIssue
            expanded: view.technical
            enabled: !view.historical
        }
        RowLayout {
            id: ranges
            visible: view.supportsHistory
            Layout.fillWidth: true
            spacing: C.Style.space(6)
            Ink {
                text: view.words.t("trends.title")
                font.bold: true
                visible: stack.width > intervals.implicitWidth + C.Style.space(102)
                Layout.fillWidth: true
                Layout.rightMargin: view.gap
            }
            Ui.ButtonGroup {
                id: intervals
                objectName: "trend-ranges"
                enabled: !view.session.paused && !view.session.pausePending && !view.session.trendChange
                opacity: enabled ? 1 : .55
                fontFamily: C.Style.font.menuFamily
                fontSize: C.Style.font.bodySmall
                foreground: C.Color.menu.text
                accent: view.accent
                value: String(view.session.trendSpan)
                options: [0,3600,86400,604800,2592000].map(n =>
                    ({value:String(n), label:view.words.t(n ? "trends." + n : "live")}))
                onChanged: choice => {
                    view.engaged()
                    view.session.trendSpan = Number(choice)
                }
                onActiveFocusChanged: if (activeFocus) view.reveal(intervals)
            }
        }
        Loader {
            id: history
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            active: view.historical
            visible: active
            sourceComponent: ResourceHistory {
                session: view.session
                meter: view.item
                viewportHeight: view.height
                onReveal: target => view.reveal(target)
            }
        }
        // The figure that brought the user here is cumulative or about space.
        // Keep it separate from the live rate measured by the graph.
        TrafficHistory {
            meter: view.kind === "network" ? view.item : null
            viewportHeight: view.height
            words: view.words
            session: view.session
            onRevealButton: button => view.reveal(button)
        }
        Capacity {
            id: capacity
            meter: view.kind === "disk" ? view.item : null
            words: view.words
            session: view.session
            technical: view.technical
            onEngaged: view.engaged()
            onReturnFocus: view.forceActiveFocus()
            onReveal: item => view.reveal(item)
        }
        Ui.PanelSeparator { Layout.fillWidth: true; visible: view.kind === "network" || capacity.visible }
        Loader {
            active: view.kind === "network"
            visible: active
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            sourceComponent: NetworkApps {
                session: view.session
                onReveal: target => view.reveal(target)
            }
        }
        GridLayout {
            visible: view.transfers
            Layout.fillWidth: true
            columns: view.slim ? 2 : 3
            rowSpacing: C.Style.space(6)
            columnSpacing: C.Style.space(10)
            Ui.PanelSectionHeader {
                fontFamily: C.Style.font.menuFamily
                Layout.fillWidth: true
                text: view.transfers ? view.words.t("graph." + view.kind) : ""
                color: C.Color.menu.text
                fontSize: C.Style.font.body
            }
            Ui.ButtonGroup {
                id: directions
                Layout.row: view.slim ? 1 : 0
                Layout.column: view.slim ? 0 : 1
                Layout.columnSpan: view.slim ? 2 : 1
                fontFamily: C.Style.font.menuFamily
                fontSize: C.Style.font.bodySmall
                foreground: C.Color.menu.text
                accent: view.accent
                value: view.rateField
                options: view.transfers ? [{value:"", label:view.words.t("graph.combined")}]
                    .concat(view.everyday.map(key => ({value:key, label:view.words.t(key)}))) : []
                onChanged: choice => view.direction = choice
                onActiveFocusChanged: if (activeFocus) view.reveal(directions)
            }
            Ink {
                Layout.row: 0
                Layout.column: view.slim ? 1 : 2
                Layout.minimumWidth: C.Style.space(94)
                horizontalAlignment: Text.AlignRight
                text: view.formatValue(graph.probe ? graph.value : view.currentValue, view.unit)
                font.bold: true
                font.features: ({ "tnum": 1 })
            }
        }
        Ink {
            id: explanation
            visible: !!view.item && !view.historical
            Layout.fillWidth: true
            text: {
                if (!view.kind) return ""
                if (view.item?.sleeping) return view.words.t("explain.asleep")
                if (view.kind !== "gpu") return view.words.t("explain." + view.kind)
                const count = view.item?.displays
                if (count === 0) return view.words.t("gpu.secondary")
                if (count > 0) return view.words.tn("gpu.driving", count).arg(C.I18n.formatNumber(count))
                return view.words.t("explain.gpu")
            }
            wrapMode: Text.WordWrap
            maximumLineCount: 5
        }
        Item {
            id: chart
            visible: !!view.item && !view.item.sleeping && !view.historical
            Layout.fillWidth: true
            implicitHeight: {
                const base = view.kind === "network" ? C.Style.space(view.slim ? 72 : 94)
                                                      : C.Style.space(view.slim ? 110 : 150)
                if (view.kind === "cpu" && !view.technical) {
                    // Leave room for the two attribution lines even before a
                    // sample is pointed at. The graph must not move under the cursor.
                    const fixed = headline.implicitHeight + explanation.implicitHeight + stats.implicitHeight
                        + actions.implicitHeight + factDivider.implicitHeight + factsGrid.implicitHeight
                        + 9 * stack.spacing + ranges.implicitHeight
                        + C.Style.font.body + C.Style.font.bodySmall
                    const advice = notes.visible ? notes.implicitHeight + stack.spacing : 0
                    return Math.max(notes.visible ? C.Style.space(110) : base, Math.floor(view.height - fixed - advice))
                }
                return base + Math.max(0, Math.min(C.Style.space(210), Math.round((view.height - C.Style.space(500)) * .65)))
            }
            ColumnLayout {
                id: axis
                anchors { top: parent.top; bottom: parent.bottom; left: parent.left }
                visible: graph.ready && (!graph.rate || graph.high > 0)
                spacing: 0
                component Tick: Ink {
                    required property real value
                    Layout.alignment: Qt.AlignRight
                    font.pixelSize: C.Style.font.bodySmall
                    font.features: ({ "tnum": 1 })
                    opacity: 0.76
                    text: view.unit === "%" ? Units.pretty(value, "%", 0) : view.formatValue(value, view.unit)
                }
                Tick { id: topTick; value: graph.maxY }
                Item { Layout.fillHeight: true }
                Tick { value: graph.maxY / 2 }
                Item { Layout.fillHeight: true }
                Tick { value: 0 }
            }
            History {
                id: graph
                tint: view.accent
                anchors.fill: parent
                anchors.leftMargin: axis.visible ? axis.width + C.Style.space(9) : 0
                anchors.topMargin: Math.max(0, Math.round(topTick.implicitHeight / 2) - 3)
                anchors.bottomMargin: anchors.topMargin
                samples: view.session.points
                channel: view.rateField || view.channel
                rate: view.transfers
                span: view.session.span
                readonly property bool ready: visible && readings.length >= 2
                property var pinned: null
                onPinnedChanged: if (pinned) view.engaged()
                readonly property var probe: !ready ? null : pinned || (cursor.hovered ? nearest(cursor.point.position.x) : null)
                readonly property real value: probe?.values[channel] ?? NaN
                activeFocusOnTab: activeFocus || ready
                Accessible.role: Accessible.Slider
                Accessible.name: view.rateField ? view.words.t(view.rateLabels[view.rateField])
                    : view.transfers ? view.words.t("graph." + view.kind)
                    : view.item ? Overview.label(view.item, view.session.meters, view.words) : ""
                Accessible.description: timeLabel.text + " " + (graph.probe ? pointLabel.text
                    : view.formatValue(view.currentValue, view.unit))
                    + (graph.pinned && keyHint.visible ? " " + keyHint.label : "")
                    + (appReading.visible ? " " + appReading.text : "")
                    + (memoryNote.visible ? " " + memoryNote.text : "")
                    + (processReading.visible ? " " + processReading.text : "")
                Accessible.onIncreaseAction: step(1)
                Accessible.onDecreaseAction: step(-1)
                onActiveFocusChanged: {
                    if (activeFocus) view.revealGraph()
                    else pinned = null
                }
                onChannelChanged: pinned = null
                onSeriesChanged: if (!series.length || pinned?.at < series[0].at) pinned = null
                function select(index) {
                    if (!ready) return
                    forceActiveFocus()
                    pinned = series[Math.max(0, Math.min(series.length - 1, index))]
                }
                function step(direction) {
                    const index = probe ? series.findIndex(p => p.at === probe.at) : series.length - 1
                    select(index + direction)
                }
                HoverHandler {
                    id: cursor
                    enabled: graph.ready
                    cursorShape: Qt.CrossCursor
                }
                TapHandler {
                    enabled: graph.ready
                    onTapped: point => {
                        const sample = graph.nearest(point.position.x)
                        graph.forceActiveFocus()
                        graph.pinned = graph.pinned?.at === sample.at ? null : sample
                    }
                }
                // Keep the cursor on its own layer so scrubbing never repaints the canvas.
                Rectangle {
                    visible: !!graph.probe
                    x: graph.probe ? Math.round(graph.xAt(graph.probe.at)) : 0
                    width: 1
                    height: graph.height
                    color: Qt.alpha(graph.foreground, 0.65)
                    Rectangle {
                        visible: Number.isFinite(graph.value)
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: visible ? graph.yAt(graph.value) - height / 2 : 0
                        width: C.Style.space(8)
                        height: width
                        radius: width / 2
                        color: graph.tint
                        border.color: graph.foreground
                    }
                }
                Rectangle {
                    anchors.fill: parent
                    visible: graph.activeFocus && !graph.pinned
                    color: "transparent"
                    border.color: view.accent
                }
            }
            Ink {
                anchors.centerIn: parent
                visible: graph.readings.length < 2
                text: !Number.isFinite(view.currentValue) && view.session.points.length > 1
                    ? view.words.t("noValue") : view.words.t("sampling")
            }
        }
        RowLayout {
            id: stats
            visible: graph.ready && !view.historical
            Layout.fillWidth: true
            spacing: view.gap
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: C.Style.space(176)
                spacing: C.Style.space(3)
                Ink {
                    id: timeLabel
                    Layout.fillWidth: true
                    text: {
                        if (!graph.probe) return view.words.t("window").arg(view.formatValue(Math.round(graph.duration), "s"))
                        const relative = graph.probe.at === graph.end ? view.words.t("graph.latest")
                            : view.words.t("graph.earlier").arg(view.formatValue(Math.max(1, Math.round(graph.end - graph.probe.at)), "s"))
                        const time = graph.probe.time ? Qt.formatTime(new Date(graph.probe.time), "hh:mm:ss") : ""
                        // Keep the value legible even when the shortcut won't fit beside it.
                        if (graph.pinned && !keyHint.visible)
                            return view.words.t("graph.pinned") + " · " + (time || relative)
                        return !time ? relative : view.slim ? time : time + " · " + relative
                    }
                    font.pixelSize: C.Style.font.bodySmall
                    opacity: 0.75
                }
                // The key hint and sampled value share a fixed-height slot so
                // hovering over the graph doesn't move the controls below it.
                Item {
                    Layout.fillWidth: true
                    implicitHeight: Math.max(pointLabel.implicitHeight, keyHint.implicitHeight)
                    Ink {
                        id: pointLabel
                        anchors.fill: parent
                        visible: !!graph.probe
                        text: Number.isFinite(graph.value)
                            ? view.formatValue(graph.value, view.unit) : view.words.t("noReading")
                        font.bold: true
                    }
                    KeyHint {
                        id: keyHint
                        anchors.verticalCenter: parent.verticalCenter
                        x: graph.pinned ? Math.ceil(pointLabel.implicitWidth) + C.Style.space(8) : 0
                        width: Math.min(implicitWidth, Math.max(0, parent.width - x))
                        visible: graph.activeFocus && (!graph.probe || (!!graph.pinned && x + implicitWidth <= parent.width))
                        label: view.words.t(graph.pinned ? "graph.pinned" : "graph.keys")
                        keyText: graph.pinned ? "Esc" : "← →"
                    }
                }
            }
            Repeater {
                model: view.rateSummary ? view.everyday : ["low","mean","peak"]
                ColumnLayout {
                    id: stat
                    required property string modelData
                    readonly property var values: graph.readings
                    visible: view.rateSummary || modelData === "peak"
                        || stats.width >= Math.max(C.Style.space(380), C.Style.font.body * 31)
                    Layout.fillWidth: true
                    Layout.preferredWidth: C.Style.space(view.rateSummary ? 124 : 98)
                    spacing: C.Style.space(3)
                    Ink {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignRight
                        text: view.words.t(view.rateSummary && !view.slim
                            ? view.rateLabels[stat.modelData] || stat.modelData : stat.modelData)
                        opacity: 0.75
                        font.pixelSize: C.Style.font.bodySmall
                    }
                    Ink {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignRight
                        font.features: ({ "tnum": 1 })
                        text: {
                            if (view.rateSummary) {
                                const speed = graph.probe ? graph.probe.values[stat.modelData]
                                    : Overview.fact(view.item, stat.modelData)
                                return Number.isFinite(speed) ? view.formatValue(speed, view.unit) : view.words.t("noReading")
                            }
                            if (!stat.values.length) return "—"
                            return view.formatValue(stat.modelData === "low" ? Math.min(...stat.values)
                                : stat.modelData === "peak" ? graph.high
                                : stat.values.reduce((sum,n) => sum+n, 0) / stat.values.length, view.unit)
                        }
                    }
                }
            }
        }
        GridLayout {
            id: actions
            readonly property bool stacked: stack.width < inspect.implicitWidth + tracking.implicitWidth + 2 * columnSpacing
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            visible: !view.historical && !!view.column
            columns: stacked ? 1 : 3
            columnSpacing: C.Style.space(7)
            rowSpacing: C.Style.space(6)
            Press {
                id: inspect
                Layout.alignment: Qt.AlignLeft | Qt.AlignVCenter
                Layout.maximumWidth: stack.width
                enabled: !view.session.paused
                opacity: enabled ? 1 : 0.48
                onActiveFocusChanged: if (inspect.activeFocus) view.reveal(inspect)
                text: view.column ? view.words.t("inspect." + view.column) : ""
                onClicked: view.inspectJobs(view.column)
            }
            Item { visible: !actions.stacked; Layout.fillWidth: true }
            Setting {
                id: tracking
                Layout.alignment: (actions.stacked ? Qt.AlignLeft : Qt.AlignRight) | Qt.AlignVCenter
                Layout.maximumWidth: stack.width
                enabled: !view.session.paused
                opacity: tracking.enabled ? 1 : 0.48
                checked: view.session.trackApps
                text: view.words.t("graph.trackApps")
                tooltipText: view.words.t("graph.trackHint")
                onActiveFocusChanged: if (tracking.activeFocus) view.reveal(tracking)
                onClicked: if (tracking.enabled) {
                    view.engaged()
                    view.session.trackApps = !view.session.trackApps
                }
            }
        }
        // An untracked sample has nothing to show unless tracking is on.
        // Moving across an ordinary graph should leave the controls in place.
        ColumnLayout {
            id: attribution
            readonly property var point: visible ? graph.probe || graph.series[graph.series.length - 1] : null
            readonly property var app: point?.apps?.[view.column]
            readonly property var process: point?.leaders?.[view.column]
            readonly property string unit: ({cpu:"%", memory:"B", io:"B/s"})[view.column] ?? ""
            visible: !view.historical && !!view.column
                && (view.session.trackApps || !!graph.probe?.apps || !!graph.probe?.leaders)
            Layout.fillWidth: true
            spacing: C.Style.space(4)
            Ink {
                id: appReading
                Layout.fillWidth: true
                visible: view.session.trackApps || !!attribution.point?.apps || !attribution.point?.leaders
                text: {
                    if (!attribution.point?.apps)
                        return view.words.t(graph.probe || view.session.paused ? "graph.notTracked" : "graph.waitForApps")
                    if (!attribution.app) return view.words.t("graph.noApp")
                    return view.words.t(view.kind === "disk" && view.rateField ? "graph.diskApp" : "graph.app").arg(attribution.app.name)
                        .arg(view.formatValue(attribution.app.value, attribution.unit))
                }
                elide: Text.ElideMiddle
                opacity: attribution.app ? 1 : 0.78
                font.features: ({ "tnum": 1 })
            }
            Ink {
                id: memoryNote
                Layout.fillWidth: true
                visible: view.column === "memory" && !!attribution.app
                text: view.words.t("graph.memoryHint")
                font.pixelSize: C.Style.font.bodySmall
                opacity: 0.78
                wrapMode: Text.WordWrap
                maximumLineCount: 2
            }
            Ink {
                id: processReading
                Layout.fillWidth: true
                visible: !!attribution.point?.leaders
                text: attribution.process ? view.words.t("atTime").arg(attribution.process.name)
                    .arg(view.formatValue(attribution.process.value, attribution.unit)) : view.words.t("noLeader")
                elide: Text.ElideMiddle
                font.pixelSize: C.Style.font.bodySmall
                font.features: ({ "tnum": 1 })
            }
        }
        RowLayout {
            id: factDivider
            Layout.fillWidth: true
            visible: !view.historical && (view.hasDetails || factsGrid.visible)
            spacing: C.Style.space(6)
            Ui.PanelSeparator { Layout.fillWidth: true; Layout.minimumWidth: 0 }
            Press {
                id: disclosure
                visible: view.hasDetails
                bordered: false
                text: view.words.t(view.technical ? "hideTechnicalDetails" : "technicalDetails")
                implicitWidth: Math.ceil(disclosureBody.implicitWidth) + 2 * horizontalPadding
                Layout.minimumWidth: implicitWidth
                Accessible.expandable: true
                Accessible.expanded: view.technical
                contentItem: RowLayout {
                    id: disclosureBody
                    spacing: C.Style.space(8)
                    Ink {
                        text: disclosure.text
                        font.pixelSize: C.Style.font.bodySmall
                        Layout.minimumWidth: implicitWidth
                    }
                    Ink {
                        text: "›"
                        rotation: view.technical ? -90 : 90
                        font.pixelSize: C.Style.font.heading
                        font.bold: true
                        Accessible.ignored: true
                    }
                }
                onActiveFocusChanged: if (activeFocus) view.reveal(disclosure)
                onClicked: {
                    view.technical = !view.technical
                    revealAfterLayout.restart()
                }
            }
        }
        GridLayout {
            id: factsGrid
            // Keep Used, Available and Total together in a small desktop tile.
            readonly property bool memoryFits: view.kind === "memory"
                && stack.width >= 3 * C.Style.space(112) + 2 * columnSpacing
            Layout.fillWidth: true
            visible: !view.historical && (view.displayed.length > 0 || !!view.graphicsMemory)
            columns: view.graphicsMemory ? (view.slim || !view.displayed.length ? 1 : 2)
                : Math.min(view.slim && !memoryFits ? 2 : 3, Math.max(1, view.displayed.length))
            rowSpacing: view.gap
            columnSpacing: view.gap
            Repeater {
                model: view.displayed.length
                ColumnLayout {
                    id: cell
                    required property int index
                    readonly property var fact: view.displayed[index]
                    Layout.fillWidth: true
                    Layout.alignment: view.graphicsMemory ? Qt.AlignTop : Qt.AlignVCenter
                    Layout.preferredWidth: 1
                    spacing: C.Style.space(5)
                    Ink {
                        id: factLabel
                        Layout.fillWidth: true
                        text: !cell.fact ? "" : view.words.t(view.technical ? cell.fact[0]
                            : view.rateLabels[cell.fact[0]] || cell.fact[0])
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        opacity: 0.78
                        font.pixelSize: C.Style.font.bodySmall
                    }
                    Ink {
                        Layout.fillWidth: true
                        Accessible.name: factLabel.text + " " + (cell.fact?.[1] == null ? view.words.t("noReading") : text)
                        text: !cell.fact ? "" : cell.fact[1] == null && !view.technical
                            ? view.words.t("noReading") : typeof cell.fact[1] === "boolean"
                            ? view.words.t(cell.fact[1] ? "activeFlag" : "inactiveFlag")
                            : view.formatValue(cell.fact[1], cell.fact[2])
                        font.pixelSize: C.Style.font.title
                        font.bold: true
                        font.features: ({ "tnum": 1 })
                    }
                }
            }
            ColumnLayout {
                visible: !!view.graphicsMemory
                Layout.fillWidth: true
                Layout.preferredWidth: 2
                spacing: C.Style.space(5)
                Ink {
                    id: memoryLabel
                    Layout.fillWidth: true
                    text: view.words.t("gpu.memory")
                    font.pixelSize: C.Style.font.bodySmall
                    opacity: 0.78
                }
                Ink {
                    Layout.fillWidth: true
                    text: view.graphicsMemory ? view.words.t("gpu.memoryUse")
                        .arg(Units.memory(view.graphicsMemory.used))
                        .arg(Units.memory(view.graphicsMemory.total)) : ""
                    Accessible.name: memoryLabel.text + " " + text
                    font.pixelSize: C.Style.font.title
                    font.bold: true
                    font.features: ({ "tnum": 1 })
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                }
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: C.Style.space(5)
                    color: Qt.alpha(C.Color.menu.text, 0.13)
                    Rectangle {
                        anchors.left: parent.left
                        height: parent.height
                        width: view.graphicsMemory ? parent.width * view.graphicsMemory.used / view.graphicsMemory.total : 0
                        color: view.accent
                    }
                }
            }
        }
        GpuApps {
            visible: !view.historical && view.kind === "gpu" && !!view.item?.canListApps && !view.item?.sleeping
            session: view.session
            channel: view.channel
            words: view.words
            onRevealButton: button => view.reveal(button)
        }
        ColumnLayout {
            visible: view.showCounters
            Layout.fillWidth: true
            spacing: C.Style.space(3)
            Ink {
                Layout.fillWidth: true
                text: view.words.t("traffic.counters").arg(view.formatValue(view.received, "B"))
                    .arg(view.formatValue(view.sent, "B"))
                font.features: ({ "tnum": 1 })
                wrapMode: Text.WordWrap
                maximumLineCount: 2
            }
            Ink {
                Layout.fillWidth: true
                text: view.words.t("traffic.resets")
                font.pixelSize: C.Style.font.bodySmall
                opacity: 0.78
                wrapMode: Text.WordWrap
                maximumLineCount: 3
            }
        }
        Ink {
            visible: view.technical && !!view.item?.seconds
            Layout.fillWidth: true
            text: view.words.t("networkNote").arg(Units.pretty(view.item?.seconds, "sec"))
            opacity: 0.78
            maximumLineCount: 3
            wrapMode: Text.WordWrap
            font.pixelSize: C.Style.font.bodySmall
        }
        Transfers { meter: view.item; words: view.words; technical: view.technical }
        Ink {
            visible: !view.historical && view.technical && view.facts.some(f => f[0] === "Pressure (10s)")
            Layout.fillWidth: true
            text: view.words.t("pressureHint")
            opacity: .78
            font.pixelSize: C.Style.font.bodySmall
            maximumLineCount: 3
            wrapMode: Text.WordWrap
        }
        ColumnLayout {
            Layout.fillWidth: true
            visible: !view.historical && view.technical && view.kind === "cpu" && !!view.item?.cores?.length
            spacing: C.Style.space(7)
            Ink { text: view.words.t("cores"); font.bold: true }
            GridLayout {
                Layout.fillWidth: true
                columns: view.slim ? 4 : 8
                rowSpacing: C.Style.space(5)
                columnSpacing: rowSpacing
                Repeater {
                    model: view.technical ? view.item?.cores?.length || 0 : 0
                    Rectangle {
                        id: thread
                        required property int index
                        readonly property var share: view.item?.cores?.[index]
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: C.Style.space(24)
                        color: Qt.alpha(C.Color.menu.text, .046)
                        Rectangle {
                            height: parent.height
                            width: parent.width * (thread.share || 0) / 100
                            color: Qt.alpha(C.Color.accent, .21)
                        }
                        Ink {
                            anchors.centerIn: parent
                            font.pixelSize: C.Style.font.bodySmall
                            text: C.I18n.formatNumber(thread.index) + "  " + Units.pretty(thread.share, "%", 0)
                        }
                    }
                }
            }
        }
    }
}
