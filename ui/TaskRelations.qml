pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C

ColumnLayout {
    id: tree
    objectName: "taskRelations"
    required property var relations
    required property var words
    property string processKey: ""
    signal jump(string key)
    signal reveal(var item)

    property bool expanded: false
    readonly property var directParent: relations?.parent
    readonly property var olderParents: relations?.ancestors || []
    readonly property var childTasks: relations?.children || []
    readonly property int childCount: relations?.childCount ?? childTasks.length
    readonly property int previewCount: directParent ? 1 : 2
    readonly property bool canExpand: olderParents.length > 0 || childTasks.length > previewCount
    readonly property var links: {
        const result = []
        if (directParent) result.push({task: directParent, label: words.t("relations.parent")})
        if (expanded) {
            for (let i = 0; i < olderParents.length; ++i) {
                const label = words.t("relations.levelsUp").arg(C.I18n.formatNumber(i + 2))
                result.push({task: olderParents[i], label})
            }
        }
        for (const child of childTasks.slice(0, expanded ? childTasks.length : previewCount))
            result.push({task: child, label: words.t("relations.child")})
        return result
    }

    visible: links.length > 0 || !!relations?.partial
    spacing: C.Style.space(4)
    onProcessKeyChanged: expanded = false
    onCanExpandChanged: if (!canExpand) expanded = false

    RowLayout {
        visible: tree.canExpand
        Layout.fillWidth: true
        spacing: tree.spacing * 2
        Ink {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            font.pixelSize: C.Style.font.bodySmall
            opacity: .82
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            text: tree.childCount > 1
                ? tree.words.t("relations.withChildren").arg(C.I18n.formatNumber(tree.childCount))
                : tree.words.t("relations.title")
        }
        Press {
            id: more
            objectName: "taskRelationsToggle"
            Layout.maximumWidth: tree.width * .48
            text: tree.words.t(tree.expanded ? "relations.less" : "relations.more")
            Accessible.expandable: true
            Accessible.expanded: tree.expanded
            onActiveFocusChanged: if (activeFocus) tree.reveal(more)
            onClicked: if (visible && enabled) tree.expanded = !tree.expanded
        }
    }

    GridLayout {
        Layout.fillWidth: true
        uniformCellWidths: true
        columns: tree.links.length > 1 && tree.width >= C.Style.space(620) ? 2 : 1
        columnSpacing: tree.spacing * 2
        rowSpacing: tree.spacing
        Repeater {
            // Updating an existing slot keeps Tab focus. JumpRow checks the
            // original press target if a live refresh reorders the children.
            model: tree.links.length
            JumpRow {
                id: link
                required property int index
                readonly property var entry: tree.links[index]
                readonly property var task: entry?.task
                readonly property bool compact: width < C.Style.space(280)
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredWidth: 1
                implicitHeight: Math.max(C.Style.space(30), contents.implicitHeight + tree.spacing * 2)
                radius: C.Style.cornerRadius
                stripe: Qt.alpha(C.Color.menu.text, .045)
                target: task?.key || ""
                actionable: enabled && target !== tree.processKey && /^[1-9]\d*:\d+$/.test(target)
                    && target.split(":")[0] === String(task?.pid)
                description: roleText.text + " " + name.text + ", " + pid.text
                onActiveFocusChanged: if (activeFocus) tree.reveal(link)
                onFollow: key => {
                    if (visible && actionable && key === target) tree.jump(key)
                }

                GridLayout {
                    id: contents
                    anchors.fill: parent
                    anchors.leftMargin: link.inset
                    anchors.rightMargin: link.endInset
                    columns: link.compact ? 2 : 3
                    columnSpacing: tree.spacing * 2
                    rowSpacing: 0
                    Ink {
                        id: roleText
                        Layout.columnSpan: link.compact ? 2 : 1
                        Layout.preferredWidth: link.compact ? 1 : C.Style.space(84)
                        Layout.fillWidth: link.compact
                        text: link.entry?.label || ""
                        opacity: .78
                        font.pixelSize: C.Style.font.bodySmall
                        Accessible.ignored: true
                    }
                    Ink {
                        id: name
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: 1
                        text: link.task?.name || ""
                        elide: Text.ElideMiddle
                        Accessible.ignored: true
                    }
                    Ink {
                        id: pid
                        text: tree.words.t("work.pid") + " " + C.I18n.formatNumber(link.task?.pid || 0)
                        opacity: .82
                        font.pixelSize: C.Style.font.bodySmall
                        font.features: ({ "tnum": 1 })
                        Accessible.ignored: true
                    }
                }
            }
        }
    }

    Ink {
        Layout.fillWidth: true
        visible: text !== ""
        wrapMode: Text.WordWrap
        maximumLineCount: 4
        font.pixelSize: C.Style.font.bodySmall
        opacity: .82
        text: {
            const notes = []
            if (tree.expanded && tree.childCount > tree.childTasks.length)
                notes.push(tree.words.t("relations.limit").arg(C.I18n.formatNumber(tree.childTasks.length))
                    .arg(C.I18n.formatNumber(tree.childCount)))
            if (tree.relations?.partial) notes.push(tree.words.t("relations.partial"))
            return notes.join(" ")
        }
    }
}
