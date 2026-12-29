pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Tone.js" as Tone
import "Units.js" as Units

// Keep the latest reading visible while comparing the same instant across
// resources. A historical point holds numbers only, never a task action.
Column {
    id: root
    required property var detail
    required property var strings
    required property var samples
    required property int span
    required property string rateHint
    signal reveal(Item item)
    readonly property bool compact: width < Math.max(C.Style.space(540), C.Style.font.bodySmall * 40)
    readonly property int gap: C.Style.space(4)
    readonly property color accent: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
    readonly property color secondary: Tone.secondary(C.Color.menu.text, C.Color.menu.background, .82)
    readonly property var series: {
        if (!visible || !samples.length) return []
        const cutoff = samples[samples.length - 1].at - span
        let first = 0
        while (first < samples.length && samples[first].at < cutoff) ++first
        return first ? samples.slice(first) : samples
    }
    readonly property bool ready: series.length > 1
    readonly property string elapsed: ready
        ? Units.pretty(Math.max(1, Math.round(series[series.length - 1].at - series[0].at)), "s") : ""
    readonly property string peakLabel: ready ? strings.t("work.peakWindow").arg(elapsed) : strings.t("peak")
    property var pinned: null
    // Esc must return to peaks even when the pointer is still over the
    // sample. Resume preview on movement, not on the next live refresh.
    property bool preview: true
    onPinnedChanged: if (!pinned) preview = false
    readonly property var probe: ready ? pinned || (preview ? cpu.hover || memory.hover || disk.hover : null) : null
    readonly property string stamp: probe ? Qt.formatTime(new Date(probe.time), "hh:mm:ss") : ""
    readonly property var rates: probe ? probe.values : detail
    readonly property bool split: !rates?.ioPartial && Number.isFinite(rates?.read) && Number.isFinite(rates?.write)
    onSeriesChanged: {
        if (!pinned || (!visible && (cpu.adjustingRange || memory.adjustingRange || disk.adjustingRange))) return
        if (series.length < 2 || !series.includes(pinned)) pinned = null
    }
    spacing: gap

    function step(direction) {
        const index = probe ? series.indexOf(probe) : series.length - 1
        pinned = series[Math.max(0, Math.min(series.length - 1, index + direction))]
    }

    component Label: Ink {
        font.pixelSize: C.Style.font.bodySmall
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: Math.min(C.Style.font.caption, C.Style.space(10))
        font.features: ({ "tnum": 1 })
        color: root.secondary
        Accessible.ignored: true
    }

    component Metric: Rectangle {
        id: metric
        required property string field
        required property string caption
        readonly property bool partial: !!root.detail?.[field + "Partial"]
        readonly property string current: format(root.detail?.[field])
        readonly property var subtotal: root.probe?.partial?.[field]
        readonly property bool comparingPartial: Number.isFinite(subtotal)
        readonly property string compared: format(comparingPartial ? subtotal : (root.probe || peak)?.values[field])
        readonly property string spoken: root.probe ? Units.total(compared, comparingPartial, root.strings,
            root.probe.partial?.[field + "Measured"], root.probe.partial?.members) : ""
        readonly property var hover: plot.item?.sample ?? null
        readonly property var peak: {
            if (!root.ready) return null
            let best = null
            for (const point of root.series) {
                const value = point.values[field]
                if (Number.isFinite(value) && (!best || value >= best.values[field])) best = point
            }
            return best
        }
        function format(value) {
            if (field === "cpu") return Units.pretty(value, "%")
            if (field === "memory") return Units.memory(value)
            return Units.friendly(value, "B/s")
        }
        function select(point) {
            if (!root.ready || !point || !root.series.includes(point)) return
            forceActiveFocus()
            root.pinned = root.pinned === point ? null : point
        }
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.preferredWidth: root.compact ? (field === "io" ? 11 : field === "memory" ? 9 : 8) : 1
        implicitHeight: labels.implicitHeight + root.gap
        color: Tone.selection(C.Color.menu.text, C.Color.menu.background,
            Qt.alpha(C.Color.menu.text, activeFocus || cursor.hovered ? .09 : .035))
        readonly property color surface: Qt.tint(C.Color.menu.background, color)
        readonly property color secondary: Tone.secondary(C.Color.menu.text, surface, .82)
        readonly property color highlight: Tone.accent(C.Color.menu.text, surface, C.Color.accent)
        radius: C.Style.cornerRadius
        border.width: activeFocus ? 1 : 0
        border.color: highlight
        activeFocusOnTab: activeFocus || root.ready
        property bool adjustingRange: false
        onActiveFocusChanged: {
            if (activeFocus) root.reveal(metric)
            else if (!adjustingRange && Window.window?.active) root.pinned = null
        }
        Accessible.role: peak ? Accessible.Button : Accessible.StaticText
        Accessible.name: caption + ". " + root.strings.t("work.latest") + " "
            + Units.total(current, partial, root.strings, root.detail?.[field + "Measured"], root.detail?.members)
            + (peak ? ". " + root.peakLabel + " " + format(peak.values[field]) : "")
            + (root.probe ? ". " + root.stamp + " " + spoken : "")
        // Moving focus to another card would release the comparison.
        // Include its reading at this instant on the focused card.
        Accessible.description: {
            if (!root.probe || !activeFocus) return peak ? root.strings.t("work.peakKeys") : ""
            const parts = []
            for (const other of [cpu, memory, disk])
                if (other !== metric) parts.push(other.caption + " " + other.spoken)
            if (root.split) parts.push(speeds.text)
            parts.push(root.strings.t("trends.explore"))
            return parts.join(". ")
        }
        Accessible.onPressAction: select(peak)
        Keys.onPressed: event => {
            if (!root.ready || (event.modifiers & ~Qt.KeypadModifier)) return
            const key = C.Util.readingKey(event)
            if (key === Qt.Key_Left || key === Qt.Key_Right) root.step(key === Qt.Key_Left ? -1 : 1)
            else if (key === Qt.Key_Home) root.pinned = root.series[0]
            else if (key === Qt.Key_End) root.pinned = root.series[root.series.length - 1]
            else if (key === Qt.Key_Escape && root.probe) {
                root.preview = false
                root.pinned = null
            } else if (key === Qt.Key_Return || key === Qt.Key_Enter || key === Qt.Key_Space) {
                if (!event.isAutoRepeat) select(peak)
            } else return
            root.reveal(metric)
            event.accepted = true
        }

        Loader {
            id: plot
            anchors { left: parent.left; leftMargin: root.gap * 2; verticalCenter: parent.verticalCenter }
            // Reserve the value and its unit before allocating a sparkline.
            // Crossing a unit boundary must not move the plot under a pointer.
            readonly property int reserve: Math.max(C.Style.space(88),
                C.Style.font.bodySmall * (metric.field === "io" ? (root.compact ? 6.5 : 8) : 5))
            width: Math.max(0, parent.width - reserve - root.gap * 3)
            height: parent.height - root.gap * 2
            active: root.ready && width >= C.Style.space(48)
            sourceComponent: History {
                id: graph
                channel: metric.field
                tint: metric.highlight
                samples: root.series
                span: root.span
                miniature: true
                rate: true
                readonly property real hoverX: pointer.hovered ? pointer.point.position.x : -1
                onHoverXChanged: root.preview = true
                readonly property var sample: hoverX >= 0 ? nearest(hoverX) : null
                HoverHandler { id: pointer; cursorShape: Qt.CrossCursor }
                TapHandler {
                    property var pressedSample: null
                    onPressedChanged: if (pressed) pressedSample = graph.nearest(point.position.x)
                    onTapped: metric.select(pressedSample)
                }
                Rectangle {
                    visible: !!root.probe
                    width: 1
                    height: graph.height
                    x: root.probe ? Math.round(graph.xAt(root.probe.at)) : 0
                    color: Qt.alpha(graph.foreground, .7)
                    Rectangle {
                        readonly property var reading: root.probe?.values[metric.field]
                        visible: Number.isFinite(reading)
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: visible ? graph.yAt(reading) - height / 2 : 0
                        width: C.Style.space(6)
                        height: width
                        radius: width / 2
                        color: graph.tint
                        border.color: graph.foreground
                    }
                }
            }
        }
        Column {
            id: labels
            anchors { right: parent.right; rightMargin: root.gap; verticalCenter: parent.verticalCenter }
            width: parent.width - (plot.active ? plot.width + root.gap * 3 : root.gap * 2)
            spacing: 1
            HoverHandler { id: cursor; enabled: !!metric.peak; cursorShape: Qt.PointingHandCursor }
            TapHandler {
                enabled: !!metric.peak
                property var pressedPeak: null
                onPressedChanged: if (pressed) pressedPeak = metric.peak
                onTapped: metric.select(pressedPeak)
            }
            Label {
                width: parent.width
                horizontalAlignment: Text.AlignRight
                text: metric.caption
                color: metric.secondary
            }
            Label {
                objectName: "task-current-" + metric.field
                width: parent.width
                horizontalAlignment: Text.AlignRight
                text: Units.total(metric.current, metric.partial)
                color: C.Color.menu.text
                font.bold: true
            }
            Label {
                objectName: "task-peak-" + metric.field
                width: parent.width
                horizontalAlignment: Text.AlignRight
                text: Units.total(metric.compared, metric.comparingPartial)
                color: root.probe ? metric.highlight : metric.secondary
            }
        }
    }

    RowLayout {
        width: parent.width
        spacing: root.gap
        Column {
            Layout.preferredWidth: Math.min(root.width * .26, Math.max(C.Style.space(82), C.Style.font.bodySmall * 6.7))
            spacing: 1
            Label { width: parent.width; text: root.ready ? root.strings.t("window").arg(root.elapsed) : " " }
            Label { width: parent.width; text: root.strings.t("work.latest"); font.bold: true }
            Label {
                width: parent.width
                text: root.probe ? root.stamp : root.strings.t("peak")
                color: root.probe ? root.accent : root.secondary
            }
        }
        Metric {
            id: cpu
            field: "cpu"
            caption: root.strings.t("work.cpu")
        }
        Metric {
            id: memory
            field: "memory"
            caption: root.strings.t(root.compact ? "work.memory" : "usage.memory")
        }
        Metric {
            id: disk
            field: "io"
            caption: root.strings.t(root.compact ? "work.disk" : "usage.io")
        }
    }
    Item {
        id: notes
        // Reserve the split before the first disk reading. Moving a cursor
        // through missing samples should never move the list above it.
        readonly property bool stacked: width < C.Style.font.bodySmall * 39
        width: parent.width
        implicitHeight: hint.implicitHeight * (stacked ? 2 : 1)
        Ink {
            id: hint
            width: notes.stacked || !root.split ? parent.width : Math.max(0, parent.width - speeds.width - root.gap)
            font.pixelSize: C.Style.font.bodySmall
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.min(C.Style.font.caption, C.Style.space(10))
            color: root.secondary
            text: {
                if (root.pinned) return root.strings.t("graph.pinned") + " · ← → · Esc"
                if (root.probe) return root.strings.t("work.pinReading")
                if (!root.ready) return root.rateHint || root.strings.t("work.firstSample")
                return root.strings.t(width < C.Style.font.bodySmall * 29
                    ? "work.pickPeak" : "work.explorePeak")
            }
        }
        Ink {
            id: speeds
            objectName: "task-disk-split"
            visible: root.split
            width: notes.stacked ? parent.width : Math.min(parent.width * .6, C.Style.font.bodySmall * 22)
            horizontalAlignment: notes.stacked ? Text.AlignLeft : Text.AlignRight
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            font.pixelSize: C.Style.font.bodySmall
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.min(C.Style.font.caption, C.Style.space(10))
            font.features: ({ "tnum": 1 })
            text: !visible ? "" : root.strings.t("work.read").arg(Units.friendly(root.rates?.read, "B/s"))
                + "  ·  " + root.strings.t("writeRate").arg(Units.friendly(root.rates?.write, "B/s"))
            color: root.probe ? root.accent : C.Color.menu.text
        }
    }
}
