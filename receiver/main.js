// Compiled as a stay-open JXA applet. Network input can only select verified PCM.
ObjC.import('Cocoa')
ObjC.import('AVFoundation')
ObjC.bindFunction('CC_SHA256', ['void *', ['void *', 'unsigned int', 'void *']])

const config = /*SESSION*/null
const limits = [10, 25, 50, 75, 100]
const maxWave = 5292044
const hex = /^[0-9a-f]{64}$/
const client = ObjC.unwrap($.NSUUID.UUID.UUIDString).replace(/-/g, '')
let item, menu, statusLine, cacheLine, pauseItem, disconnectItem, handler, timer
let live = false, paused = false, limit = 25, connected = false
let cache = Object.create(null), ids = [], player = null, pending = null
let command = null, download = null, version = -1, seq = -1, ack = -1, serial = 0
let volume = 0, lastGood = 0, retryAt = 0, refresh = false

function validConfig(c) {
    if (!c || !/^https:\/\/(?:10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|127\.0\.0\.1:)/.test(c.url)
        || !/^https:\/\/\d{1,3}(?:\.\d{1,3}){3}:\d{1,5}$/.test(c.url)
        || !/^sha256\/\/[A-Za-z0-9+/]{43}=$/.test(c.pin) || !hex.test(c.token)
        || !/^[0-9A-F]{6}$/.test(c.code) || !Number.isSafeInteger(c.expires)) return false
    return c.expires * 1000 > Date.now()
}

function approve() {
    const alert = $.NSAlert.alloc.init
    alert.messageText = 'Allow audio from this Mac?'
    alert.informativeText = 'Controller: ' + config.url.slice(8) + '\nSession code: ' + config.code +
        '\nExpires: ' + new Date(config.expires * 1000).toLocaleString() +
        '\n\nConfirm the code with the sender. They can play clips and speech until you disconnect. ' +
        'Use RELAY in the menu bar to pause or quit. Your Mac’s system volume stays unchanged.\n\nMaximum playback volume'
    const list = $.NSPopUpButton.alloc.initWithFramePullsDown($.NSMakeRect(0, 0, 240, 28), false)
    limits.forEach(n => list.addItemWithTitle(n + '%'))
    list.selectItemAtIndex(1)
    alert.accessoryView = list
    alert.addButtonWithTitle('Decline')
    alert.addButtonWithTitle('Allow session')
    $.NSApplication.sharedApplication.activateIgnoringOtherApps(true)
    // JXA bridges the 64-bit NSModalResponse as a decimal string on Sequoia.
    if (Number(alert.runModal) !== 1001) return false
    limit = limits[list.indexOfSelectedItem]
    return limits.includes(limit) && validConfig(config)
}

// Each response is written into an unlinked file descriptor. No partial files
// survive a crash. Keep credentials on stdin, never in argv or a URL.
function request(path, body, max, timeout) {
    const fm = $.NSFileManager.defaultManager
    const tmp = ObjC.unwrap($.NSTemporaryDirectory()) + ObjC.unwrap($.NSUUID.UUID.UUIDString)
    if (!fm.createFileAtPathContentsAttributes(tmp, $.NSData.data, $({NSFilePosixPermissions: 384})))
        throw Error('Cannot open temporary storage')
    const out = $.NSFileHandle.fileHandleForUpdatingAtPath(tmp)
    if (!fm.removeItemAtPathError(tmp, null)) throw Error('Cannot secure temporary storage')
    const task = $.NSTask.alloc.init
    const pipe = $.NSPipe.pipe
    body.token = config.token
    body.client = client
    task.launchPath = '/usr/bin/curl'
    task.arguments = ['-q', '--silent', '--fail', '--proto', '=https', '--noproxy', '*',
        '--tlsv1.2', '--insecure', '--pinnedpubkey', config.pin,
        '--connect-timeout', '3', '--max-time', String(timeout), '--max-filesize', String(max),
        '--header', 'Content-Type: application/json', '--data-binary', '@-', config.url + path]
    task.standardOutput = out
    task.standardError = $.NSFileHandle.fileHandleWithNullDevice
    task.standardInput = pipe
    task.launch
    pipe.fileHandleForWriting.writeData($(JSON.stringify(body)).dataUsingEncoding(4))
    pipe.fileHandleForWriting.closeFile
    return {task, out, max}
}

function cancel(job) {
    if (!job) return
    if (job.task.running) job.task.terminate
    job.out.closeFile
}

