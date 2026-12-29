pragma ComponentBehavior: Bound
import Quickshell

ShellRoot {
    // Task navigation also checks controls that are hidden between replies.
    property bool includeHidden: false

    function find(item, match) {
        if (!item || (!includeHidden && !item.visible)) return null
        if (match(item)) return item
        for (const child of item.children) {
            const found = find(child, match)
            if (found) return found
        }
        return null
    }
}
