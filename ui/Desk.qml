pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import qs.Ui as Ui
import "Units.js" as Units
import "Health.js" as Health
import "Product.js" as Product
import "Tone.js" as Tone

FocusScope {
    id: desk
    required property var strings
    property DriveJob driveWorker: DriveJob {}
    property string firstPage: "overview"
    property int initialRows: 0
    property bool standalone: false
    property bool windowAvailable: false
    property string page: firstPage
    property string selected: ""
    property string returnTo: "overview"
    property bool returnToReport: false
    property var taskOrigin: null
    property bool tuning: false
    property Item optionsGraph: null
    onTuningChanged: {
        // Options can temporarily cover the whole page. Only a graph
        // should retain its comparison and receive focus on return.
        if (tuning) {
            const item = Window.window?.activeFocusItem
            if (item?.adjustingRange === false) {
                optionsGraph = item
                item.adjustingRange = true
            }
        } else if (optionsGraph) {
            optionsGraph.adjustingRange = false
            optionsGraph = null
        }
    }
    property bool changingPage: false
    // A short tile cannot fit settings, task filters and the inspector together.
    // Keep the current page loaded underneath so selection and scroll position survive.
    readonly property bool optionsPage: tuning && standalone && !engine.failed
        && height < C.Style.space(422) + settingsRow.implicitHeight
    readonly property alias session: engine
    readonly property int inset: C.Style.space(width < C.Style.space(500) ? 12 : 16)
    // Some themes enlarge only the type. Reclaim button padding before
    // sacrificing labels or the seconds in a paused timestamp.
    readonly property bool tight: width < C.Style.font.bodySmall * 28
    readonly property bool small: width - 2 * inset < rail.implicitWidth + C.Style.space(469)
    // Keep a detail selection as the same page when a tile changes width.
    // Only the layout changes, so an open graph and its controls survive.
    readonly property bool splitOverview: standalone && !small && (page === "overview" || page === "detail")
    readonly property bool summary: page === "overview" || splitOverview
    readonly property string channel: page === "detail" ? selected
        : splitOverview ? engine.meters[0]?.key || "" : ""
    readonly property color accent: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
    readonly property int gap: C.Style.space(12)
    readonly property string uptime: engine.uptime == null ? "" : strings.t("uptime").arg(Units.pretty(engine.uptime, "s"))
    signal dismiss()
    signal openWindow()
    // Meters arrive before the list has a count. Keep the reservation until
    // the list can supply its actual height, even on a warm reopen.
    readonly property bool reservingRows: initialRows > 0 && !engine.failed && !rail.count
    implicitHeight: summary ? header.implicitHeight + actions.implicitHeight + 1
                     + (reservingRows ? initialRows * rail.preferredRowSize : rail.implicitHeight)
                     + (reservingRows || status.visible ? status.implicitHeight + gap : 0)
                     + (tuning ? settingsRow.implicitHeight : 0) + gap * (tuning ? 5 : 4)
                   : C.Style.space(634)
    focus: true

    Session {
        id: engine
        driveJob: desk.driveWorker
        followOnRefresh: jobs.item?.following ?? false
        strings: desk.strings
        page: desk.page
        detailKey: desk.channel
        onDismiss: if (!desk.standalone) desk.dismiss()
    }

    function go(where, scoped=false) {
        if (where === "tasks" && page !== "tasks") {
            returnTo = page
            if (engine.query.scope && !scoped)
                engine.change({scope:"", scopeName:"", selected:"", offset:0, mine:false})
        }
        changingPage = where !== page
        tuning = false
        page = where
        if (where !== "tasks") taskOrigin = null
        if (where === "overview" || where === "insights") returnToReport = false
        if (where === "overview") selected = ""
        changingPage = false
        focusPage()
    }
    function focusPage() {
        if (page === "tasks") jobs.item?.forceActiveFocus()
        else if (page === "insights") report.item?.forceActiveFocus()
        else if (page === "detail") detail.item?.forceActiveFocus()
        else {
            rail.alignSelection()
            rail.forceActiveFocus()
        }
    }
    function inspect(key) {
        if (page === "insights") returnToReport = true
        selected = key
        go("detail")
    }
    function toggleOptions() {
        const graph = optionsGraph
        tuning = !tuning
        if (tuning) refreshOptions.forceActiveFocus()
        else if (graph?.visible && graph.enabled) graph.forceActiveFocus()
        else focusPage()
    }
    function showBy(field, scope="", name="", selectedKey="", origin=null) {
        taskOrigin = origin
        engine.followSelection = true
        engine.change({search:"", mode:scope || selectedKey ? "processes" : "apps", selected:selectedKey, expanded:"", offset:0, sort:field,
                       asc:false, mine:!!scope, scope, scopeName:name})
        go("tasks", !!scope)
    }
    function back() {
        if (tuning) { toggleOptions(); return }
        if (detail.item?.cancelOverlay()) return
        if (page === "tasks" && jobs.item?.back()) return
        if (page === "detail" && returnToReport) {
            go("insights")
            report.item?.restoreOrigin()
            return
        }
        if (page === "tasks" && taskOrigin) {
            const origin = taskOrigin
            go("insights")
            report.item?.restoreOrigin(origin)
            return
        }
        if (summary && !standalone) dismiss()
        else go(page === "tasks" ? returnTo : "overview")
    }
    Keys.onEscapePressed: back()
    Keys.onPressed: event => {
        if (event.matches(StandardKey.Find)) {
            if (page !== "tasks" || tuning) go("tasks")
            jobs.item?.focusSearch()
        } else if (event.modifiers === Qt.ControlModifier && event.key === Qt.Key_P) {
            engine.togglePause()
        } else if (event.modifiers === Qt.ControlModifier && event.key === Qt.Key_Comma) toggleOptions()
        else if (event.modifiers === Qt.ControlModifier && event.key === Qt.Key_O && !standalone && windowAvailable) openWindow()
        else if (event.modifiers === Qt.ControlModifier && event.key === Qt.Key_1) go("overview")
        else if (event.modifiers === Qt.ControlModifier && event.key === Qt.Key_2) go("tasks")
        else if (event.modifiers === Qt.ControlModifier && event.key === Qt.Key_3) go("insights")
        else return
        event.accepted = true
    }

    Rectangle {
        anchors.fill: parent
        color: C.Color.menu.background
        radius: desk.standalone ? 0 : C.Style.cornerRadius
    }
    ColumnLayout {
        anchors.fill: parent
        spacing: desk.gap
        RowLayout {
            id: header
            Layout.topMargin: desk.gap
            Layout.leftMargin: desk.inset
            Layout.rightMargin: desk.inset
            Layout.fillWidth: true
            spacing: C.Style.space(desk.tight ? 4 : 8)
            component HeaderButton: Press {
                horizontalPadding: C.Style.space(desk.tight ? 5 : 9)
            }
            Item {
                implicitWidth: C.Style.space(28)
                implicitHeight: implicitWidth
                Horizon {
                    anchors.centerIn: parent
                    visible: desk.summary && !desk.returnToReport && !desk.optionsPage
                    displaySize: C.Style.space(22)
                }
                Press {
                    anchors.fill: parent
                    visible: !desk.summary || desk.returnToReport || desk.optionsPage
                    bordered: false
                    horizontalPadding: C.Style.space(3)
                    text: C.I18n.rightToLeft ? "→" : "←"
                    tooltipText: desk.strings.t(!desk.tuning && jobs.item?.backToService ? "sources.back" : "back")
                    onClicked: desk.back()
                }
            }
            Ink {
                objectName: "pageTitle"
                Layout.fillWidth: true
                font.pixelSize: Math.round(C.Style.font.heading * 1.1)
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: C.Style.font.body
                text: desk.optionsPage ? desk.strings.t("options")
                    : desk.page === "detail" && detail.item?.scrolledTitle ? detail.item.scrolledTitle
                    : desk.strings.t(["tasks","insights"].includes(desk.page) ? desk.page : "title")
                font.bold: true
            }
            HeaderButton {
                objectName: "openWindow"
                visible: !desk.standalone && desk.windowAvailable
                text: desk.tight || desk.width < C.Style.space(engine.paused ? 520 : 420) ? "↗" : desk.strings.t("openWindow")
                keyText: desk.small ? "" : "Ctrl+O"
                tooltipText: desk.strings.t("openWindow") + " (Ctrl+O)"
                onClicked: desk.openWindow()
            }
            Rectangle {
                visible: engine.paused && !engine.failed
                implicitHeight: Math.max(C.Style.space(24), pausedText.implicitHeight + C.Style.space(2))
                implicitWidth: pausedText.implicitWidth + C.Style.space(desk.tight ? 10 : 16)
                radius: C.Style.cornerRadius
                color: Tone.selection(C.Color.menu.text, C.Color.menu.background, Qt.alpha(C.Color.warning, .17))
                Ink {
                    id: pausedText
                    anchors.centerIn: parent
                    text: desk.strings.t("paused")
                    font.bold: true
                    font.pixelSize: C.Style.font.bodySmall
                }
            }
            HeaderButton {
                enabled: engine.canPause
                text: desk.strings.t(engine.paused ? "resume" : "pause")
                onClicked: engine.togglePause()
            }
            HeaderButton {
                enabled: !engine.failed
                text: "···"
                chosen: desk.tuning
                tooltipText: desk.strings.t("options") + " (Ctrl+,)"
                onClicked: desk.toggleOptions()
            }
            HeaderButton {
                text: "×"
                bordered: false
                tooltipText: desk.strings.t("close")
                onClicked: desk.dismiss()
            }
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: C.Style.spacing.hairline
            color: Qt.alpha(C.Color.menu.text, .12)
        }
        JumpRow {
            id: status
            objectName: "health-link"
            readonly property var issue: engine.health?.issues?.[0]
            readonly property color warning: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.warning)
            Layout.fillWidth: true
            Layout.leftMargin: desk.inset
            Layout.rightMargin: desk.inset
            visible: desk.summary && !desk.optionsPage && !engine.failed && engine.meters.length > 0
            implicitHeight: Math.max(headline.implicitHeight, indicator.height) + C.Style.space(10)
            target: issue?.target && issue.target !== desk.channel ? issue.target : "insights"
            description: Health.summary(engine.health, desk.strings)
            Accessible.description: desk.strings.t("health.title")
            onFollow: key => key === "insights" ? desk.go("insights") : desk.inspect(key)
            Rectangle {
                id: indicator
                x: status.inset
                anchors.verticalCenter: parent.verticalCenter
                width: C.Style.space(7)
                height: width
                radius: width / 2
                color: status.issue ? status.warning : engine.health?.status === "clear"
                    ? desk.accent
                    : Qt.alpha(C.Color.menu.text, .45)
            }
            Ink {
                id: destination
                anchors.right: parent.right
                anchors.rightMargin: status.endInset
                anchors.verticalCenter: parent.verticalCenter
                visible: status.width >= C.Style.space(620)
                color: status.highlight
                font.pixelSize: C.Style.font.bodySmall
                text: desk.strings.t(status.target === "insights" ? "health.title"
                    : status.target.startsWith("gpu:") ? "gpu" : status.target)
            }
            Ink {
                id: headline
                anchors.fill: parent
                anchors.leftMargin: indicator.x + indicator.width + C.Style.space(8)
                anchors.rightMargin: status.endInset + (destination.visible ? destination.implicitWidth + desk.gap : 0)
                text: status.description
                wrapMode: Text.Wrap
                maximumLineCount: 3
                font.bold: !!status.issue
                color: status.issue ? C.Color.menu.text : Tone.secondary(C.Color.menu.text, status.surface, .9)
            }
        }
        GridLayout {
            id: settingsRow
            readonly property bool stacked: desk.width < Math.max(C.Style.space(875), C.Style.font.body * 64)
            visible: desk.tuning
            Layout.fillWidth: true
            Layout.leftMargin: desk.inset + (desk.summary && !desk.optionsPage ? C.Style.space(10) : 0)
            Layout.rightMargin: Layout.leftMargin
            columns: stacked ? 2 : 5
            rowSpacing: C.Style.space(6)
            columnSpacing: desk.gap
            Ink { text: desk.strings.t("refresh"); Layout.fillWidth: settingsRow.stacked }
            Ui.ButtonGroup {
                id: refreshOptions
                Layout.alignment: Qt.AlignRight
                fontFamily: C.Style.font.menuFamily
                // Avoid building both groups of buttons on every panel open.
                options: !desk.tuning ? [] : [1000, 2000, 5000].map(ms =>
                    ({value:ms, label:Units.pretty(ms / 1000, "s")}))
                value: String(engine.intervalMs)
                foreground: C.Color.menu.text
                accent: desk.accent
                onChanged: choice => engine.intervalMs = Number(choice)
            }
            Ink {
                Layout.fillWidth: settingsRow.stacked
                Layout.leftMargin: settingsRow.stacked ? 0 : desk.gap
                text: desk.strings.t("period")
            }
            Ui.ButtonGroup {
                objectName: "graph-range"
                Layout.alignment: Qt.AlignRight
                fontFamily: C.Style.font.menuFamily
                options: !desk.tuning ? [] : [30, 60, 300].map(s => ({value:s, label:Units.pretty(s, "s")}))
                value: String(engine.span)
                foreground: C.Color.menu.text
                accent: desk.accent
                onChanged: choice => engine.span = Number(choice)
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.columnSpan: settingsRow.stacked ? 2 : 1
                spacing: desk.gap
                Ink {
                    objectName: "runningVersion"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: desk.strings.t("title") + " " + Product.version(desk.strings)
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    horizontalAlignment: settingsRow.stacked ? Text.AlignLeft : Text.AlignRight
                    font.pixelSize: C.Style.font.bodySmall
                    opacity: .78
                }
                KeyHint {
                    visible: desk.standalone
                    label: desk.strings.t("quit")
                    keyText: "Ctrl+Q"
                }
            }
        }
        ColumnLayout {
            visible: desk.optionsPage
            Layout.leftMargin: desk.inset
            Layout.rightMargin: desk.inset
            Layout.fillHeight: true
            Layout.fillWidth: true
            spacing: desk.gap
            Ink {
                Layout.fillWidth: true
                text: desk.strings.t("options.hint")
                font.pixelSize: C.Style.font.bodySmall
                Layout.minimumWidth: 0
                maximumLineCount: 5
                wrapMode: Text.WordWrap
                opacity: .84
            }
            Press {
                Layout.alignment: Qt.AlignRight
                text: desk.strings.t("options.done")
                keyText: "Esc"
                onClicked: desk.back()
            }
            Item { Layout.fillHeight: true }
        }
        Item {
            visible: !desk.optionsPage && (engine.failed || !engine.meters.length)
            Layout.leftMargin: desk.inset
            Layout.rightMargin: desk.inset
            Layout.fillHeight: true
            Layout.fillWidth: true
            ColumnLayout {
                anchors.centerIn: parent
                width: parent.width
                spacing: desk.gap
                Ink {
                    Layout.fillWidth: true
                    text: desk.strings.t(engine.failed ? "failure" : "loading")
                    horizontalAlignment: Text.AlignHCenter
                }
                Press {
                    Layout.alignment: Qt.AlignHCenter
                    visible: engine.failed
                    text: desk.strings.t("retry")
                    onClicked: engine.retry()
                }
            }
        }
        RowLayout {
            Layout.fillHeight: true
            Layout.fillWidth: true
            Layout.leftMargin: desk.inset
            Layout.rightMargin: desk.inset
            visible: !desk.optionsPage && !engine.failed && engine.meters.length > 0
            spacing: desk.gap
            Readouts {
                id: rail
                visible: desk.summary || (!desk.small && desk.page === "detail")
                focus: desk.page === "overview"
                Layout.fillHeight: true
                Layout.fillWidth: desk.summary && !desk.splitOverview
                Layout.minimumHeight: 0
                Layout.preferredHeight: 1
                session: engine
                picked: desk.channel
                onInspect: key => desk.inspect(key)
            }
            Rectangle {
                Layout.fillHeight: true
                implicitWidth: 1
                color: Qt.alpha(C.Color.menu.text, .14)
                visible: (desk.page === "detail" || desk.splitOverview) && !desk.small
            }
            Loader {
                id: detail
                Layout.fillHeight: true
                Layout.fillWidth: true
                visible: active
                active: desk.page === "detail" || desk.splitOverview
                focus: desk.page === "detail"
                sourceComponent: Details {
                    session: engine
                    channel: desk.channel
                    summaryIssue: status.visible ? status.issue : null
                    // Once the user interacts with the initial graph, it too
                    // should stay open when the desktop is tiled more narrowly.
                    onEngaged: if (desk.splitOverview && desk.page === "overview" && channel) {
                        desk.selected = channel
                        desk.page = "detail"
                    }
                    onInspectJobs: field => desk.showBy(field)
                }
            }
            Loader {
                id: report
                Layout.fillHeight: true
                Layout.fillWidth: true
                visible: desk.page === "insights"
                active: desk.page === "insights" || desk.returnToReport
                focus: desk.page === "insights"
                sourceComponent: Insights {
                    session: engine
                    onInspect: key => desk.inspect(key)
                    onInspectJobs: (field, scope, name, key, origin) => desk.showBy(field, scope, name, key, origin)
                }
            }
            Loader {
                id: jobs
                Layout.fillHeight: true
                Layout.fillWidth: true
                visible: active
                active: desk.page === "tasks"
                focus: active
                sourceComponent: Worklist { session: engine }
            }
        }
        Rectangle {
            id: actions
            Layout.fillWidth: true
            implicitHeight: C.Style.space(42) + (notice.visible ? notice.implicitHeight + desk.gap : 0)
            color: Tone.selection(C.Color.menu.text, C.Color.menu.background, Qt.alpha(C.Color.menu.text, .04))
            readonly property color surface: Qt.tint(C.Color.menu.background, color)
            Rectangle {
                width: parent.width
                height: C.Style.spacing.hairline
                color: Qt.alpha(C.Color.menu.text, .12)
            }
            Ink {
                id: notice
                objectName: "status-notice"
                anchors { left: parent.left; right: parent.right; top: parent.top;
                    leftMargin: desk.inset; rightMargin: desk.inset; topMargin: desk.gap }
                text: engine.notice ? desk.strings.t(engine.notice) : ""
                visible: !!text
                maximumLineCount: 5
                wrapMode: Text.Wrap
                font.pixelSize: C.Style.font.bodySmall
                Accessible.role: Accessible.StaticText
                Accessible.name: text
                onTextChanged: if (notice.text) Accessible.announce(notice.text)
            }
            RowLayout {
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                height: C.Style.space(42)
                anchors.leftMargin: desk.inset
                anchors.rightMargin: desk.inset
                spacing: C.Style.space(4)
                Horizon {
                    visible: !desk.summary
                    displaySize: Math.max(16, C.Style.space(16))
                    Layout.preferredWidth: displaySize
                    Layout.preferredHeight: displaySize
                    Layout.rightMargin: desk.tight ? 0 : C.Style.space(4)
                }
                Ink {
                    id: footer
                    function statusText(compact) {
                        if (engine.failed || !engine.meters.length) return ""
                        if (engine.paused && engine.points.length) {
                            const time = Qt.formatTime(new Date(engine.points[engine.points.length - 1].time), "hh:mm:ss")
                            return compact ? time : desk.strings.t("lastRead").arg(time)
                        }
                        if (engine.trendSpan) {
                            const range = desk.strings.t("trends." + engine.trendSpan)
                            return compact ? range : desk.strings.t("trends.title") + " · " + range
                        }
                        if (desk.small && desk.uptime)
                            return compact ? desk.strings.t("uptimeShort").arg(Units.pretty(engine.uptime, "s")) : desk.uptime
                        const interval = desk.strings.t("every").arg(Units.pretty(engine.intervalMs / 1000, "s"))
                        return !compact && desk.uptime && desk.width >= C.Style.space(845)
                            ? interval + "    " + desk.uptime : interval
                    }
                    readonly property string full: statusText(false)
                    TextMetrics { id: measured; font: footer.font; text: footer.full }
                    text: measured.advanceWidth + desk.gap <= width ? full : statusText(true)
                    Accessible.name: full
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    font.pixelSize: C.Style.font.bodySmall
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: C.Style.font.caption
                    color: engine.paused ? C.Color.menu.text : Tone.secondary(C.Color.menu.text, actions.surface)
                }
                Repeater {
                    model: ["overview", "tasks", "insights"]
                    PageLink {
                        required property string modelData
                        required property int index
                        objectName: "nav-" + modelData
                        surface: actions.surface
                        enabled: !engine.failed
                        text: desk.strings.t(modelData)
                        current: (desk.page === "detail" ? "overview" : desk.page) === modelData
                        number: index + 1
                        horizontalPadding: C.Style.space(desk.tight ? 3 : 8)
                        showKeys: desk.width >= Math.max(C.Style.space(702), C.Style.font.bodySmall * 52)
                        onClicked: desk.go(modelData)
                    }
                }
            }
        }
    }
}