function result(job) {
    const code = job.task.terminationStatus
    try {
        if (code === 90) throw Error('TLS key mismatch')
        // A direct clip may be revoked by Stop while its request is in flight.
        if (code === 22 && job.key) return null
        if (code === 22) throw Error('Session refused or ended')
        if (code === 63 || job.out.offsetInFile > job.max) throw Error('Transfer too large')
        if (code !== 0) return null
        job.out.seekToFileOffset(0)
        return job.out.readDataOfLength(job.max)
    } finally {
        job.out.closeFile
    }
}

function bytes(data) {
    const encoded = ObjC.unwrap(data.base64EncodedStringWithOptions(0))
    const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
    let bits = 0, v = 0, a = []
    for (const ch of encoded) {
        if (ch === '=') break
        v = (v << 6) | alphabet.indexOf(ch)
        bits += 6
        if (bits >= 8) { bits -= 8; a.push((v >> bits) & 255) }
    }
    return a
}

function validateWave(data, key) {
    const size = data.length
    if (size <= 44 || size > maxWave || size % 2) throw Error('Invalid clip length')
    const hash = $.NSMutableData.dataWithLength(32)
    $.CC_SHA256(data.bytes, size, hash.mutableBytes)
    if (bytes(hash).map(x => ('0' + x.toString(16)).slice(-2)).join('') !== key)
        throw Error('Audio hash mismatch')
    const header = bytes(data.subdataWithRange($.NSMakeRange(0, 44)))
    const tag = pos => String.fromCharCode.apply(null, header.slice(pos, pos + 4))
    const u32 = pos => header[pos] + (header[pos+1] << 8) + (header[pos+2] << 16) + (header[pos+3] << 24)
    if (tag(0) !== 'RIFF' || u32(4) !== size - 8 || tag(8) !== 'WAVE' ||
        tag(12) !== 'fmt ' || u32(16) !== 16 || u32(20) !== 65537 || u32(24) !== 44100 ||
        u32(28) !== 88200 || u32(32) !== 1048578 || tag(36) !== 'data' || u32(40) !== size - 44)
        throw Error('Unsupported audio format')
}

function stopAudio() {
    pending = null
    if (player) { player.pause; player.currentTime = 0 }
    player = null
}

function updateVolume() {
    if (player) player.volume = Math.min(limit, volume) / 100
}

function startAudio() {
    if (paused || !pending || !cache[pending]) return
    player = cache[pending]
    if (player.currentTime > 0) player.currentTime = 0
    updateVolume()
    if (!player.play) throw Error('Cannot play audio')
    pending = null
    ack = seq
    refresh = true
}

function discard(key) {
    cache[key].stop
    delete cache[key]
}

function applyMessage(msg) {
    if (!msg || !Number.isSafeInteger(msg.version) || msg.version < version ||
        !Number.isSafeInteger(msg.seq) || msg.seq < seq || !Number.isInteger(msg.volume) ||
        msg.volume < 0 || msg.volume > 100 || !Array.isArray(msg.ids) || msg.ids.length > 10 ||
        !msg.ids.every(k => typeof k === 'string' && hex.test(k)) ||
        !(msg.op === 'stop' && msg.id === null || msg.op === 'play' &&
          typeof msg.id === 'string' && msg.ids.includes(msg.id))) throw Error('Invalid audio command')
    version = msg.version
    ids = msg.ids
    volume = msg.volume
    if (seq !== msg.seq) {
        stopAudio()
        seq = msg.seq
        if (!paused && msg.op === 'play') pending = msg.id
        else ack = seq
    }
    updateVolume()
    for (const k of Object.keys(cache)) if (!ids.includes(k)) discard(k)
    if (download && (!ids.includes(download.key) || (pending && !cache[pending] && pending !== download.key))) {
        cancel(download)
        download = null
    }
}

function poll() {
    command = request('/poll', {serial: ++serial, version, ack, paused, limit,
        playing: !!player, cached: Object.keys(cache)}, 4096, 7)
    refresh = false
}

