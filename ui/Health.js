.pragma library
.import "Units.js" as Units

// The helper decides what has actually been observed. Keep presentation and
// translation here, shared by the compact bar panel and the full window.
function headline(issue, words) {
    if (!issue) return ""
    const value = issue.value
    switch (issue.reason) {
    case "drive": return issue.name ? words.t("health.drive").arg(issue.name) : words.t("driveHealth.warning")
    case "space": {
        const location = issue.name === "/" ? words.t("volumeSystem") : issue.name || words.t("volumeHome")
        return words.t("health.space").arg(Units.friendly(value, "B")).arg(location)
    }
    case "heat":
        return issue.name ? words.t("health.heat").arg(issue.name) : words.t("heatWarning")
    case "memory": return words.t("health.memory").arg(Units.memory(value))
    case "battery": return words.t("health.battery").arg(Units.pretty(value, "%", 0))
    case "waitCpu": return words.t("wait.cpu")
    case "waitDisk": return words.t("wait.disk")
    case "waitMemory": return words.t("wait.memory")
    default: return words.t("finding." + issue.reason)
    }
}

function summary(health, words) {
    const first = health?.issues?.[0]
    if (first) return headline(first, words)
    if (!health || health.status === "checking") return words.t("health.checking")
    if (health.status === "clear") return words.t("health.clear")
    return words.t("health.limited")
}

function evidence(issue, words) {
    if (!issue) return ""
    if (issue.reason.startsWith("wait"))
        return words.t("health.waitEvidence").arg(Units.pretty(issue.value, "%"))
    if (issue.reason === "heat" && Number.isFinite(issue.value))
        return words.t("cpuTemperature").arg(Units.pretty(issue.value, "°C"))
    return ""
}

function context(issue, words) {
    if (!issue?.task || !Number.isFinite(issue.task.value)) return ""
    const value = issue.target === "memory" ? Units.memory(issue.task.value)
        : Units.friendly(issue.task.value, issue.target === "disk" ? "B/s" : "%")
    return words.t("health.busy").arg(value).arg(issue.task.name)
}
