'use strict'
const $ = id => document.getElementById(id)
const token = document.querySelector('meta[name=relay-key]').content
const tab = crypto.randomUUID()
let state, requestNumber = 0, intent = 0, chosen, editing, noticeTimer
let context, gain, source, previewPad, changingVolume = false, volumeTimer
const pads = [], busy = new Set()

function message(text, error = false) {
  clearTimeout(noticeTimer)
  $('notice').textContent = text
  $('notice').classList.toggle('error', error)
  noticeTimer = setTimeout(() => { $('notice').textContent = '' }, error ? 9000 : 4000)
}

async function api(route, body, number) {
  const headers = {'X-Relay': token}
  const options = {headers, cache: 'no-store'}
  if (number) headers['X-Intent'] = tab + '.' + number
  if (body !== undefined) {
    options.method = 'POST'
    if (body instanceof File) options.body = body
    else {
      headers['Content-Type'] = 'application/json'
      options.body = JSON.stringify(body)
    }
  }
  const res = await fetch('/api/' + route, options)
  if (!res.ok) {
    const info = await res.json().catch(() => ({}))
    throw Error(info.error || (res.status === 403 ? 'Reload the controller to reconnect.' : 'Request failed.'))
  }
  if (res.headers.get('content-type') === 'audio/wav') return res.arrayBuffer()
  if (res.headers.get('content-type') === 'application/zip') return res.blob()
  return res.json()
}

function slider(input, output, unit) {
  const value = Number(input.value), min = Number(input.min || 0), max = Number(input.max || 100)
  input.style.setProperty('--fill', (value - min) * 100 / (max - min) + '%')
  output.textContent = value + unit
}

function drawPads() {
  if (!state) return
  pads.forEach(({box, trigger, key, title, actions, preview, more}, i) => {
    const pad = state.pads[i]
    const occupied = !!pad
    box.classList.toggle('filled', occupied)
    box.classList.toggle('cached', occupied && state.cached.includes(pad.id))
    box.classList.toggle('playing', previewPad === i+1 || (occupied && state.playing === pad.id))
    box.classList.toggle('busy', busy.has(i+1))
    key.textContent = i+1
    title.textContent = busy.has(i+1) ? 'Importing…' : pad?.name || 'Add sound'
    trigger.setAttribute('aria-label', (i+1) + '. ' + (occupied ? 'Play ' + pad.name : 'Add sound'))
    trigger.title = occupied ? pad.name : 'Choose or drop MP3, WAV, AIFF or M4A'
    trigger.querySelector('svg').style.display = occupied || busy.has(i+1) ? 'none' : ''
    actions.hidden = !occupied
    preview.setAttribute('aria-label', 'Preview pad ' + (i+1) + ' locally')
    more.setAttribute('aria-label', 'Edit pad ' + (i+1))
  })
}

async function sync() {
  const id = ++requestNumber
  try {
    const next = await api('state')
    if (id !== requestNumber) return
    if (state?.code && !next.code && next.reason) message(next.reason)
    if (JSON.stringify(next) === JSON.stringify(state)) return
    state = next
    $('state').textContent = state.state
    $('state').dataset.state = state.state
    const destination = localMode() ? 'Playback is local until a receiver connects' : 'Play on the receiver'
    $('file').title = $('speak').title = $('state').title = destination
    $('export').hidden = !!state.code
    $('end').hidden = !state.code
    $('session').hidden = !state.code
    if (state.code) {
      const until = new Date(state.expires * 1000).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})
      const detail = state.limit ? 'Receiver limit ' + state.limit + '%' : 'AirDrop RELAY Receiver.zip'
      $('session').textContent = detail + ' · Match code ' + state.code + ' · Ends ' + until
    }
    const ids = new Set(state.pads.filter(Boolean).map(p => p.id))
    $('cached').textContent = state.cached.length + ' / ' + ids.size + ' cached'
    if (!changingVolume) {
      $('volume').value = state.volume
      slider($('volume'), $('percent'), '%')
    }
    drawPads()
  } catch (e) {
    if (id !== requestNumber) return
    state = undefined
    $('state').textContent = 'Controller offline'
    $('state').dataset.state = 'Offline'
    message(e.message, true)
  }
}

function stopLocal() {
  if (source) { source.onended = null; source.stop(); source.disconnect() }
  source = previewPad = null
  drawPads()
}

function localMode() {
  return state?.state === 'Disconnected' || state?.state === 'Waiting for approval'
}

async function perform(route, data, local, pad) {
  const number = ++intent
  stopLocal()
  try {
    if (local) {
      if (!context) {
        context = new AudioContext()
        gain = context.createGain()
        gain.connect(context.destination)
      }
      if (context.state === 'suspended') context.resume()
    }
    if (route.startsWith('file') || route === 'speech') message('Preparing audio…')
    const result = await api(route, data, number)
    if (number !== intent) return
    if (local) {
      const buffer = await context.decodeAudioData(result)
      if (number !== intent) return
      source = context.createBufferSource()
      source.buffer = buffer
      source.connect(gain)
      gain.gain.value = $('volume').value / 100
      previewPad = pad
      source.onended = () => { source = previewPad = null; drawPads() }
      source.start()
      drawPads()
      message('Playing locally on this Mac')
    } else if (route !== 'stop') message('Sent to receiver')
    else message('Stopped')
    await sync()
  } catch (e) {
    if (number === intent) message(e.message, true)
  }
}

function stop() {
  $('stop').classList.add('pressed')
  setTimeout(() => $('stop').classList.remove('pressed'), 150)
  perform('stop', {}, false)
}

