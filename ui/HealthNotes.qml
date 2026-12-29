pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import qs.Commons as C
import "Health.js" as Health
import "Tone.js" as Tone

// Insights can open any affected resource. A resource page shows only its
// own findings and leaves navigation to the regular Tasks and Insights links.
ColumnLayout {
    id: notes
    required property var session
    property string channel: ""
    property var summaryIssue: null
    property bool expanded: false
    readonly property var words: session.strings
    readonly property var health: session.health
    readonly property bool all: !channel
    readonly property var issues: (health?.issues || []).filter(issue =>
        (all || (issue.target === channel && issue.reason !== "drive"))
        && !["oomKill", "max", "high", "throttled"].includes(issue.reason))
    readonly property color warning: Tone.accent(C.Color.menu.text, C.Color.menu.background, C.Color.warning)
    signal inspect(string key, var origin)
    signal reveal(Item item)
    visible: enabled && (issues.length > 0 || (all && (!health?.issues?.length || (expanded && !!health?.missing?.length))))
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    spacing: C.Style.space(8)

    component Line: Ink {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        wrapMode: Text.Wrap
        maximumLineCount: 5
        visible: !!text
    }
    Line {
        objectName: "health-summary"
        text: notes.all && !notes.health?.issues?.length ? Health.summary(notes.health, notes.words) : ""
        font.bold: notes.health?.status === "clear"
    }
    Repeater {
        model: notes.issues.length
        JumpRow {
            id: item
            required property int index
            readonly property var issue: notes.issues[index]
            readonly property string reportKey: issue ? JSON.stringify([target, issue.reason, issue.name]) : ""
            objectName: "health-" + (issue?.reason || "")
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            implicitHeight: body.implicitHeight + padding * 2
            readonly property int padding: C.Style.space(8)
            target: notes.all ? issue?.target ?? "" : ""
            description: title.text + " " + advice.text + " " + proof.text + " " + task.text
            stripe: Qt.alpha(notes.warning, .06)
            onFollow: key => notes.inspect(key, item)
            onActiveFocusChanged: if (activeFocus) notes.reveal(item)
            Rectangle {
                width: C.Style.space(2)
                height: parent.height
                color: notes.warning
            }
            ColumnLayout {
                id: body
                x: item.inset
                width: Math.max(0, item.width - x - item.endInset)
                y: item.padding
                spacing: C.Style.space(5)
                Line {
                    id: title
                    text: item.issue && item.issue === notes.summaryIssue
                        ? notes.words.t("health.next") : Health.headline(item.issue, notes.words)
                    color: Tone.accent(C.Color.menu.text, item.surface, C.Color.warning)
                    font.bold: true
                }
                Line {
                    id: advice
                    text: item.issue ? notes.words.t("health.tip." + item.issue.reason) : ""
                }
                Line {
                    id: proof
                    text: notes.expanded ? Health.evidence(item.issue, notes.words) : ""
                    font.pixelSize: C.Style.font.bodySmall
                    color: item.secondary
                }
                Line {
                    id: task
                    text: Health.context(item.issue, notes.words)
                    font.pixelSize: C.Style.font.bodySmall
                    color: item.secondary
                }
            }
        }
    }
    Line {
        visible: notes.all && notes.expanded && !!text
        text: (notes.health?.missing || []).length
            ? notes.words.t("health.missing").arg(notes.health.missing.map(key => notes.words.t(key)).join(", ")) : ""
        color: Tone.secondary(C.Color.menu.text, C.Color.menu.background, .84)
        font.pixelSize: C.Style.font.bodySmall
    }
}
