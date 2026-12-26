pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Units.js" as Units

ColumnLayout {
    id: transfers
    required property var meter
    required property var words
    property bool technical: false
    readonly property bool disk: !!meter?.drives?.length
    readonly property var devices: !technical ? [] : disk ? meter.drives : meter?.interfaces || []
    readonly property bool wide: width >= C.Style.space(disk ? 604 : 480)
    readonly property string title: words.t(disk ? "drives" : "interfaces")
    readonly property var fields: disk
        ? [["read", "Read", "B/s"], ["write", "Write", "B/s"], ["busy", "busy", "%"],
           ["latency", "latency", "ms"], ["queue", "queue", ""], ["pending", "pending", ""]]
        : [["read", "Download", "B/s"], ["write", "Upload", "B/s"],
           ["errors", "errors", ""], ["drops", "drops", ""]]

    visible: devices.length > 0
    Layout.fillWidth: true
    spacing: C.Style.space(7)

    Ink {
        visible: !transfers.wide
        text: transfers.title
        font.bold: true
    }
    Repeater {
        model: transfers.devices.length
        ColumnLayout {
            id: device
            required property int index
            readonly property var dataRow: transfers.devices[index] || ({})
            Layout.fillWidth: true
            spacing: transfers.spacing

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 1
                color: Qt.alpha(C.Color.menu.text, 0.13)
            }
            GridLayout {
                id: grid
                Layout.fillWidth: true
                columns: transfers.wide ? transfers.fields.length + 1
                    : transfers.disk && transfers.width >= C.Style.space(340) ? 3 : 2
                columnSpacing: C.Style.space(8)
                rowSpacing: C.Style.space(6)
                ColumnLayout {
                    Layout.columnSpan: transfers.wide ? 1 : grid.columns
                    Layout.alignment: Qt.AlignBottom
                    Layout.fillWidth: true
                    Layout.preferredWidth: C.Style.space(transfers.disk ? 92 : 120)
                    spacing: C.Style.space(4)
                    Ink {
                        Layout.fillWidth: true
                        visible: transfers.wide && device.index === 0
                        text: transfers.title
                        font.pixelSize: C.Style.font.bodySmall
                        opacity: 0.78
                    }
                    Ink {
                        Layout.fillWidth: true
                        text: device.dataRow.name || ""
                        elide: Text.ElideMiddle
                        font.bold: true
                    }
                }
                Repeater {
                    model: transfers.fields.length
                    ColumnLayout {
                        id: cell
                        required property int index
                        readonly property var field: transfers.fields[index] || []
                        readonly property var value: device.dataRow[field[0]]
                        readonly property bool fault: !transfers.disk && index >= 2 && value > 0
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignBottom
                        Layout.preferredWidth: C.Style.space(!transfers.wide ? 1 : index < 2 ? 94 : 71)
                        spacing: C.Style.space(4)
                        Ink {
                            id: fieldName
                            Layout.fillWidth: true
                            visible: !transfers.wide || device.index === 0
                            text: transfers.words.t(cell.field[1] || "")
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            horizontalAlignment: transfers.wide ? Text.AlignRight : Text.AlignLeft
                            font.pixelSize: C.Style.font.bodySmall
                            opacity: 0.78
                        }
                        Ink {
                            Layout.fillWidth: true
                            Accessible.name: (device.dataRow.name || "") + " " + fieldName.text + " "
                                + (cell.value == null ? transfers.words.t("noReading") : text)
                            horizontalAlignment: transfers.wide ? Text.AlignRight : Text.AlignLeft
                            font.features: ({ "tnum": 1 })
                            font.bold: cell.fault
                            text: {
                                const precise = cell.field[0] === "latency" || cell.field[0] === "queue"
                                if (precise && cell.value > 0 && cell.value < 0.01)
                                    return "<" + Units.pretty(0.01, cell.field[2], 2)
                                return Units.friendly(cell.value, cell.field[2], precise ? 2 : 1)
                            }
                        }
                    }
                }
            }
        }
    }
}