function play(pad, preview = false) {
  if (!state || busy.has(pad)) return
  if (!state.pads[pad-1]) return choose(pad)
  const local = preview || localMode()
  perform('play', {pad, local}, local, local ? pad : undefined)
}

function speak(preview) {
  const text = $('phrase').value.trim()
  if (!text) { $('phrase').focus(); return message('Enter text to speak.', true) }
  const local = preview || localMode()
  perform('speech', {text, voice: $('voice').value, rate: +$('speed').value, local}, local)
}

function choose(pad) {
  chosen = pad
  $('picker').value = ''
  $('picker').click()
}

async function importFile(file, pad) {
  if (!file) return
  if (!/\.(mp3|aiff?|wav|m4a)$/i.test(file.name) || file.size > 24 * 1024 * 1024)
    return message('Choose an MP3, WAV, AIFF or M4A up to 24 MiB.', true)
  const query = new URLSearchParams({name: file.name})
  if (!pad) {
    const local = localMode()
    query.set('local', local ? 1 : 0)
    return perform('file?' + query, file, local)
  }
  if (busy.has(pad)) return
  query.set('pad', pad)
  busy.add(pad)
  drawPads()
  try {
    await api('import?' + query, file)
    await sync()
    message('Added ' + file.name + ' to pad ' + pad)
  } catch (e) { message(e.message, true) }
  finally { busy.delete(pad); drawPads() }
}

function edit(n) {
  editing = n
  $('name').value = state.pads[n-1].name
  $('edit-title').textContent = 'Edit pad ' + n
  $('edit').showModal()
  $('name').select()
}

async function change(action) {
  const name = $('name').value.trim()
  if (action === 'rename' && !name) return $('name').focus()
  $('edit').close()
  if (previewPad === editing) stopLocal()
  try { await api(action, {pad: editing, name}); await sync() }
  catch (e) { message(e.message, true) }
}

function createPad(n) {
  const box = document.createElement('div')
  box.className = 'pad'
  box.innerHTML = '<button class="trigger"><kbd></kbd><svg><use href="#plus"/></svg><span>Add sound</span></button>' +
    '<div hidden class="actions"><button title="Preview on this Mac"><svg><use href="#headphones"/></svg></button>' +
    '<button title="Rename, replace or remove"><svg><use href="#more"/></svg></button></div>'
  const [trigger, preview, more] = box.querySelectorAll('button')
  const actions = box.querySelector('.actions'), key = box.querySelector('kbd'), title = box.querySelector('span')
  trigger.setAttribute('aria-keyshortcuts', n)
  key.textContent = n
  trigger.onclick = () => play(n)
  preview.onclick = () => play(n, true)
  more.onclick = () => edit(n)
  box.ondragover = e => { e.preventDefault(); box.classList.add('over') }
  box.ondragleave = e => { if (!box.contains(e.relatedTarget)) box.classList.remove('over') }
  box.ondrop = e => {
    e.preventDefault()
    box.classList.remove('over')
    importFile(e.dataTransfer.files[0], n)
  }
  pads.push({box, trigger, key, title, actions, preview, more})
  $('pads').append(box)
}

for (let i = 1; i <= 9; i++) createPad(i)
document.addEventListener('dragover', e => e.preventDefault())
document.addEventListener('drop', e => e.preventDefault())
document.addEventListener('keydown', e => {
  if (e.metaKey || e.altKey || e.ctrlKey || e.isComposing) return
  if (e.key === 'Escape') {
    if (!e.repeat) stop()
    return
  }
  if ($('edit').open || e.target.matches('input[type=text],textarea,select,[contenteditable]')) return
  if (e.code === 'Space' || e.key === ' ') {
    e.preventDefault()
    if (!e.repeat) stop()
  } else if (/^[1-9]$/.test(e.key) && !e.repeat && state?.pads[+e.key-1]) {
    e.preventDefault()
    play(+e.key)
  }
})

$('picker').onchange = e => importFile(e.target.files[0], chosen)
$('file').onclick = () => choose(null)
$('cancel').onclick = () => $('edit').close()
$('save').onclick = () => change('rename')
$('remove').onclick = () => change('remove')
$('replace').onclick = () => { $('edit').close(); choose(editing) }
$('name').onkeydown = e => { if (e.key === 'Enter') change('rename') }
$('preview').onclick = () => speak(true)
$('speak').onclick = () => speak(false)
$('stop').onclick = stop
$('speed').oninput = () => slider($('speed'), $('wpm'), ' wpm')
$('speed').oninput()
$('volume').oninput = () => {
  changingVolume = true
  slider($('volume'), $('percent'), '%')
  if (gain) gain.gain.value = $('volume').value / 100
  clearTimeout(volumeTimer)
  volumeTimer = setTimeout(async () => {
    const volume = +$('volume').value
    try { await api('volume', {volume}) } catch (e) { message(e.message, true) }
    finally { if (volume === +$('volume').value) changingVolume = false }
  }, 60)
}

$('export').onclick = async () => {
  $('export').disabled = true
  message('Building and checking the receiver…')
  try {
    const blob = await api('export', {})
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = 'RELAY Receiver.zip'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 30000)
    message('Receiver exported. A copy is also in the dist folder.')
  } catch (e) { message(e.message, true) }
  finally { $('export').disabled = false; await sync() }
}
$('end').onclick = async () => {
  ++intent
  stopLocal()
  try { await api('end', {}); await sync() }
  catch (e) { message(e.message, true) }
}
api('voices').then(voices => {
  for (const voice of voices) $('voice').add(new Option(voice, voice))
}).catch(e => message(e.message, true))

sync()
setInterval(sync, 900)
