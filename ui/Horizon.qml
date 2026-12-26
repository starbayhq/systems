import QtQuick
import qs.Commons as C

Image {
    property real displaySize: C.Style.space(26)
    // Use the same full mark as the desktop, even at compact footer sizes.
    source: Qt.resolvedUrl("../assets/logo-dark.svg")
    readonly property int pixels: Math.ceil(displaySize * Screen.devicePixelRatio)
    sourceSize: Qt.size(pixels, pixels)
    width: displaySize
    height: width
    fillMode: Image.PreserveAspectFit
    smooth: true
}
