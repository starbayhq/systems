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
    readonly property real end: samples[samples.length - 1]?.at ?? 0
    readonly property var series: samples.filter(p => p.at >= end - span)
    readonly property real start: series[0]?.at ?? 0
    readonly property var readings: series.map(p => p.values[channel]).filter(v => Number.isFinite(v))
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

    onSeriesChanged: requestPaint()
    onChannelChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onTintChanged: requestPaint()
    onForegroundChanged: requestPaint()
    onMirroredChanged: requestPaint()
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
        pen.fillStyle = Qt.alpha(tint, 0.10)
        let line = []
        function finish() {
            if (!line.length) return
            const from = line[0], to = line[line.length-1]
            if (line.length > 1) {
                pen.beginPath()
                pen.moveTo(from[0], from[1])
                for (let i=1; i<line.length; i++) pen.lineTo(line[i][0], line[i][1])
                pen.stroke()
                pen.lineTo(to[0], height)
                pen.lineTo(from[0], height)
                pen.fill()
            }
            pen.fillStyle = tint
            pen.fillRect(to[0]-1.5, to[1]-1.5, 3, 3)
            pen.fillStyle = Qt.alpha(tint, 0.10)
            line = []
        }
        for (const sample of series) {
            const y = sample.values[channel]
            if (Number.isFinite(y)) line.push([xAt(sample.at), yAt(y)])
            else finish()
        }
        finish()
    }
}
