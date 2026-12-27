pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Shapes
import QtTest as Testing
import Quickshell
import "plugin/ui" as Local

// Render the actual small wave at fractional scale. Hard, stair-stepped
// edges have only foreground and background pixels.
ShellRoot {
    Testing.TestResult { id: frame }
    FloatingWindow {
        visible: true
        implicitWidth: 100
        implicitHeight: 64
        Rectangle {
            id: canvas
            width: parent.width
            height: 32
            color: "black"
            Local.SignalIcon {
                id: wave
                anchors.centerIn: parent
                ink: "white"
                displaySize: 12
            }
        }
        Rectangle {
            id: chart
            anchors.bottom: parent.bottom
            width: parent.width
            height: 32
            color: "black"
            // Memory has a reading immediately after returning. Even so,
            // neither the line nor its fill should bridge the hidden interval.
            Local.History {
                anchors.fill: parent
                miniature: true
                tint: "white"
                channel: "memory"
                samples: [{at:0, values:{memory:50}}, {at:2, values:{memory:50}},
                    {at:6, values:{memory:50}, afterGap:true}, {at:8, values:{memory:50}}]
            }
        }
    }
    Timer {
        interval: 400
        running: true
        onTriggered: {
            const image = frame.grabImage(canvas)
            let edges = 0, solids = 0
            for (let y = 0; y < image.height; y++) {
                for (let x = 0; x < image.width; x++) {
                    const channel = image.red(x, y)
                    if (channel > 8 && channel < 247) edges++
                    if (channel >= 247) solids++
                }
            }
            const trace = frame.grabImage(chart)
            function peak(fraction) {
                const column = Math.floor(trace.width * fraction)
                let value = 0
                for (let y = 0; y < trace.height; ++y) value = Math.max(value, trace.red(column, y))
                return value
            }
            const gap = peak(.125) > 90 && peak(.5) < 8 && peak(.875) > 90
            const pass = wave.rendererType === Shape.CurveRenderer && edges >= 8 && solids >= 4 && gap
            console.log(pass ? "CURVE_PASS" : "CURVE_FAIL", wave.rendererType, edges, solids, gap)
            Qt.quit()
        }
    }
}
