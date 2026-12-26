import QtQuick
import QtQuick.Shapes

Shape {
    id: icon
    required property color ink
    required property real displaySize

    width: displaySize
    height: displaySize
    // Shade the actual curve at fractional bar scales. Triangulation leaves
    // hard steps on a wave that can be only nine physical pixels high.
    preferredRendererType: Shape.CurveRenderer
    fillMode: Shape.PreserveAspectFit
    horizontalAlignment: Shape.AlignHCenter
    verticalAlignment: Shape.AlignVCenter

    // The small mark's signal alone, translated up 24 units to fit its 96 × 48 bounds.
    ShapePath {
        fillColor: icon.ink
        strokeWidth: -1
        PathSvg {
            path: "M0 30H6C18 30 18 0 30 0C45 0 43 33 55 33C66 33 67 4 90 4H96V17H90C76 17 74 48 55 48C38 48 38 25 30 18C25 26 24 43 6 43H0Z"
        }
    }
}
