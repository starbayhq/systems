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
    readonly property color secondary: Tone.secondary(C.Color.menu.text, C.Color.menu.background)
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

    // A measured transfer straddling midnight is already in the overall
    // total. Only a gap or an unexplained older flag warrants "Partial".
    function row(label, counts, partial, gap, unassigned) {
        return {label, download:counts?.[0], upload:counts?.[1], unassigned,
                gap:!!gap, unknown:!!partial && !gap && !unassigned}
    }
    function current(label, month) {
        return month
            ? row(label, history.month, history.partialMonth, history.gapMonth, history.unassignedMonth)
            : row(label, history.today, history.partialToday, history.gapToday, history.unassignedToday)
    }
    readonly property var rows: {
        if (!meter) return []
        if (!totals) {
            const start = page * pageSize
            // Past periods stay fixed. Only today's and this month's rows need
            // the fresh counters, and the current date needn't be the first row.
            return records.slice(start, start + pageSize).map(entry => entry.date === currentDate && currentTotals
                ? current(dateLabel(entry.date), period === "months")
                : row(dateLabel(entry.date), [entry.download, entry.upload], entry.partial, entry.gap, entry.unassigned))
        }
        const since = usage?.started ? Qt.formatDateTime(new Date(usage.started * 1000), "d MMM hh:mm") : ""
        const session = since ? words.t(usage.persisted ? "sessionTraffic" : "panelTraffic").arg(since)
                              : words.t("traffic.session")
        const result = [row(session, since ? [usage.download, usage.upload] : null)]
        if (history) {
            const first = history.started ? Qt.formatDate(new Date(history.started * 1000), "d MMM yyyy") : ""
            result.push(current(words.t("traffic.today"), false), current(words.t("traffic.month"), true),
                        row(first ? words.t("traffic.since").arg(first) : words.t("traffic.total"),
                            history.total, history.partialTotal ?? history.partial, history.gapTotal))
        }
        return result
    }

    function transferNote(pair, precise = false) {
        const format = n => precise ? words.t("traffic.bytes").arg(Units.number(n, 0)) : Units.friendly(n, "B")
        return words.t("traffic.amounts").arg(format(pair[0])).arg(format(pair[1]))
    }
    // Adjacent records can refer to the same transfer. Never sum their
    // unassigned amounts or present one as an extra day of activity.
    readonly property string boundaryNote: {
        if (!history) return ""
        if (!totals) {
            if (!rows.some(r => r.unassigned)) return ""
            return words.t(period === "days" ? "traffic.betweenDays" : "traffic.betweenMonths")
        }
        const day = history.unassignedToday, month = history.unassignedMonth
        if (!day && !month) return ""
        if (day && !history.partialMonth && history.month)
            return words.t("traffic.midnight").arg(transferNote(day))
        if (month && (!day || (month[0] === day[0] && month[1] === day[1])))
            return words.t("traffic.monthChange").arg(transferNote(month))
        return words.t("traffic.dateChange").arg(transferNote(day))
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
        Layout.minimumWidth: Math.ceil(implicitWidth)
        Layout.preferredWidth: C.Style.space(104)
        horizontalAlignment: Text.AlignRight
        font.pixelSize: C.Style.font.bodySmall
        color: traffic.secondary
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
                readonly property var entry: traffic.rows[Math.floor(index / 3)] || ({})
                readonly property string label: entry.gap || entry.unknown
                    ? traffic.words.t("traffic.partial").arg(entry.label) : entry.label || ""
                readonly property bool explain: column === 0 && !!entry.unassigned
                readonly property bool primary: traffic.totals && index < 3
                Layout.fillWidth: true
                Layout.preferredWidth: C.Style.space(column === 0 ? 224 : 104)
                font.pixelSize: traffic.compact ? C.Style.font.bodySmall : C.Style.font.body
                font.features: ({ "tnum": 1 })
                font.bold: primary
                horizontalAlignment: column ? Text.AlignRight : Text.AlignLeft
                wrapMode: column ? Text.NoWrap : Text.WordWrap
                maximumLineCount: column ? 1 : 3
                text: column ? Units.friendly(column === 1 ? entry.download : entry.upload, "B")
                    : explain && !traffic.totals ? traffic.words.t("traffic.marked").arg(label) : label
                Accessible.name: column ? label + " " + traffic.words.t(column === 1
                    ? "traffic.downloaded" : "traffic.uploaded") + " " + text : label
                Accessible.description: explain
                    ? traffic.words.t("traffic.excluded").arg(traffic.transferNote(entry.unassigned, true)) : ""
                activeFocusOnTab: explain
                font.underline: explain && (activeFocus || hover.hovered)
                onActiveFocusChanged: if (activeFocus && explain) traffic.revealButton(cell)
                HoverHandler { id: hover; enabled: cell.explain }
                Loader {
                    active: cell.explain && (cell.activeFocus || hover.hovered)
                    anchors.fill: parent
                    sourceComponent: Ui.PanelToolTip {
                        visible: true
                        width: Math.min(implicitWidth, traffic.width)
                        text: cell.Accessible.description
                    }
                }
                Rectangle {
                    z: -1
                    anchors.right: parent.right
                    height: parent.height
                    width: cell.column === 1 && traffic.largestDownload > 0
                        ? parent.width * (cell.entry.download || 0) / traffic.largestDownload : 0
                    color: Qt.alpha(traffic.accent, 0.13)
                }
            }
        }
    }

    Ink {
        objectName: "transfer-boundary"
        visible: text.length > 0
        Layout.fillWidth: true
        font.pixelSize: C.Style.font.bodySmall
        wrapMode: Text.WordWrap
        maximumLineCount: 6
        text: traffic.boundaryNote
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
            color: traffic.secondary
            text: {
                if (!traffic.visible) return ""
                if (traffic.history === undefined) return traffic.words.t("traffic.loading")
                if (!traffic.history && traffic.meter?.recording === false) return ""
                if (!traffic.history) return traffic.words.t("traffic.unavailable")
                if (!traffic.totals && !traffic.records.length) return traffic.words.t("traffic.empty")
                const notes = []
                if (!traffic.totals) notes.push(traffic.words.t("traffic.observed"))
                if (traffic.rows.some(row => row.unknown)) notes.push(traffic.words.t("traffic.partialNote"))
                else if (traffic.rows.some(row => row.gap)) notes.push(traffic.words.t("traffic.gapNote"))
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
            color: traffic.secondary
            text: traffic.words.t(traffic.meter?.historyReadOnly ? "traffic.readOnly" : "traffic.saving")
        }
    }
}
