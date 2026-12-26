pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Tone.js" as Tone
import "Units.js" as Units

ColumnLayout {
    id: report
    required property var storage
    required property var device
    required property string title
    readonly property var words: storage.words
    readonly property var reading: device?.health
    readonly property string name: device?.name || ""
    readonly property string identity: JSON.stringify([name, device?.model, device?.size])
    readonly property bool stale: !!reading?.stale || reading?.status === "stale"
    readonly property string stamp: reading?.updated > 0
        ? Qt.formatDateTime(new Date(reading.updated * 1000), "d MMM yyyy hh:mm") : ""
    readonly property string temperature: Number.isFinite(reading?.temperature)
        ? Units.pretty(reading.temperature, "°C", 0) : ""
    readonly property bool sensor: reading?.temperatureSource === "hwmon"
    readonly property string status: {
        if (stale) return "stale"
        const state = reading?.status
        if (state === "warning" || state === "failing" || state === "checking") return state
        // A historical count deserves context even if SMART has no active alert.
        if (reading?.mediaErrors > 0) return "errors"
        if (reading?.badSectors > 0 || reading?.pending > 0) return "sectors"
        if (reading?.wear >= 100) return "worn"
        return state === "ok" ? "ok" : "unavailable"
    }
    readonly property string advice: {
        if (status === "failing" && reading?.warnings?.length === 1 && reading.warnings[0] === "temperature")
            return words.t("driveHealth.cooling")
        if (status === "warning" || status === "failing") return words.t("driveHealth.backup")
        return ["errors", "sectors", "worn"].includes(status) ? words.t("driveHealth.checkBackup") : ""
    }
    readonly property var counters: expanded && reading
        ? ["hours", "wear", "unsafeShutdowns", "mediaErrors", "badSectors", "pending"]
            .filter(key => Number.isFinite(reading[key])) : []
    readonly property bool available: !!stamp || sensor
    property bool expanded: false
    onIdentityChanged: expanded = false
    onAvailableChanged: if (!available) expanded = false
    visible: !!reading
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    spacing: C.Style.space(5)

    function reveal() {
        if (visible && toggle.visible) storage.reveal(expanded ? report : toggle)
    }

    component Line: Ink {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        font.pixelSize: C.Style.font.bodySmall
        wrapMode: Text.Wrap
        maximumLineCount: 12
        visible: !!text
    }

    RowLayout {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        spacing: C.Style.space(6)
        Line {
            id: summary
            objectName: "storage-health-" + report.name
            text: {
                if (!report.reading) return ""
                if (report.status === "checking" && report.storage.session.paused) return report.words.t("paused")
                const state = report.words.t("driveHealth." + report.status)
                const detail = report.stale ? report.stamp : report.temperature
                return detail ? state + " · " + detail : state
            }
            color: report.advice ? Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.warning)
                                 : C.Color.menu.text
            opacity: report.advice ? 1 : .84
            font.bold: !!report.advice
            font.features: ({ "tnum": 1 })
            Accessible.name: report.title + " " + text
        }
        Press {
            id: toggle
            objectName: "storage-health-toggle-" + report.name
            visible: report.available
            enabled: !report.storage.reviewing
            text: report.words.t(report.expanded ? "hideDetails" : "details")
            bordered: false
            chosen: report.expanded
            Accessible.name: report.title + " " + report.words.t(report.expanded ? "hideDetails" : "showDetails")
            Accessible.description: summary.text
            Accessible.checkable: true
            Accessible.checked: chosen
            onActiveFocusChanged: if (activeFocus) report.storage.reveal(toggle)
            onClicked: if (visible && enabled) {
                report.storage.engaged()
                report.expanded = !report.expanded
                Qt.callLater(report.reveal)
            }
        }
    }
    Line { text: report.advice }
    Line {
        objectName: "storage-health-report-" + report.name
        text: {
            if (!report.expanded) return ""
            const fields = []
            if (report.stamp) {
                if (report.reading?.protocol === "ata") fields.push("ATA")
                if (report.reading?.protocol === "nvme") fields.push("NVMe")
                fields.push(report.words.t("driveHealth.report").arg(report.stamp))
            }
            if (report.stale && report.temperature) fields.push(report.temperature)
            if (report.sensor) fields.push(report.words.t("driveHealth.sensor"))
            return fields.join(" · ")
        }
        opacity: .84
    }
    Line {
        text: report.expanded ? (report.reading?.warnings || [])
            .map(key => report.words.t("driveHealth." + key)).join(" ") : ""
    }
    GridLayout {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        visible: report.counters.length > 0
        columns: Math.min(Math.max(report.counters.length, 1),
            report.width >= C.Style.space(660) ? 4 : report.width >= C.Style.space(300) ? 2 : 1)
        columnSpacing: C.Style.space(12)
        rowSpacing: C.Style.space(7)
        Repeater {
            model: report.counters.length
            FactCell {
                required property int index
                readonly property string field: report.counters[index] || ""
                objectName: "storage-health-" + field + "-" + report.name
                caption: field ? report.words.t("driveHealth." + field) : ""
                value: Units.pretty(report.reading?.[field], field === "wear" ? "%" : "", 0)
            }
        }
    }
    Line {
        text: {
            const notes = []
            if (report.counters.includes("wear")) notes.push(report.words.t("driveHealth.wearNote"))
            if (report.counters.includes("unsafeShutdowns") && report.reading?.unsafeShutdowns > 0)
                notes.push(report.words.t("driveHealth.shutdownNote"))
            if (report.counters.includes("badSectors")) notes.push(report.words.t("driveHealth.sectorNote"))
            return notes.join(" ")
        }
        opacity: .84
    }
}