function tick() {
    if (!live) return
    const now = Date.now()
    if (now >= config.expires * 1000) return end('Session expired', true)
    if (now - lastGood > 14000) return end('Connection lost', true)
    if (player && !player.playing) { player = null; refresh = true }
    if (command && !command.task.running) {
        const job = command
        command = null
        const data = result(job)
        if (data) {
            const msg = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(data, 4)))
            applyMessage(msg)
            connected = true
            lastGood = now
        } else {
            stopAudio()
            connected = false
            retryAt = now + 500
        }
        showState()
    }
    if (download && !download.task.running) {
        const job = download
        download = null
        const data = result(job)
        if (data) {
            validateWave(data, job.key)
            const prepared = $.AVAudioPlayer.alloc.initWithDataError(data, null)
            if (!prepared.prepareToPlay) throw Error('Cannot prepare clip')
            cache[job.key] = prepared
            refresh = true
            showState()
        } else {
            version = -1
            refresh = true
            retryAt = now + 250
        }
    }
    if (now < retryAt) return
    if (!paused && connected) {
        startAudio()
        const key = pending || ids.find(k => !cache[k])
        if (key && !download) {
            download = request('/clip', {id: key}, maxWave, 12)
            download.key = key
        }
    }
    if (refresh && command) { cancel(command); command = null }
    if (!command) poll()
}

function showState(message) {
    let state = message || (paused ? 'Paused' : connected ? 'Connected' : 'Connecting…')
    item.button.title = !live ? 'RELAY ×' : paused ? 'RELAY Ⅱ' : connected ? 'RELAY ●' : 'RELAY …'
    statusLine.title = state
    cacheLine.title = Object.keys(cache).length + ' cached · ' + limit + '% maximum'
    pauseItem.title = paused ? 'Resume' : 'Pause'
    pauseItem.enabled = live
    disconnectItem.enabled = live
}

function toggle() {
    if (!live) return
    paused = !paused
    stopAudio()
    cancel(command); command = null
    cancel(download); download = null
    version = -1
    connected = false
    showState()
    safeTick()
}

function end(message, notify) {
    if (!live) return
    live = false
    if (timer) timer.invalidate
    stopAudio()
    for (const key of Object.keys(cache)) discard(key)
    ids = []
    cancel(download); download = null
    cancel(command); command = null
    showState(message)
    if (notify) {
        try { request('/bye', {}, 1024, 2).out.closeFile } catch (_) {}
    }
}

let ticking = false
function safeTick() {
    // Cocoa may service its run loop again while NSTask is launching.
    if (ticking || !live) return
    ticking = true
    try { tick() }
    catch (e) { end(e.message || 'Connection failed', true) }
    finally { ticking = false }
}

function quitApp() {
    end('Disconnected', true)
    $.NSApplication.sharedApplication.terminate(null)
}

ObjC.registerSubclass({name: 'RelayMenuHandler', methods: {
    'heartbeat:': {types: ['void', ['id']], implementation: safeTick},
    'toggleAudio:': {types: ['void', ['id']], implementation: toggle},
    'leaveSession:': {types: ['void', ['id']], implementation: () => end('Disconnected', true)},
    'closeReceiver:': {types: ['void', ['id']], implementation: quitApp}
}})

function entry(title, action) {
    const line = $.NSMenuItem.alloc.initWithTitleActionKeyEquivalent(title, action || null, '')
    if (action) line.target = handler
    line.enabled = !!action
    menu.addItem(line)
    return line
}

function run() {
    if (!validConfig(config)) {
        const alert = $.NSAlert.alloc.init
        alert.messageText = 'This RELAY invitation has expired or is invalid.'
        alert.informativeText = 'Ask the sender for a new export.'
        alert.runModal
        return quitApp()
    }
    if (!approve()) return quitApp()
    handler = $.RelayMenuHandler.alloc.init
    item = $.NSStatusBar.systemStatusBar.statusItemWithLength(-1)
    menu = $.NSMenu.alloc.initWithTitle('RELAY')
    menu.autoenablesItems = false
    statusLine = entry('Connecting…')
    entry(config.url.slice(8) + ' · ' + config.code)
    entry('Until ' + new Date(config.expires * 1000).toLocaleTimeString())
    cacheLine = entry('Cache')
    menu.addItem($.NSMenuItem.separatorItem)
    pauseItem = entry('Pause', 'toggleAudio:')
    disconnectItem = entry('Disconnect', 'leaveSession:')
    entry('Quit RELAY', 'closeReceiver:')
    item.menu = menu
    live = true
    lastGood = Date.now()
    showState()
    safeTick()
    if (!live) return
    // Common modes keep Stop responsive even while the menu is tracking.
    timer = $.NSTimer.timerWithTimeIntervalTargetSelectorUserInfoRepeats(0.012, handler, 'heartbeat:', null, true)
    $.NSRunLoop.mainRunLoop.addTimerForMode(timer, $.NSRunLoopCommonModes)
}

function idle() { return 30 }
