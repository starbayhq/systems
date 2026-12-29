pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import qs.Ui as Ui
import "Overview.js" as Overview
import "Tone.js" as Tone
import "Units.js" as Units

ColumnLayout {
    id: panel
    required property var session
    required property var meter
    required property real viewportHeight
    signal reveal(var target)
    readonly property var words: session.strings
    readonly property var settings: session.trends
    readonly property var history: session.trendData
    readonly property var rows: history?.rows || []
    readonly property bool canChange: !!settings?.available && !session.failed && !session.paused
                                      && !session.pausePending && !session.trendChange
    readonly property bool recordedTemperature: rows.some(r => r.tempCount > 0)
    readonly property bool hasTemperature: meter?.kind !== "memory" && (recordedTemperature ||
        !!meter?.facts?.some(f => f[0] === "Temperature" && Number.isFinite(f[1])))
    property bool thermal: false
    property string clearRevision: ""
    readonly property color accent: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
    readonly property color caption: Tone.secondary(C.Color.menu.text, C.Color.menu.background, .82)
    readonly property string unit: thermal ? "°C" : "%"
    readonly property bool narrow: width < C.Style.space(420)
    readonly property bool compact: viewportHeight < C.Style.space(345)
    readonly property var points: thermal
        ? rows.map(r => ({at:r.at, count:r.tempCount, average:r.tempAverage, peak:r.tempPeak})) : rows
    readonly property var measured: points.filter(p => p.count > 0)
    readonly property var overall: {
        let sum = 0, count = 0, peak = -Infinity
        for (const p of measured) {
            sum += p.average * p.count
            count += p.count
            peak = Math.max(peak, p.peak)
        }
        return count ? {average:sum / count, peak, count} : null
    }
    property double pinned: -1
    property bool preview: true
    readonly property bool plotFocused: plot.activeFocus
    readonly property int selected: pinned < 0 ? -1 : points.findIndex(p => p.at === pinned && p.count > 0)
    readonly property int hovered: cursor.containsMouse && cursor.width > 0
        ? Math.min(points.length - 1, Math.max(0, Math.floor(
            (plot.mirrored ? 1 - cursor.mouseX / cursor.width : cursor.mouseX / cursor.width) * points.length))) : -1
    readonly property var probe: selected >= 0 ? points[selected] : preview ? points[hovered] : null
    readonly property var reading: probe || overall
    spacing: C.Style.space(compact ? 8 : 10)
    onThermalChanged: pinned = -1
    onPinnedChanged: if (pinned < 0) preview = false
    // The same bucket can move to another column on refresh. A clock
    // correction can also remove buckets at the *end* of the window.
    onPointsChanged: if (pinned >= 0 && !points.some(p => p.at === pinned && p.count)) pinned = -1
    onSettingsChanged: if (clearRevision && clearRevision !== settings?.revision) clearRevision = ""
    onCanChangeChanged: if (!canChange) clearRevision = ""
    onViewportHeightChanged: if (plot?.activeFocus) Qt.callLater(revealReading)

    function cancel() {
        if (clearRevision) { clearRevision = ""; clear.forceActiveFocus(); return true }
        if (pinned >= 0) { pinned = -1; return true }
        return false
    }
    function revealReading() {
        if (!plot.activeFocus || !overall) return
        // In a very short tile, preserve the values even if the top of the
        // graph must scroll out of view. Match the live graph's edge insets.
        reveal(readout.height + C.Style.space(28) <= viewportHeight ? readout : stats)
    }
    function select(index) {
        if (!measured.length) return
        pinned = measured[Math.max(0, Math.min(index, measured.length - 1))].at
        plot.forceActiveFocus()
        Qt.callLater(revealReading)
    }
    function step(direction) {
        if (!probe) return select(direction > 0 ? 0 : measured.length - 1)
        // Start at the visible interval, even when hovering over a gap.
        const next = measured.findIndex(p => direction > 0 ? p.at > probe.at : p.at >= probe.at)
        select((next < 0 ? measured.length : next) - (direction < 0 ? 1 : 0))
    }
    function navigate(event) {
        if ((event.modifiers & ~Qt.KeypadModifier) || !measured.length) return false
        const key = C.Util.readingKey(event)
        if (key === Qt.Key_Home) select(0)
        else if (key === Qt.Key_End) select(measured.length - 1)
        else if (key === Qt.Key_Left || key === Qt.Key_Right) step(key === Qt.Key_Left ? -1 : 1)
        else return false
        return true
    }
    function stamp(seconds, full = false) {
        const format = full || history?.span === 86400 ? "d MMM hh:mm" : history?.span > 86400 ? "d MMM" : "hh:mm"
        return Qt.formatDateTime(new Date(seconds * 1000), format)
    }
    component Copy: Ink {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        maximumLineCount: 6
        wrapMode: Text.Wrap
        visible: !!text
    }
    Copy {
        font.bold: true
        text: {
            if (!panel.settings?.available) return panel.words.t("trends.unavailable")
            if (!panel.history) return panel.words.t("sampling")
            if (panel.overall) return ""
            return panel.words.t(panel.settings.recording ? "trends.empty" : "trends.off")
        }
    }
    Ui.ButtonGroup {
        id: kind
        visible: panel.thermal || (panel.hasTemperature && (panel.settings?.recording || !!panel.overall
                 || panel.recordedTemperature))
        value: panel.thermal ? "temp" : "load"
        fontFamily: C.Style.font.menuFamily
        fontSize: C.Style.font.bodySmall
        foreground: C.Color.menu.text
        accent: panel.accent
        options: [{value:"load", label:panel.words.t("trends.usage")},
                  {value:"temp", label:panel.words.t("Temperature")}]
        onChanged: choice => panel.thermal = choice === "temp"
        onActiveFocusChanged: if (activeFocus) panel.reveal(kind)
    }
    ColumnLayout {
        id: readout
        visible: !!panel.overall
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        spacing: C.Style.space(panel.compact ? 4 : 7)
        onHeightChanged: if (plot.activeFocus) Qt.callLater(panel.revealReading)
        RowLayout {
            id: chart
            Layout.fillWidth: true
            spacing: C.Style.space(7)
            readonly property int ceiling: panel.thermal ? Math.max(100, Math.ceil((panel.overall?.peak || 0)/20)*20) : 100
            readonly property int floorValue: panel.thermal && panel.measured.some(p => p.average < 0) ? -50 : 0
            ColumnLayout {
                id: axis
                Layout.fillHeight: true
                Repeater {
                    model: [chart.ceiling, (chart.ceiling + chart.floorValue) / 2, chart.floorValue]
                    Ink {
                        required property int index
                        required property real modelData
                        text: Units.pretty(modelData, panel.unit, 0)
                        font.pixelSize: C.Style.font.bodySmall
                        color: panel.caption
                        Layout.fillHeight: true
                        Layout.alignment: Qt.AlignRight
                        verticalAlignment: [Text.AlignTop,Text.AlignVCenter,Text.AlignBottom][index]
                    }
                }
            }
            Canvas {
                id: plot
                objectName: "trend-plot"
                Layout.fillWidth: true
                implicitHeight: Math.min(C.Style.space(245), Math.max(C.Style.space(66), panel.viewportHeight * .32))
                activeFocusOnTab: true
                Accessible.role: Accessible.Slider
                Accessible.name: Overview.label(panel.meter, panel.session.meters, panel.words) + " · "
                    + panel.words.t("trends.title") + " · " + panel.words.t(panel.thermal ? "Temperature" : "trends.usage")
                Accessible.description: period.text + " · " + averages.text + ". " + panel.words.t("trends.explore")
                Accessible.onIncreaseAction: panel.step(1)
                Accessible.onDecreaseAction: panel.step(-1)
                property bool adjustingRange: false
                onActiveFocusChanged: {
                    if (activeFocus) Qt.callLater(panel.revealReading)
                    else if (!adjustingRange && Window.window?.active) panel.pinned = -1
                }
                Keys.onPressed: event => { if (panel.navigate(event)) event.accepted = true }
                readonly property bool mirrored: C.I18n.rightToLeft
                property var values: panel.points
                property color ink: C.Color.menu.text
                property color highlight: panel.accent
                function center(index) {
                    const fraction = (index + .5) / Math.max(1, values.length)
                    return (mirrored ? 1 - fraction : fraction) * width
                }
                function redraw() { if (visible) requestPaint() }
                onVisibleChanged: redraw()
                onValuesChanged: redraw()
                onMirroredChanged: redraw()
                onWidthChanged: redraw()
                onHeightChanged: redraw()
                onInkChanged: redraw()
                onHighlightChanged: redraw()
                onPaint: {
                    const ctx = getContext("2d")
                    ctx.clearRect(0,0,width,height)
                    const data = values
                    if (!data.length) return
                    const top = 3, bottom = height - top
                    const step = width / data.length
                    const bar = Math.max(1, Math.round(step * .68))
                    const peakTint = Qt.alpha(highlight, .36)
                    const scale = (bottom - top) / (chart.ceiling - chart.floorValue)
                    const y = n => bottom - (n - chart.floorValue) * scale
                    ctx.fillStyle = Qt.alpha(ink, .13)
                    for (let i = 0; i <= 4; ++i)
                        ctx.fillRect(0, Math.round(top + (bottom - top) * i / 4), width, 1)
                    for (let i = 0; i < data.length; ++i) {
                        const entry = data[i]
                        if (!entry.count) continue
                        const x = Math.round(center(i) - bar / 2)
                        const high = y(entry.peak), avg = y(entry.average)
                        if (high < avg) {
                            ctx.fillStyle = peakTint
                            ctx.fillRect(x, high, bar, avg - high)
                        }
                        ctx.fillStyle = highlight
                        ctx.fillRect(x, avg - 1, bar, Math.max(2, bottom - avg + 1))
                        // A solid cap keeps a short spike visible on light themes.
                        if (avg - high >= 2) ctx.fillRect(x, Math.round(high), bar, 1)
                    }
                }
                Rectangle {
                    anchors.fill: parent
                    color: "transparent"
                    border.color: panel.accent
                    visible: plot.activeFocus
                }
                Rectangle {
                    visible: !!panel.probe
                    // Keep space inside the outline for the selected bar on
                    // narrow tiles, even when each interval is only 1–2 px.
                    width: Math.max(5, plot.width / Math.max(1, panel.points.length))
                    height: plot.height
                    x: plot.center(panel.selected >= 0 ? panel.selected : panel.hovered) - width / 2
                    color: Qt.alpha(C.Color.menu.text, .16)
                    border.color: C.Color.menu.text
                }
                MouseArea {
                    id: cursor
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.CrossCursor
                    property double pressedAt: -1
                    onEntered: panel.preview = true
                    onMouseXChanged: panel.preview = true
                    onPressed: {
                        const p = panel.points[panel.hovered]
                        pressedAt = p?.count ? p.at : -1
                    }
                    onClicked: {
                        if (pressedAt >= 0 && !panel.measured.some(p => p.at === pressedAt)) return
                        plot.forceActiveFocus()
                        panel.pinned = panel.pinned === pressedAt ? -1 : pressedAt
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: plot.mirrored ? 0 : axis.implicitWidth + chart.spacing
            Layout.rightMargin: plot.mirrored ? axis.implicitWidth + chart.spacing : 0
            Ink {
                text: panel.history ? panel.stamp(panel.history.start) : ""
                color: panel.caption
                font.pixelSize: C.Style.font.bodySmall
            }
            Item {
                Layout.fillWidth: true
                implicitHeight: hint.implicitHeight
                KeyHint {
                    id: hint
                    objectName: "trend-key-hint"
                    anchors.centerIn: parent
                    visible: plot.activeFocus && implicitWidth <= parent.width
                    label: panel.words.t(panel.selected >= 0 ? "graph.pinned" : "graph.keys")
                    keyText: panel.selected >= 0 ? "Esc" : "← →"
                }
            }
            Ink {
                text: panel.history ? panel.stamp(panel.session.trendReadAt / 1000) : ""
                color: panel.caption
                font.pixelSize: C.Style.font.bodySmall
            }
        }
        GridLayout {
            id: stats
            Layout.fillWidth: true
            // Leave room for a pinned date, an average and a peak even
            // when the menu font grows independently of the spacing.
            columns: panel.width < Math.max(C.Style.space(368), C.Style.font.body * 31) ? 1 : 2
            Ink {
                id: period
                objectName: "trend-stamp"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: panel.probe ? (panel.selected >= 0 && !hint.visible ? panel.words.t("graph.pinned") + " · " : "")
                    + panel.stamp(panel.probe.at, true)
                    : panel.history ? panel.words.t("trends.buckets").arg(Units.pretty(panel.history.step,"s")) : ""
                font.pixelSize: C.Style.font.bodySmall
            }
            Ink {
                id: averages
                objectName: "trend-reading"
                Layout.minimumWidth: 0
                Layout.fillWidth: stats.columns === 1
                font.pixelSize: panel.narrow ? C.Style.font.bodySmall : C.Style.font.body
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                text: panel.reading?.count ? panel.words.t("trends.stats")
                    .arg(Units.pretty(panel.reading.average,panel.unit)).arg(Units.pretty(panel.reading.peak,panel.unit))
                    : panel.words.t("noReading")
                font.bold: true
                font.features: ({ "tnum":1 })
            }
        }
    }
    Copy {
        font.pixelSize: C.Style.font.bodySmall
        color: panel.caption
        text: panel.overall ? panel.words.t("trends.legend") : ""
    }
    Ui.PanelSeparator { Layout.fillWidth: true; visible: !!panel.overall }
    Flow {
        Layout.fillWidth: true
        spacing: C.Style.space(8)
        visible: !!panel.settings?.available && !panel.clearRevision
        Setting {
            id: save
            objectName: "trend-save"
            text: panel.words.t("trends.save")
            checked: panel.settings?.recording === true
            enabled: panel.canChange
            busy: !!panel.session.trendChange
            onClicked: panel.session.setTrends({recordTrends:!checked})
            onActiveFocusChanged: if (activeFocus) panel.reveal(save)
        }
        Press {
            id: clear
            text: panel.words.t("trends.clear")
            enabled: panel.canChange
            visible: !!panel.settings?.revision
            bordered: false
            onClicked: {
                panel.clearRevision = panel.settings.revision
                cancelClear.forceActiveFocus()
            }
            onActiveFocusChanged: if (activeFocus) panel.reveal(clear)
        }
    }
    Copy {
        id: explanation
        font.pixelSize: C.Style.font.bodySmall
        color: panel.caption
        text: !panel.settings?.available ? "" : panel.clearRevision ? panel.words.t("trends.confirm")
             : panel.words.t("trends.about") + (panel.settings.recording ? " " + panel.words.t("trends.sampling")
                : panel.settings.revision ? " " + panel.words.t("trends.retain") : "")
    }
    RowLayout {
        visible: !!panel.clearRevision
        Press {
            id: cancelClear
            text: panel.words.t("work.cancel")
            onClicked: panel.cancel()
            onActiveFocusChanged: if (activeFocus) panel.reveal(cancelClear)
        }
        Press {
            id: confirmClear
            text: panel.words.t("trends.erase")
            destructive: true
            enabled: panel.canChange && !!panel.clearRevision && panel.clearRevision === panel.settings?.revision
            onClicked: {
                if (!visible || !enabled) return
                if (!inView()) return panel.reveal(confirmClear)
                panel.session.setTrends({clearTrends:true})
                save.forceActiveFocus()
            }
            onActiveFocusChanged: if (activeFocus) panel.reveal(confirmClear)
        }
    }
}
