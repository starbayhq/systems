pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import qs.Ui as Ui
import "Overview.js" as Overview
import "Tone.js" as Tone
import "Units.js" as Units

ColumnLayout {
    id: capacity
    required property var meter
    required property var words
    required property var session
    signal engaged()
    signal returnFocus()
    signal reveal(Item item)
    property bool technical: false
    readonly property var volumes: meter?.volumes || []
    readonly property var devices: meter?.devices || []
    readonly property bool wide: width >= C.Style.space(590)
    readonly property bool slim: width < C.Style.space(390)
    readonly property int barWidth: Math.round(width * .32)

    // Only the helper can offer an operation. Re-resolve it on each reading,
    // including the owner and target shown to the user. Row indices and
    // volume indices can both change while a confirmation is open.
    readonly property var choices: {
        const result = []
        const tokens = new Set()
        const duplicates = new Set()
        const readings = meter?.volumes || []
        for (const device of meter?.devices || []) {
            for (const action of device.actions || []) {
                if (!/^[0-9a-f]{64}$/.test(action?.token) || !action.name || !device.name) continue
                if (tokens.has(action.token)) duplicates.add(action.token)
                tokens.add(action.token)
                const volume = action.volume == null ? null : readings[action.volume]
                if (action.op === "unmount") {
                    if (!volume || !device.volumes?.includes(action.volume)) continue
                } else if (action.op !== "mount" || action.volume != null) continue
                const key = JSON.stringify([action.token, action.op, action.name, action.fs, action.size,
                    device.name, device.model, device.size, device.usb, volume?.path, volume?.fs])
                result.push({key, device, action, volume})
            }
        }
        return result.filter(choice => !duplicates.has(choice.action.token))
    }
    readonly property bool available: visible && session.ready && !session.failed && !session.paused
        && !session.pausePending && !session.driveAction
    property string reviewing: ""
    property Item origin
    readonly property var selection: reviewing ? choices.find(c => c.key === reviewing) : null
    property var submitted: null
    readonly property var feedback: session.driveAction || session.driveResult
    readonly property string feedbackDrive: {
        if (!feedback || feedback.token !== submitted?.action.token) return ""
        const owner = submitted.device
        return devices.some(d => d.name === owner.name && d.model === owner.model && d.size === owner.size)
            ? owner.name : ""
    }
    onAvailableChanged: if (!available) cancel()
    onChoicesChanged: if (reviewing && !choices.some(c => c.key === reviewing)) {
        cancel()
        changed.restart()
    }
    onMeterChanged: if (!meter) changed.stop()
    Timer { id: changed; interval: 8500 }

    function review(choice, button) {
        if (!available || reviewing || !choices.some(c => c.key === choice.key)) return
        engaged()
        changed.stop()
        origin = button
        reviewing = choice.key
    }

    function cancel() {
        if (!reviewing) return false
        const key = reviewing
        reviewing = ""
        if (origin?.key === key && origin.visible && origin.enabled) origin.forceActiveFocus()
        else returnFocus()
        origin = null
        return true
    }

    function confirm(key) {
        if (!available || !selection || key !== selection.key) return
        submitted = selection
        reviewing = ""
        origin = null
        returnFocus()
        if (!session.requestDrive(submitted.action)) changed.restart()
    }

    // One filesystem may span several drives. Show its free space just once
    // and point the other drives at the row that owns the reading.
    readonly property var groups: {
        const owners = []
        const result = devices.map(device => {
            const rows = []
            const sharedWith = []
            for (const index of device.volumes || []) {
                if (!Number.isInteger(index) || !volumes[index]) continue
                const owner = owners[index]
                if (!owner) {
                    const row = {index, volume: volumes[index], shared: false}
                    rows.push(row)
                    owners[index] = {device, row}
                } else if (owner.device !== device) {
                    owner.row.shared = true
                    if (!sharedWith.includes(owner.device)) sharedWith.push(owner.device)
                }
            }
            return {device, rows, sharedWith}
        })
        // Keep mounted storage visible when the physical drive is unknown
        // or a collector only supplies filesystem readings.
        const rest = []
        volumes.forEach((volume, index) => {
            if (volume && !owners[index]) rest.push({index, volume})
        })
        if (rest.length) result.push({rows: rest, sharedWith: []})
        return result
    }

    function driveLabel(device) {
        if (!device) return words.t("storage.other")
        const name = Overview.driveName(device, devices, words, technical)
        return device.usb ? name + " · " + words.t("storage.usb") : name
    }

    function volumeLabel(volume, shared) {
        const parts = [technical && volume.path ? volume.path.replace(/\s+/g, " ")
                                                : Overview.volumeLabel(volume, words)]
        if (technical && volume.fs) parts.push(volume.fs)
        if (shared) parts.push(words.t("storage.shared"))
        if (volume.readOnly) parts.push(words.t("storage.readOnly"))
        return parts.join(" · ")
    }

    visible: !!meter && (groups.length > 0 || !!feedback || changed.running)
    Layout.fillWidth: true
    spacing: C.Style.space(9)

    component Wrapped: Ink {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        maximumLineCount: 12
    }
    component Feedback: Wrapped {
        id: note
        objectName: capacity.session.driveAction ? "storage-pending" : "storage-result"
        font.pixelSize: C.Style.font.bodySmall
        text: {
            if (changed.running) return capacity.words.t("storage.changed")
            const entry = capacity.feedback
            if (!entry) return ""
            const path = "/dev/" + entry.name
            if (entry.message) return path + " · " + capacity.words.t(entry.message)
            return capacity.words.t(entry.op === "mount" ? "storage.mounting" : "storage.unmounting").arg(path)
        }
        onVisibleChanged: if (visible) Qt.callLater(revealFeedback)
        function revealFeedback() { if (visible) capacity.reveal(note) }
    }

    Ui.PanelSectionHeader {
        visible: !capacity.devices.length && capacity.volumes.length > 0
        fontFamily: C.Style.font.menuFamily
        text: capacity.words.t("volumes")
        color: C.Color.menu.text
        fontSize: C.Style.font.body
    }
    TextMetrics {
        id: percentWidth
        font.family: C.Style.font.menuFamily
        font.pixelSize: C.Style.font.bodySmall
        text: capacity.words.t("spaceFull").arg(Units.pretty(100, "%", 0))
    }
    Repeater {
        model: capacity.groups.length
        ColumnLayout {
            id: drive
            required property int index
            readonly property var group: capacity.groups[index]
            readonly property var device: group?.device
            readonly property var rows: group?.rows || []
            Layout.fillWidth: true
            spacing: C.Style.space(5)

            Ui.PanelSeparator { Layout.fillWidth: true; visible: drive.index > 0 }
            GridLayout {
                visible: capacity.devices.length > 0
                Layout.fillWidth: true
                columns: capacity.wide ? 3 : 2
                columnSpacing: C.Style.space(14)
                rowSpacing: C.Style.space(3)
                Wrapped {
                    id: driveTitle
                    objectName: "storage-drive-" + (drive.device?.name || "other")
                    text: capacity.driveLabel(drive.device)
                    font.bold: true
                }
                Ink {
                    text: drive.device?.size > 0 ? Units.friendly(drive.device.size, "B") : ""
                    font.features: ({ "tnum": 1 })
                    Accessible.name: text ? driveTitle.text + " " + text : ""
                }
                DriveActions {
                    storage: capacity
                    device: drive.device
                    title: driveTitle.text
                    status: {
                        if (!drive.device) return ""
                        const others = drive.group.sharedWith
                        if (others.length) return capacity.words.t("storage.sharedWith")
                            .arg(others.map(d => Overview.driveName(d, capacity.devices,
                                capacity.words, capacity.technical)).join(", "))
                        return drive.rows.length ? "" : Overview.driveState(drive.device, capacity.words)
                    }
                }
            }
            Feedback {
                visible: !capacity.reviewing && !changed.running && !!capacity.feedbackDrive
                    && capacity.feedbackDrive === drive.device?.name
            }
            Repeater {
                model: drive.rows.length
                GridLayout {
                    id: row
                    required property int index
                    readonly property var entry: drive.rows[index]
                    readonly property var volume: entry?.volume || ({})
                    readonly property bool measured: Number.isFinite(volume.available) && volume.available >= 0
                    readonly property bool hasTotal: Number.isFinite(volume.total) && volume.total > 0
                    Layout.fillWidth: true
                    columns: capacity.wide ? 3 : capacity.slim ? 1 : 2
                    columnSpacing: C.Style.space(14)
                    rowSpacing: C.Style.space(3)
                    Wrapped {
                        id: label
                        objectName: "storage-volume-" + row.entry?.index
                        text: capacity.volumeLabel(row.volume, row.entry?.shared)
                        font.pixelSize: C.Style.font.bodySmall
                        opacity: 0.82
                    }
                    Wrapped {
                        objectName: "storage-space-" + row.entry?.index
                        Layout.fillWidth: capacity.slim
                        text: {
                            if (!row.measured) return capacity.words.t("storage.unavailable")
                            const free = Units.friendly(row.volume.available, "B")
                            return row.hasTotal ? capacity.words.t("spaceFree").arg(free)
                                .arg(Units.friendly(row.volume.total, "B")) : capacity.words.t("storage.free").arg(free)
                        }
                        font.features: ({ "tnum": 1 })
                        Accessible.name: label.text + " " + text
                    }
                    RowLayout {
                        visible: row.measured && row.hasTotal && Number.isFinite(row.volume.percent)
                        Layout.columnSpan: capacity.wide || capacity.slim ? 1 : 2
                        Layout.fillWidth: !capacity.wide
                        Layout.preferredWidth: capacity.barWidth
                        spacing: C.Style.space(8)
                        Rectangle {
                            objectName: "storage-bar-" + row.entry?.index
                            Layout.fillWidth: true
                            implicitHeight: C.Style.space(5)
                            color: Qt.alpha(C.Color.menu.text, 0.13)
                            Rectangle {
                                anchors.left: parent.left
                                height: parent.height
                                width: parent.width * Math.max(0, Math.min(100, row.volume.percent || 0)) / 100
                                color: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.accent)
                            }
                        }
                        Ink {
                            Layout.minimumWidth: Math.ceil(percentWidth.advanceWidth)
                            horizontalAlignment: Text.AlignRight
                            text: Overview.spaceFull(row.volume, capacity.words)
                            font.pixelSize: C.Style.font.bodySmall
                            font.features: ({ "tnum": 1 })
                            Accessible.name: label.text + " " + text
                        }
                    }
                }
            }
            DriveHealth {
                storage: capacity
                device: drive.device
                title: driveTitle.text
            }
        }
    }
    Feedback {
        visible: !capacity.reviewing && (changed.running || (!!capacity.feedback && !capacity.feedbackDrive))
    }
    Wrapped {
        objectName: "storage-mount-hint"
        visible: !!text
        text: [capacity.devices.some(d => d.state === "unmounted") ? capacity.words.t("storage.mountHint") : "",
               capacity.devices.some(d => d.state === "locked") ? capacity.words.t("storage.unlockHint") : ""]
            .filter(Boolean).join(" ")
        font.pixelSize: C.Style.font.bodySmall
        opacity: 0.82
    }
}
