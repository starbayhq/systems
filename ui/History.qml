pragma ComponentBehavior: Bound
import QtQuick
import "Tone.js" as Tone
import qs.Commons as C

Canvas {
    id: plot
    required property var samples
    required property string channel
    property bool miniature: false
    property color tint: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
    property int span: 60
    property real since: 0
    // Hidden list delegates stay alive as the window changes width. Disconnect
    // this binding from the live samples until their graph can be seen again.
    readonly property bool displayed: visible && opacity > 0
    readonly property var series: {
        if (!displayed) return []
        const data = samples
        if (!data.length) return data
        const cutoff = Math.max(since, data[data.length - 1].at - span)
        if (data[data.length - 1].at < cutoff) return []
        if (data[0].at >= cutoff) return data
        // The session appends samples in timestamp order.
        let low = 0, high = data.length - 1
        while (low < high) {
            const mid = (low + high) >> 1
            if (data[mid].at < cutoff) low = mid + 1
            else high = mid
        }
        return data.slice(low)
    }
    readonly property real end: series[series.length - 1]?.at ?? 0
    readonly property real start: series[0]?.at ?? 0
    readonly property var readings: {
        // Percent sparklines always span 0–100 and have no summary labels.
        if (miniature && !rate) return []
        const data = series, key = channel, values = []
        for (let i = 0; i < data.length; ++i) {
            const value = data[i].values[key]
            if (Number.isFinite(value)) values.push(value)
        }
        return values
    }
    readonly property real high: readings.length ? Math.max(...readings) : 0
    property bool rate: channel === "network" || channel === "disk"
    readonly property real maxY: {
        if (!rate) return 100
        if (!high) return 1
        // Round the upper bound to readable steps, leaving room above the peak.
        const step = 2 * Math.max(1, Math.pow(10, Math.floor(Math.log10(high / 5))))
        return Math.ceil(high * 1.05 / step) * step
    }
    readonly property real duration: Math.max(0.01, end - start)
    readonly property color foreground: C.Color.menu.text
    readonly property bool mirrored: C.I18n.rightToLeft

    function redraw() { if (displayed) requestPaint() }
    onSeriesChanged: redraw()
    onChannelChanged: redraw()
    onWidthChanged: redraw()
    onHeightChanged: redraw()
    onTintChanged: redraw()
    onForegroundChanged: redraw()
    onMirroredChanged: redraw()
    function xAt(timestamp) {
        const offset = 2 + (width - 4) * (timestamp - start) / duration
        return mirrored ? width - offset : offset
    }
    function yAt(value) { return height - 3 - (height - 6) * value / maxY }
    function nearest(x) {
        if (!series.length) return null
        const target = start + duration * ((mirrored ? width - x : x) - 2) / Math.max(1, width - 4)
        let low = 0, upper = series.length - 1
        while (upper - low > 1) {
            const mid = (low + upper) >> 1
            if (series[mid].at < target) low = mid
            else upper = mid
        }
        return target - series[low].at < series[upper].at - target ? series[low] : series[upper]
    }

    onPaint: {
        const pen = getContext("2d")
        pen.reset()
        if (!miniature) {
            pen.fillStyle = Qt.alpha(foreground, 0.08)
            for (let i = 0; i <= 4; i++)
                pen.fillRect(0, Math.round(yAt(maxY * i / 4)), width, 1)
        }
        pen.lineWidth = miniature ? 1.5 : 2
        pen.lineJoin = "round"
        pen.strokeStyle = tint
        const fill = Qt.alpha(tint, 0.10)
        const data = series, key = channel
        // Stream each run into the path. A gap or the end of the buffer
        // closes its fill, leaving isolated samples visible as single dots.
        let count = 0, firstX = 0, x = 0, y = 0
        for (let i = 0; i <= data.length; ++i) {
            const point = data[i]
            const value = point ? point.values[key] : undefined
            if (Number.isFinite(value)) {
                x = xAt(point.at)
                y = yAt(value)
                if (!count) {
                    pen.beginPath()
                    pen.moveTo(x, y)
                    firstX = x
                } else pen.lineTo(x, y)
                ++count
                // Never draw a line across an interval we didn't observe.
                if (!data[i + 1]?.afterGap) continue
            }
            if (!count) continue
            if (count > 1) {
                pen.stroke()
                pen.lineTo(x, height)
                pen.lineTo(firstX, height)
                pen.fillStyle = fill
                pen.fill()
            }
            pen.fillStyle = tint
            pen.fillRect(x - 1.5, y - 1.5, 3, 3)
            count = 0
        }
    }
}
