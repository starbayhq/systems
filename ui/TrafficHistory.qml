pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import qs.Ui as Ui
import "Tone.js" as Tone
import "Units.js" as Units

ColumnLayout {
    id: traffic
    required property var meter
    required property var words
    required property var session
    required property real viewportHeight
    signal revealButton(Item button)
    readonly property var usage: meter?.session
    readonly property var history: meter?.history
    readonly property color accent: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
    readonly property bool compact: width < C.Style.space(556)
    property string period: "totals"
    // Keep an anchor row in view as a tile moves between sizes. In a large
    // window a page fits two weeks of days or a year of recorded months.
    property int anchorRow: 0
    readonly property int pageSize: viewportHeight >= C.Style.space(680) ? (period === "months" ? 12 : 14)
        : viewportHeight >= C.Style.space(440) ? 7 : 4
    readonly property int page: Math.min(lastPage, Math.floor(anchorRow / pageSize))
    readonly property bool totals: period === "totals" || !history
    readonly property var records: totals ? [] : history?.[period] || []
    readonly property int lastPage: Math.max(0, Math.ceil(records.length / pageSize) - 1)
    readonly property string currentDate: (period === "days" ? history?.day : history?.day?.slice(0, 7)) || ""
    readonly property var currentTotals: period === "days" ? history?.today : history?.month
    // A stable scale across pages lets people compare last week with this week.
    readonly property real largestDownload: records.reduce((largest, entry) => Math.max(largest,
        entry.date === currentDate && currentTotals ? currentTotals[0] : entry.download), 0)
    readonly property var rows: {
        if (!meter) return []
        if (!totals) {
            const start = page * pageSize
            // Past periods stay fixed. Only today's and this month's rows need
            // the fresh counters, and the current date needn't be the first row.
            const partial = period === "days" ? history.partialToday : history.partialMonth
            return records.slice(start, start + pageSize).map(entry => entry.date === currentDate && currentTotals
                ? [dateLabel(entry.date), currentTotals[0], currentTotals[1], partial]
                : [dateLabel(entry.date), entry.download, entry.upload, entry.partial])
        }
        const since = usage?.started ? Qt.formatDateTime(new Date(usage.started * 1000), "d MMM hh:mm") : ""
        const session = since ? words.t(usage.persisted ? "sessionTraffic" : "panelTraffic").arg(since)
                              : words.t("traffic.session")
        const result = [[session, since ? usage.download : null, since ? usage.upload : null]]
        if (history) {
            const first = history.started ? Qt.formatDate(new Date(history.started * 1000), "d MMM yyyy") : ""
            result.push([words.t("traffic.today"), history.today?.[0], history.today?.[1], history.partialToday],
                        [words.t("traffic.month"), history.month?.[0], history.month?.[1], history.partialMonth],
                        [first ? words.t("traffic.since").arg(first) : words.t("traffic.total"),
                         history.total?.[0], history.total?.[1], history.partialTotal ?? history.partial])
        }
        return result
    }

    function dateLabel(iso) {
        // Stored calendar labels are local dates. Parsing ISO as UTC can shift a day.
        const parts = iso.split("-").map(Number)
        const date = new Date(parts[0], parts[1] - 1, parts[2] || 1, 12)
        return Qt.formatDate(date, parts.length === 3 ? "d MMM yyyy" : "MMM yyyy")
    }

    visible: meter?.kind === "network"
    Layout.fillWidth: true
    spacing: C.Style.space(8)
    onVisibleChanged: if (!visible) period = "totals"
    onHistoryChanged: if (!history) period = "totals"
    onPeriodChanged: anchorRow = 0

    component Header: Ink {
        Layout.fillWidth: true
        Layout.preferredWidth: C.Style.space(104)
        horizontalAlignment: Text.AlignRight
        font.pixelSize: C.Style.font.bodySmall
        opacity: 0.8
    }

    Ink {
        id: stopped
        visible: traffic.meter?.recording === false
        Layout.fillWidth: true
        text: traffic.words.t("traffic.stopped")
        wrapMode: Text.WordWrap
        maximumLineCount: 4
        font.bold: true
    }

    GridLayout {
        Layout.fillWidth: true
        columns: 3
        columnSpacing: C.Style.space(8)
        rowSpacing: C.Style.space(7)

        Ui.ButtonGroup {
            fontFamily: C.Style.font.menuFamily
            fontSize: C.Style.font.bodySmall
            id: periods
            visible: !!traffic.history
            Layout.columnSpan: traffic.compact ? 3 : 1
            Layout.minimumWidth: implicitWidth
            options: ["totals", "days", "months"].map(key => ({value: key, label: traffic.words.t("traffic." + key)}))
            value: traffic.period
            foreground: C.Color.menu.text
            background: C.Color.menu.background
            accent: traffic.accent
            Accessible.role: Accessible.PageTabList
            Accessible.name: traffic.words.t("traffic.period")
            onActiveFocusChanged: if (activeFocus) traffic.revealButton(periods)
            onChanged: value => traffic.period = value
        }
        Ink {
            visible: traffic.compact || !traffic.history
            Layout.fillWidth: true
            font.bold: true
            text: traffic.words.t("traffic.period")
        }
        Header { text: traffic.words.t("traffic.downloaded") }
        Header { text: traffic.words.t("traffic.uploaded") }

        Repeater {
            model: traffic.rows.length * 3
            Ink {
                id: cell
                required property int index
                readonly property int column: index % 3
                readonly property var row: traffic.rows[Math.floor(index / 3)] || []
                readonly property string label: row[3] ? traffic.words.t("traffic.partial").arg(row[0]) : row[0] || ""
                readonly property bool primary: traffic.totals && index < 3
                Layout.fillWidth: true
                Layout.preferredWidth: C.Style.space(column === 0 ? 224 : 104)
                font.pixelSize: traffic.compact ? C.Style.font.bodySmall : C.Style.font.body
                font.features: ({ "tnum": 1 })
                font.bold: primary
                horizontalAlignment: column ? Text.AlignRight : Text.AlignLeft
                wrapMode: column ? Text.NoWrap : Text.WordWrap
                maximumLineCount: column ? 1 : 3
                text: column ? Units.friendly(row[column], "B") : label
                Accessible.name: column ? label + " " + traffic.words.t(column === 1
                    ? "traffic.downloaded" : "traffic.uploaded") + " " + text : text
                Rectangle {
                    z: -1
                    anchors.right: parent.right
                    height: parent.height
                    width: cell.column === 1 && traffic.largestDownload > 0
                        ? parent.width * (cell.row[1] || 0) / traffic.largestDownload : 0
                    color: Qt.alpha(traffic.accent, 0.13)
                }
            }
        }
    }

    GridLayout {
        Layout.fillWidth: true
        visible: !!note.text || traffic.lastPage > 0
        columns: traffic.compact ? 1 : 2
        rowSpacing: C.Style.space(5)
        columnSpacing: C.Style.space(8)
        Ink {
            id: note
            Layout.fillWidth: true
            font.pixelSize: C.Style.font.bodySmall
            wrapMode: Text.WordWrap
            maximumLineCount: 6
            opacity: 0.82
            text: {
                if (!traffic.visible) return ""
                if (traffic.history === undefined) return traffic.words.t("traffic.loading")
                if (!traffic.history && traffic.meter?.recording === false) return ""
                if (!traffic.history) return traffic.words.t("traffic.unavailable")
                if (!traffic.totals && !traffic.records.length) return traffic.words.t("traffic.empty")
                const notes = []
                if (!traffic.totals) notes.push(traffic.words.t("traffic.observed"))
                if (traffic.rows.some(row => row[3])) notes.push(traffic.words.t("traffic.partialNote"))
                if (traffic.history.started) {
                    const date = new Date(traffic.history.started * 1000)
                    notes.push(traffic.words.t("traffic.begin").arg(Qt.formatDateTime(date, "d MMM yyyy, hh:mm")))
                }
                return notes.join(" ")
            }
        }
        RowLayout {
            visible: traffic.lastPage > 0
            Layout.alignment: Qt.AlignRight
            spacing: C.Style.space(5)
            Press {
                id: newer
                text: traffic.words.t("traffic.newer")
                enabled: traffic.page > 0
                opacity: enabled ? 1 : 0.48
                onActiveFocusChanged: if (activeFocus) traffic.revealButton(newer)
                onClicked: traffic.anchorRow = (traffic.page - 1) * traffic.pageSize
            }
            Ink {
                text: Units.number(traffic.page + 1, 0) + " / " + Units.number(traffic.lastPage + 1, 0)
                font.pixelSize: C.Style.font.bodySmall
                font.features: ({ "tnum": 1 })
            }
            Press {
                id: older
                text: traffic.words.t("traffic.older")
                enabled: traffic.page < traffic.lastPage
                opacity: enabled ? 1 : 0.48
                onActiveFocusChanged: if (activeFocus) traffic.revealButton(older)
                onClicked: traffic.anchorRow = (traffic.page + 1) * traffic.pageSize
            }
        }
    }

    GridLayout {
        visible: typeof traffic.meter?.recording === "boolean"
        Layout.fillWidth: true
        columns: traffic.compact ? 1 : 2
        columnSpacing: C.Style.space(12)
        rowSpacing: C.Style.space(3)
        Setting {
            id: save
            text: traffic.words.t("traffic.save")
            checked: traffic.meter?.recording === true
            enabled: !traffic.session.paused && !traffic.session.pausePending && !traffic.meter?.historyReadOnly
            busy: !!traffic.session.historyChange
            Accessible.description: status.visible ? status.text : stopped.text
            onActiveFocusChanged: if (activeFocus) traffic.revealButton(save)
            onClicked: if (enabled && !busy) traffic.session.saveHistory(!checked)
        }
        Ink {
            id: status
            visible: save.checked || !!traffic.meter?.historyReadOnly
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            maximumLineCount: 4
            font.pixelSize: C.Style.font.bodySmall
            opacity: .82
            text: traffic.words.t(traffic.meter?.historyReadOnly ? "traffic.readOnly" : "traffic.saving")
        }
    }
}
