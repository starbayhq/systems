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
        implicitWidth: 64
        implicitHeight: 32
        Rectangle {
            id: canvas
            anchors.fill: parent
            color: "black"
            Local.SignalIcon {
                id: wave
                anchors.centerIn: parent
                ink: "white"
                displaySize: 12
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
            const pass = wave.rendererType === Shape.CurveRenderer && edges >= 8 && solids >= 4
            console.log(pass ? "CURVE_PASS" : "CURVE_FAIL", wave.rendererType, edges, solids)
            Qt.quit()
        }
    }
}
