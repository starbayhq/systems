pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io
import Quickshell.Hyprland

Item {
    id: model
    required property var strings
    required property string page
    required property string detailKey
    required property DriveJob driveJob
    readonly property bool listing: page === "tasks"
    readonly property bool inspecting: page === "insights"
    readonly property bool canTrack: !trendSpan && ["cpu", "memory", "disk"].includes(detailKey)
    property int trendSpan: 0
    property var trends: null
    property var trendData: null
    property var trendChange: null
    property real trendReadAt: 0
    onTrendSpanChanged: {
        trendData = null
        trendReadAt = 0
        if (trendSpan) showGpuApps = false
        if ((trendSpan || gpuTechnical) && ready && !paused && !pausePending) dispatch("tick")
    }
    property bool trackApps: false
    property bool networkAppsEnabled: false
    property var networkApps: null
    property int networkCycle: 0
    property int networkTicket: 0
    onNetworkAppsEnabledChanged: {
        networkApps = null
        networkCycle++
        networkTicket = 0
        if (networkAppsEnabled) Hyprland.refreshToplevels()
        if (ready && !failed && !paused && !pausePending)
            dispatch("tick")
    }
    property bool gpuTechnical: false
    onGpuTechnicalChanged: if (gpuTechnical && !pausePending) dispatch("tick")
    property bool showGpuApps: false
    property var gpuReport: null
    onDetailKeyChanged: {
        gpuTechnical = false
        trendSpan = 0
        networkAppsEnabled = false
        showGpuApps = false
        if (detailKey === "disk" && ready && !paused && !pausePending) dispatch("tick")
    }
    onShowGpuAppsChanged: {
        gpuReport = null
        if (showGpuApps && ready && !paused && detailKey.startsWith("gpu:")) {
            Hyprland.refreshToplevels()
            dispatch("tick")
        }
    }
    onCanTrackChanged: if (!canTrack) trackApps = false
    onTrackAppsChanged: {
        if (trackApps && ready && canTrack && !paused) {
            Hyprland.refreshToplevels()
            // Give the compositor a chance to refresh, even on a five-second interval.
            if (tick.running) {
                tick.interval = 550
                tick.restart()
            }
        }
    }
    readonly property int mode: page === "tasks" ? 1 : page === "insights" ? 2 : 0
    property var insights: null
    property var health: null
    property var incidents: []
    property bool paused: false
    property int intervalMs: 2000
    property int span: 60
    property var meters: []
    readonly property var networkHistory: meters.find(m => m.kind === "network")?.history
    property var tasks: null
    // A view of a cached page has the timestamp of the scan that supplied
    // it. Reordering, selecting and pausing must never manufacture samples.
    property real taskAt: -1
    property double taskTime: 0
    property bool resetActivity: true
    property var uptime: null
    property var points: []
    property bool failed: false
    property bool waiting: false
    property bool draining: false
    property bool pauseRequested: false
    // The same controls that must wait during a manual pause must also
    // discard confirmations until the first current snapshot on return.
    property bool background: false
    property bool parked: false
    property bool resumePending: false
    readonly property bool pausePending: pauseRequested || resumePending
    property var historyChange: null
    // A page change may still be waiting behind a previous view or scan.
    // Freeze only once the new page's own readings are on their way.
    readonly property bool canPause: !failed && meters.length > 0 && !pausePending && !historyChange
        && !trendChange && !driveAction && (paused || (!modeUpdate.running && !needsPoll))
    property string notice: ""
    // Sorting or scrolling detaches the selection. Retain that choice when
    // the user leaves Tasks and the list is recreated in this session.
    property bool followSelection: true
    property bool followOnRefresh: false
    property var query: ({search:"", mode:"apps", mine:false, sort:"cpu",
                          asc:false, selected:"", expanded:"", offset:0, limit:50, scope:"", scopeName:""})

    signal dismiss()
    signal deferredNotice(string key)
    signal settingFailed()
    // Fired only after the returned snapshot has replaced the previous one.
    // A confirmation can now recheck its exact target before sending a request.
    signal replyProcessed(string effect)
    property int serial: 0
    property int revision: 0
    property int sentRevision: 0
    property bool needsPoll: false
    property bool checkpointPending: false
    property bool fresh: false
    property bool ready: false
    property bool hasSnapshot: false
    property string sentOp: ""
    property string rateSource: ""
    property var taskWindows: listing ? Hyprland.toplevels.values : []
    // New Wayland handles arrive before Hyprland supplies their PID.
    // Coalesce opens without refreshing the client list on every scan.
    readonly property bool watchesWindows: ready && !background && !failed
        && (listing || trackApps || networkAppsEnabled || showGpuApps)
    Connections {
        target: Hyprland
        enabled: model.watchesWindows
        function onRawEvent(event) {
            if (event?.name === "openwindow" && !newWindows.running) newWindows.start()
        }
    }
    Timer {
        id: newWindows
        interval: 80
        onTriggered: if (model.watchesWindows) Hyprland.refreshToplevels()
    }
    property var lastWindows: null
    property double nextWindowId: 0

    // Keep stale controls disabled until the post-operation snapshot arrives,
    // even when another reading was already in flight.
    property var refreshingDrive: null
    property int refreshTicket: 0
    readonly property var driveAction: driveJob.active || refreshingDrive
    readonly property var driveResult: driveJob.result
    function requestDrive(action) {
        if (!ready || failed || paused || pausePending || driveAction || detailKey !== "disk") return false
        const devices = meters.find(m => m.kind === "disk")?.devices || []
        for (const disk of devices) {
            const current = disk.actions?.find(a => a.token === action.token && a.op === action.op && a.name === action.name)
            if (current) return driveJob.start(current)
        }
        return false
    }
    Connections {
        target: model.driveJob
        function onCompleted(action) {
            if (!model.ready || model.failed || model.paused) return
            model.refreshingDrive = action
            model.dispatch("tick")
        }
    }

    function windows(includeDetails = true, toplevels = Hyprland.toplevels.values) {
        const items = []
        const pairs = new Set(), captions = new Set(), targets = new Map()
        let extra = 0, limited = false
        for (const win of toplevels) {
            const info = win.lastIpcObject
            const handle = win.wayland
            if (!Number.isInteger(info?.pid) || info.pid <= 0 || info.mapped === false || !handle) continue
            const fullApp = String(handle.appId || info.class || "")
            const app = fullApp.slice(0,64)
            const key = info.pid + ":" + app
            // Keep room for 96 distinct PID/app pairs even when one app
            // has dozens of documents. Bound the whole request to 160 hints.
            const repeated = pairs.has(key)
            if (repeated && !includeDetails) continue
            if (!repeated && pairs.size === 96) { limited = true; break }
            const item = {pid:info.pid, app}
            if (includeDetails) {
                item.workspace = String(win.workspace?.name || "").slice(0,24)
                item.title = String(win.title || "").slice(0,128)
                // Lengths keep separators in app IDs, workspaces and titles unambiguous.
                const caption = key.length + ":" + item.workspace.length + ":" + key + item.workspace + item.title
                if (captions.has(caption)) continue
                if (repeated && extra === 64) { limited = true; continue }
                if (repeated) ++extra
                captions.add(caption)
                // The helper receives only an opaque ID. Compositor objects
                // and addresses stay local, paired with the displayed rows.
                const old = lastWindows?.targets?.get(handle)
                item.windowId = old && old.address === win.address && old.pid === info.pid
                    ? old.id : ++nextWindowId
                targets.set(handle, {id:item.windowId, address:win.address, pid:info.pid, app:fullApp})
            }
            pairs.add(key)
            items.push(item)
        }
        return {items, limited, targets}
    }
    function visit(pid, windowId) {
        if (!pid || !listing || !ready || failed || paused || pausePending || revision !== sentRevision) return
        for (const win of taskWindows) {
            const handle = win.wayland
            if (!handle || typeof handle.activate !== "function") continue
            const target = tasks?.windowTargets?.get(handle)
            const info = win.lastIpcObject
            if (target && target.id === windowId && target.pid === pid && info?.pid === pid
                    && info.mapped !== false && target.address === win.address
                    && target.app === String(handle.appId || info.class || "")) {
                handle.activate()
                dismiss()
                return
            }
        }
        announce("work.windowGone")
    }
    function announce(key) {
        // Keep the outgoing panel frozen. Only a recording error belongs
        // to the next session, never a task result or a reading.
        if (["traffic.settingFailed", "trends.failed", "trends.changed"].includes(key)) {
            if (draining) deferredNotice(key)
            else settingFailed()
        }
        if (draining) return
        notice = key
        clearNotice.restart()
    }
    property double lastEdit: 0
    function filterDelay(first) {
        // Leave the first key time to become a word. Once typing has a
        // rhythm, wait just beyond it, up to the original burst delay.
        const now = Date.now(), gap = now - lastEdit
        lastEdit = now
        if (first || gap < 0) return 95
        if (gap > 120) return 48
        return Math.min(95, Math.max(48, gap + 24))
    }
    function change(patch) {
        const before = query.search
        const sourceChanged = patch.mode && (patch.mode === "startup") !== (query.mode === "startup")
        if ("selected" in patch && patch.selected !== query.selected) {
            patch.pss = ""
            resetActivity = true
        }
        if (("mine" in patch && patch.mine !== query.mine) || ("scope" in patch && patch.scope !== query.scope))
            resetActivity = true
        // A service, relation or chart link opens a specific process.
        // Let the helper return its page directly on this request only.
        const locate = patch.mode === "processes" && !!patch.selected
        query = Object.assign({}, query, patch, {locate, lastPage:patch.lastPage === true})
        revision++
        if (listing) {
            if (sourceChanged && !paused) {
                edit.stop()
                hasSnapshot = false
                tasks = null
                dispatch("tick")
                return
            }
            const filtering = "search" in patch && !patch.mode && !patch.selected
            // Start a new page or ordering now, but still coalesce arrow-key
            // selection changes. Clearing or pasting also skips the delay.
            if (filtering && (query.mode === "startup" || !patch.search || patch.search.length > before.length + 1))
                return flushQuery()
            if (!filtering && ("sort" in patch || "serviceSort" in patch || "offset" in patch || "expanded" in patch))
                return flushQuery()
            edit.interval = filtering ? filterDelay(!before) : 0
            edit.restart()
        }
    }
    function flushQuery() {
        // A tick may already include this edit. If an older request is in
        // flight, receive() sends the latest revision once the timer is stopped.
        edit.stop()
        if (!waiting && revision !== sentRevision) dispatch("view")
    }
    function scheduledPoll() {
        // A due scan would include the pending filter anyway. Show it on
        // the cached sample first, then queue the scan behind that one view.
        if (listing && hasSnapshot && !waiting && edit.running && edit.interval > 0) flushQuery()
        dispatch("tick")
    }
    function taskActivity(detail) {
        const old = tasks?.detail
        const same = !resetActivity && old && old.key === detail.key && old.uid === detail.uid
            && (detail.group || old.name === detail.name)
        const samples = same ? (tasks.activity || []) : []
        const last = samples[samples.length - 1]
        if (last?.at === taskAt) return samples
        // Keep only numbers for one selection. A subtotal can be inspected
        // but can't set a peak or join a line between complete readings.
        const values = {cpu:detail.cpu, memory:detail.memory, io:detail.io,
            read:detail.ioPartial ? null : detail.read, write:detail.ioPartial ? null : detail.write}
        const point = {at:taskAt, time:taskTime, values}
        if (detail.cpuPartial || detail.memoryPartial || detail.ioPartial) {
            const partial = {members:detail.members}
            for (const field of ["cpu", "memory", "io"]) {
                if (!detail[field + "Partial"]) continue
                partial[field] = values[field]
                partial[field + "Measured"] = detail[field + "Measured"]
                values[field] = null
            }
            point.partial = partial
        }
        if (!last || last.at > taskAt) return [point]
        let first = Math.max(0, samples.length - 600)
        while (first < samples.length && samples[first].at < taskAt - 300) ++first
        const next = samples.slice(first)
        next.push(point)
        return next
    }
    function publishTasks(jobs, at, restarted) {
        hasSnapshot = true
        // Even a superseded poll supplies the next cached view.
        if (Number.isFinite(at)) {
            taskAt = at
            taskTime = Date.now()
        }
        if (restarted) resetActivity = true
        if (revision !== sentRevision) return
        // Scrolling or moving focus during a scan takes precedence
        // over a redirect. Request the original page from that sample.
        if (jobs.followed && !followOnRefresh) {
            ++revision
            return
        }
        // When a page disappears, keep the page actually shown.
        // Otherwise the next poll can jump back as new tasks start.
        const offset = jobs.offset
        if (Number.isInteger(offset) && offset >= 0 && (query.locate || query.lastPage || offset !== query.offset))
            query = Object.assign({}, query, {offset, locate:false, lastPage:false})
        if (jobs.detail && jobs.detail.key === query.selected) {
            jobs.activity = taskActivity(jobs.detail)
            resetActivity = false
        }
        // A new tick replaces lastWindows before its rows are ready.
        // Resolve Enter and pointer actions against the accepted reply.
        jobs.windowTargets = lastWindows?.targets
        jobs.windowsLimited = !!jobs.windowsLimited || !!lastWindows?.limited
        tasks = jobs
    }
    function endTask(key, force) {
        if (waiting || paused || pausePending || !listing || !key || revision !== sentRevision || query.selected !== key
            || tasks?.detail?.key !== key || !tasks.detail.canEnd || !tasks.detail.visible) return
        edit.stop()
        dispatch("signal", {key, force})
    }
    function togglePause() {
        if (!canPause) return
        if (!paused && waiting && sentOp !== "view") pauseRequested = true
        else paused = !paused
    }
    function saveHistory(enabled) {
        if (!ready || historyChange || paused || pausePending || detailKey !== "network") return
        const network = meters.find(m => m.kind === "network")
        if (typeof network?.recording !== "boolean" || network.historyReadOnly) return
        historyChange = {key:"network", enabled, recordingRevision:network.recordingRevision, ticket:0}
        if (!waiting) applyHistoryChange()
    }
    function currentSetting(request) {
        return !request.expired && !listing && !inspecting && !paused && (!fresh || resumePending)
            && detailKey === request.key && (!request.span || trendSpan === request.span)
    }
    function applyHistoryChange() {
        const request = historyChange
        if (request.enabled !== false && !currentSetting(request)) {
            historyChange = null
            announce("traffic.settingFailed")
            return
        }
        sendSetting(request, {recordHistory:request.enabled, recordingRevision:request.recordingRevision})
    }
    function setTrends(change) {
        if (!ready || paused || pausePending || trendChange || !trends?.available || !trendSpan) return
        trendChange = {key:detailKey, span:trendSpan, revision:trends.revision, change, ticket:0}
        if (!waiting) applyTrendChange()
    }
    function applyTrendChange() {
        const request = trendChange
        if (request.change.recordTrends !== false && !currentSetting(request)) {
            trendChange = null
            announce("trends.failed")
            return
        }
        sendSetting(request, Object.assign({trendRevision:request.revision}, request.change))
    }
    function sendSetting(request, fields) {
        request.ticket = serial + 1
        request.live = !draining && !background && !fresh && currentSetting(request)
        if (request.live) return dispatch("tick", fields)
        // An accepted opt-out still belongs to its original page. Never add
        // windows, process scans or other options from the page now showing.
        const payload = {seq:++serial, op:"tick", detail:request.key}
        if (request.span) payload.trendSpan = request.span
        sendRequest(Object.assign(payload, fields))
    }
    function advanceSettings(seq) {
        if (historyChange?.ticket === seq) historyChange = null
        if (trendChange?.ticket === seq) trendChange = null
        if (!waiting && historyChange?.ticket === 0) applyHistoryChange()
        if (!waiting && trendChange?.ticket === 0) applyTrendChange()
    }
    function updateDevices(next, at) {
        // A slot can be empty for a while, or acquire another card between
        // scans. Keep other resources' samples and pins intact in either case.
        let reset = detailKey.startsWith("gpu:")
        let boundary = false
        for (const item of next) {
            if (item.kind !== "gpu" && item.kind !== "battery") continue
            const previous = meters.find(m => m.key === item.key)
            const replaced = previous?.chip && item.chip && previous.chip !== item.chip
            if (previous && !replaced) {
                item.liveSince = previous.liveSince ?? at
                if (previous.chip && !item.chip) item.chip = previous.chip
                if (item.key === detailKey) reset = false
                if (Number.isFinite(previous.value) && !Number.isFinite(item.value)) boundary = true
            } else {
                item.liveSince = at
                boundary = true
            }
        }
        if (reset) {
            gpuTechnical = false
            showGpuApps = false
            gpuReport = null
            trendSpan = 0
        }
        return boundary
    }
    function record(packet, afterGap = false) {
        afterGap = afterGap || packet.afterGap === true
        const deviceBoundary = updateDevices(packet.meters, packet.at)
        health = packet.health || null
        uptime = packet.uptime
        const resource = packet.trends
        if (!resource?.available || resource.revision !== trends?.revision) trendData = null
        trends = resource || null
        const snapshot = resource?.history
        if (snapshot && snapshot.key === detailKey && snapshot.span === trendSpan) {
            trendData = snapshot
            trendReadAt = Number.isFinite(snapshot.sampledAt) ? snapshot.sampledAt * 1000 : Date.now()
        }
        if (showGpuApps && packet.gpuReport?.key === detailKey) gpuReport = packet.gpuReport
        if (networkAppsEnabled && networkTicket === packet.seq && detailKey === "network")
            networkApps = packet.networkApps || null
        // Compact replies include live totals. Keep the last full calendar for
        // the same local date, even if the user pauses before opening Network.
        const history = packet.meters.find(m => m.kind === "network")?.history
        if (history?.day && !history.days && history.day === networkHistory?.day) {
            history.days = networkHistory.days
            history.months = networkHistory.months
        }
        meters = packet.meters
        const time = Date.now(), start = packet.at - 300
        if (packet.insights && inspecting) {
            // Publish the inventory, uptime and readings together so About
            // can format the hardware table once for the complete sample.
            insights = Object.assign({meters, uptime, afterGap, at:packet.at}, packet.insights)
            if (insights.constraints.length || incidents.length) {
                const active = insights.constraints.map(c => Object.assign({}, c, {at:packet.at, time}))
                const recent = active.concat(incidents.filter(old => old.at >= start && !active.some(
                    c => c.path === old.path && c.resource === old.resource && c.reason === old.reason)))
                // A kill can explain a vanished task. Keep the most recent
                // one visible even when ordinary waits recur every tick.
                const kill = recent.findIndex(entry => entry.reason === "oomKill")
                if (kill > 0) recent.unshift(recent.splice(kill, 1)[0])
                incidents = recent.slice(0, 12)
            }
        }
        // A fast follow-up request updates the page without duplicating a
        // sample. The first reading back on screen must start its own line.
        const data = points
        if (!afterGap && !deviceBoundary && data.length && packet.at - data[data.length - 1].at <= 0.25) return
        const row = {at:packet.at, time, values:{}, leaders:packet.insights?.leaders}
        if (afterGap) row.afterGap = true
        if (trackApps && canTrack && packet.apps) row.apps = packet.apps
        for (const item of meters) {
            row.values[item.key] = item.value
            // Retain both directions even when a different graph is open.
            // No adapter details or process snapshots enter the chart history.
            if (item.kind === "disk" || item.kind === "network") {
                for (const [name, value, unit] of item.facts)
                    if (unit === "B/s") row.values[name] = value
                // A known subtotal belongs in the readout, not the line or
                // peak. A complete direction can still be plotted as usual.
                if (item.partialRates?.length) {
                    if (!row.partialRates) row.partialRates = {}
                    for (const field of item.partialRates) {
                        row.partialRates[field] = row.values[field]
                        row.values[field] = null
                    }
                }
            }
        }
        // Timestamps are monotonic. Drop only the expired prefix and notify
        // bound charts once with the completed array.
        let first = Math.max(0, data.length - 600)
        while (first < data.length && data[first].at < start) ++first
        const next = data.slice(first)
        next.push(row)
        points = next
    }
    function dispatch(op, extra = {}) {
        if (failed || !ready || (paused && op !== "view")) return
        if (background && !paused) return
        if (waiting) {
            if (op !== "view") needsPoll = true
            return
        }
        if (op === "view" && (!listing || !hasSnapshot)) return
        if (op !== "view") {
            tick.stop()
            needsPoll = false
        }
        if (fresh && op === "tick") {
            op = "restart"
            fresh = false
        }
        const payload = Object.assign({seq:++serial, op, insights:inspecting, detail:detailKey}, extra)
        if (gpuTechnical && !trendSpan && detailKey.startsWith("gpu:")) payload.gpuFan = true
        // Keep full history out of the live JSON stream between chart updates.
        if (trendSpan && !listing && !inspecting && (trendChange || !trendData || op === "restart"
                || Math.floor(Date.now() / 60000) !== Math.floor(trendReadAt / 60000)))
            payload.trendSpan = trendSpan
        if (refreshingDrive && op !== "view") {
            payload.refreshStorage = true
            refreshTicket = serial
        }
        if (op !== "view" && op !== "restart" && networkHistory?.day && networkHistory.today && networkHistory.month
                && networkHistory.days && networkHistory.months)
            payload.historyDay = networkHistory.day
        if (listing) {
            const usesWindows = !["services", "startup"].includes(query.mode)
            // Keep local hints for returning from Services while frozen.
            // Neither auxiliary view receives any window data.
            if (op !== "view") lastWindows = query.mode === "startup" ? null : windows(true, taskWindows)
            payload.query = Object.assign({}, query, {windows:usesWindows ? lastWindows?.items || [] : [], frozen:paused})
            if (op === "tick" && followOnRefresh && !query.locate) payload.query.follow = true
            if (query.mode === "startup" && query.search) {
                const term = query.search.trim().toLowerCase()
                payload.query.startupSources = ["xdg", "systemd", "omarchy"].filter(
                    id => strings.t("sources." + id).toLowerCase().includes(term))
            }
        } else if (networkAppsEnabled && detailKey === "network" && !inspecting) {
            payload.networkApps = true
            payload.networkCycle = networkCycle
            payload.windows = windows(false).items
            networkTicket = payload.seq
        } else if (trackApps && canTrack) {
            payload.trackApps = true
            payload.windows = windows(false).items
        } else if (showGpuApps && detailKey.startsWith("gpu:")) {
            payload.gpuApps = true
            payload.windows = windows(false).items
        }
        sentRevision = revision
        sendRequest(payload)
    }
    // Share the existing writer without sending window data, changing the
    // current task query or advancing the frozen graph.
    function checkpoint() {
        if ((!paused && !background) || failed || !ready) return
        checkpointPending = waiting
        if (!waiting) sendRequest({seq:++serial, op:paused ? "checkpoint" : "background"})
    }
    function suspend() {
        // A live request already in flight releases its resources after
        // the reply. There is no need to read or save another sample here.
        if (ready && !failed && !waiting) sendRequest({seq:++serial, op:"suspend"})
    }
    function wake() {
        // EOF lets the old helper finish its writes. A scheduled history
        // check may also be ending just as the workspace comes back.
        if (!parked || background || source.running || idleCheck.busy) return
        parked = false
        source.stdinEnabled = true
        source.running = true
    }
    function sendRequest(payload) {
        sentOp = payload.op
        waiting = true
        deadline.restart()
        source.write(JSON.stringify(payload) + "\n")
    }
    function pollInterval(packet, restarted) {
        // Only a new counter source needs a second reading. Static clocks,
        // missing counters and a changing set of PIDs can leave rates empty.
        const jobs = packet.jobs
        const next = jobs && !jobs.startup ? "tasks" : packet.apps ? "apps"
            : packet.networkApps ? "network:" + networkCycle : "meters"
        const initial = restarted || !rateSource
        const changed = next !== rateSource
        rateSource = next
        if (initial) return page === "overview" ? 350 : 550
        const rows = jobs?.services?.rows ?? jobs?.rows
        if (changed && (packet.apps || packet.networkApps?.warming
                || (rows?.length && !rows.some(row => row.cpu != null)))) return 550
        return intervalMs
    }
    function receive(line) {
        if (failed) return
        deadline.stop()
        waiting = false
        try {
            const packet = JSON.parse(line)
            if (packet.error || packet.seq !== serial) return fault()
            if (packet.afterGap === true) {
                // Invalidate confirmations before publishing even an identical
                // target. Only queued opt-outs may still use the old consent.
                resumePending = true
                if (historyChange?.ticket === 0) historyChange.expired = true
                if (trendChange?.ticket === 0) trendChange.expired = true
            }
            if (packet.effect) announce(packet.effect)
            if (draining) {
                advanceSettings(packet.seq)
                if (!waiting) retire()
                return
            }
            if (sentOp === "suspend" || sentOp === "checkpoint" || sentOp === "background") {
                if (sentOp === "suspend" ? packet.suspended !== true : packet.checkpoint !== true) return fault()
                if (!paused && !background) dispatch("tick")
                else if (checkpointPending) checkpoint()
                else if (paused && listing && revision !== sentRevision && !edit.running) dispatch("view")
                return
            }
            const setting = historyChange?.ticket === packet.seq ? historyChange
                : trendChange?.ticket === packet.seq ? trendChange : null
            if (setting && (!setting.live || !currentSetting(setting))) {
                // A settings-only reply cannot replace the current page's
                // readings. Carry any gap forward to its next live sample.
                if (packet.afterGap === true) fresh = true
                advanceSettings(packet.seq)
                if (!waiting) {
                    if (background) suspend()
                    else dispatch("tick")
                }
                return
            }
            const poll = sentOp !== "view"
            const restarted = sentOp === "restart" || packet.afterGap === true
            if (poll && !paused && !fresh) record(packet, restarted && resumePending)
            if (refreshingDrive && refreshTicket === packet.seq) refreshingDrive = null
            if (packet.jobs && listing && !fresh)
                publishTasks(packet.jobs, poll ? packet.at : undefined, restarted)
            if (resumePending && !fresh && (!listing || (packet.jobs && revision === sentRevision)))
                resumePending = false
            advanceSettings(packet.seq)
            if (pauseRequested) {
                pauseRequested = false
                paused = true
            }
            replyProcessed(packet.effect || "")
            // An explicit action may already have started the next request.
            if (waiting) return
            if ((paused || background) && checkpointPending) checkpoint()
            else if (background && !paused) suspend()
            else if ((needsPoll || fresh) && !paused) dispatch("tick")
            else {
                if (poll && !paused) {
                    tick.interval = pollInterval(packet, restarted)
                    tick.restart()
                }
                if (listing && revision !== sentRevision && !edit.running) dispatch("view")
            }
        } catch (_) { fault() }
    }
    function fault() {
        if (draining) deferredNotice("failure")
        parked = false
        failed = true
        networkAppsEnabled = false
        trendChange = trends = trendData = null
        trendSpan = 0
        refreshingDrive = null
        historyChange = null
        pauseRequested = resumePending = false
        trackApps = false
        showGpuApps = false
        ready = waiting = false
        tick.stop()
        deadline.stop()
        source.running = false
        source.stdinEnabled = true
        draining = false
    }
    function retire() {
        // Freeze the closing page immediately. Keep just the request deadline
        // and the existing writer until it replies to the user's last change.
        ready = false
        parked = false
        tick.stop()
        edit.stop()
        clearNotice.stop()
        if (waiting && (historyChange || trendChange)) {
            draining = true
            return
        }
        deadline.stop()
        source.stdinEnabled = false
        draining = false
    }
    function retry() {
        if (!failed || source.running) return
        failed = paused = hasSnapshot = fresh = false
        rateSource = ""
        points = []
        meters = []
        health = null
        tasks = null
        insights = null
        incidents = []
        deadline.restart()
        source.running = true
    }
    // Wait for the page bindings to settle. A session-owned timer is
    // cancelled if the panel closes in the same event as a page change.
    onModeChanged: if (ready) modeUpdate.restart()
    Timer { id: modeUpdate; interval: 0; onTriggered: model.updateMode() }
    function updateMode() {
        if (!ready) return
        pauseRequested = false
        if (query.pss) query = Object.assign({}, query, {pss:""})
        revision++
        hasSnapshot = false
        tasks = null
        insights = null
        lastWindows = null
        if (listing) Hyprland.refreshToplevels()
        if (paused) paused = false
        else dispatch("tick")
    }
    onPausedChanged: {
        tick.stop()
        checkpointPending = false
        if (paused) checkpoint()
        else if (ready) resume()
    }
    onBackgroundChanged: {
        if (paused || pauseRequested || failed) return
        checkpointPending = false
        if (background) {
            if (parked) deadline.stop()
            tick.stop()
            edit.stop()
            needsPoll = hasSnapshot = false
            // Ignore replies already in flight, including an earlier restart
            // if the workspace switched away again before its reply arrived.
            resumePending = fresh = true
            suspend()
        } else if (parked) {
            deadline.restart()
            wake()
        } else if (ready) {
            if (watchesWindows) Hyprland.refreshToplevels()
            resume()
        }
    }
    function resume() {
        fresh = true
        // A workspace switch keeps recent observations. Explicit Resume
        // starts over, as the user may have been inspecting a frozen view.
        if (!resumePending) {
            // The pause checkpoint yielded the history writer. Wait for the
            // restart reply to tell us which view can change recording.
            resumePending = true
            points = []
            incidents = []
            insights = null
            gpuReport = null
        }
        // Keep the last report and its layout until the replacement arrives.
        // Per-app network rates always need a fresh connection baseline.
        networkApps = null
        dispatch("tick")
    }
    onIntervalMsChanged: if (tick.running) {
        tick.interval = intervalMs
        tick.restart()
    }

    // Fast workspace changes keep the helper warm. After a minute away,
    // process exit releases Python and driver memory. A manual pause keeps
    // its frozen task snapshot available for sorting and searching.
    Timer {
        id: releaseIdle
        interval: 60000
        running: model.background && model.ready && !model.paused && !model.waiting
            && !model.pauseRequested && !model.historyChange && !model.trendChange && !model.driveJob.active
        onTriggered: {
            model.parked = true
            model.ready = false
            source.stdinEnabled = false
        }
    }
    CheckpointTimer {
        enabled: (model.ready || model.parked) && (model.paused || model.background) && !model.failed
        onDue: {
            if (model.parked) idleCheck.request()
            else model.checkpoint()
        }
    }
    Timer { id: tick; onTriggered: model.scheduledPoll() }
    Timer { id: edit; onTriggered: model.flushQuery() }
    Timer { id: deadline; interval: 6000; onTriggered: model.fault() }
    Timer { id: clearNotice; interval: 7500; onTriggered: model.notice = "" }
    readonly property string helperPath: decodeURIComponent(Qt.resolvedUrl("../monitor.py").toString().slice(7))
    ExitDeadline { target: source; active: model.parked; foreground: !model.background }
    CheckpointJob {
        id: idleCheck
        eligible: model.parked && model.background
        blocked: source.running
        onBusyChanged: if (!busy && model.parked) Qt.callLater(model.wake)
    }
    Process {
        id: source
        command: ["/usr/bin/python3", "-IBS", model.helperPath, "--bar"]
        stdinEnabled: true
        onStarted: {
            if (!stdinEnabled) return
            model.ready = true
            if (model.background) return model.suspend()
            if (model.listing) Hyprland.refreshToplevels()
            if (model.resumePending) model.resume()
            else model.dispatch("tick")
        }
        onRunningChanged: {
            if (running) return
            if (model.parked) Qt.callLater(model.wake)
            else if (stdinEnabled && !model.failed) model.fault()
        }
        stdout: SplitParser { onRead: line => { if (model.ready || model.draining) model.receive(line) } }
    }
    Component.onCompleted: {
        deadline.start()
        source.running = true
    }
}
