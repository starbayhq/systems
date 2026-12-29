pragma ComponentBehavior: Bound
import QtQuick
import QtTest as Testing
import qs.Commons as C

GuiTest {
    required property string marker
    property int step: 0
    readonly property alias words: translations
    readonly property alias events: input
    C.Translations { id: translations; directory: Qt.resolvedUrl("plugin/i18n") }
    Testing.TestEvent { id: input }

    function key(code, modifiers = Qt.NoModifier) { input.keyClick(code, modifiers, 0) }
    function click(item, fraction = .5) {
        if (!item) return fail("missing control")
        input.mouseClick(item, item.width * fraction, item.height / 2, Qt.LeftButton, Qt.NoModifier, 0)
    }
    function fail(reason) {
        console.log(marker + "_FAIL", step, reason)
        Qt.quit()
    }
    function pass() {
        console.log(marker + "_PASS")
        Qt.quit()
    }
}
