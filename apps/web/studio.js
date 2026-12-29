'use strict'
const $ = (id) => document.getElementById(id),
  canvas = document.querySelector('canvas'),
  ctx = canvas.getContext('2d')
const glyphs = {
  focus: 'M3 10V4h6m6 0h6v6M3 14v6h6m6 0h6v-6M8 8h8v8H8z',
  file: 'M6 3h8l5 5v13H6z M14 3v6h5 M9 13h7M9 17h4',
  plus: 'M5 12h14 M12 5v14',
  minus: 'M5 12h14',
  refresh: 'M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5M4 14a8 8 0 0 0 14 4l3-3m0 5v-5h-5',
  settings:
    'M10 3h4l.6 2.4 2.3 1.3 2.4-.7 2 3.5-1.8 1.7v2.5l1.8 1.6-2 3.5-2.4-.8-2.3 1.3L14 22h-4l-.6-2.7L7.1 18l-2.4.8-2-3.5 1.8-1.6v-2.5L2.7 9.5l2-3.5 2.4.7 2.3-1.3z M15.3 12.4a3.3 3.3 0 1 1-6.6 0 3.3 3.3 0 1 1 6.6 0',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  upload: 'M12 16V3M6 9l6-6 6 6M4 15v5h16v-5',
  folder: 'M3 7V5h7l2 2h8v3M3 7v12h16l3-9H6l-3 9',
  layers: 'M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5',
  eye: 'M2 12Q12-3 22 12 12 27 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  off: 'M3 3l18 18M9 5.5Q16 3 22 12l-3 4M6 7l-4 5q6 9 14 6',
  history: 'M3 4v5h5M3 9a9 9 0 1 1 .5 7M12 7v6l4 2',
  undo: 'M9 5 3 11l6 6M4 11h10q7 0 7 8',
  redo: 'M15 5l6 6-6 6m5-6H10q-7 0-7 8',
  select: 'M4 3l16 9-7 1.5L9 20z',
  pan: 'M7 11V6a1.6 1.6 0 0 1 3.2 0v4-6a1.6 1.6 0 0 1 3.2 0v6-5a1.6 1.6 0 0 1 3.2 0v6-3a1.6 1.6 0 0 1 3.2 0v7a7 7 0 0 1-12 5l-5-7a1.8 1.8 0 0 1 2.8-2.1L7 13z',
  line: 'M3 17h4v4H3zM17 3h4v4h-4zM7 17 17 7',
  rect: 'M3 5h18v14H3z',
  circle: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 12h.1',
  measure: 'M2 16 16 2l6 6L8 22z M6 12l3 3m0-6 2 2m1-5 3 3',
  scale: 'M4 5v14M20 5v14M4 12h16M8 8l-4 4 4 4m8-8 4 4-4 4',
  copy: 'M8 8h13v13H8zM16 5V3H3v13h2',
  rotate: 'M4 4v6h6M4 10a8 8 0 1 1 1 7',
  trash: 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
  grid: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  fit: 'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',
  snap: 'M3 12h5m8 0h5M12 3v5m0 8v5M5 5h14v14H5z',
  spark: 'M10 3q1 9 9 10-8 1-9 9-1-8-9-9Q9 12 10 3zM19 2v6m-3-3h6',
  up: 'M6 15l6-6 6 6',
  chip: 'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  send: 'M21 3 3 10l8 3 3 8zM11 13 21 3',
  sliders:
    'M4 8h9m4 0h3M4 16h4m4 0h8M17 8a2 2 0 1 1-4 0 2 2 0 1 1 4 0M12 16a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  check: 'M12 2 4 5v7q0 6 8 10 8-4 8-10V5zM8 12l3 3 5-6',
  draft: 'M12 5 4 21m8-16 8 16M4 12q8 10 16 0M12 2v3',
}
function icon(key, el = document.createElement('i')) {
  el.setAttribute('aria-hidden', 'true')
  el.innerHTML = '<svg viewBox="0 0 24 24"><path d="' + glyphs[key] + '"/></svg>'
  return el
}
document.querySelectorAll('[data-icon]').forEach((el) => icon(el.dataset.icon, el))
const layerColors = {
  桥面: '#213857',
  拱轴: '#00796f',
  标注: '#205fc4',
  中心线: '#0d8191',
  说明: '#965314',
  投影示意: '#667a97',
  图名: '#124753',
  栏杆: '#3858a2',
  支承: '#405376',
  墩身: '#0c7198',
  盖梁: '#56539d',
  承台: '#147968',
  桩基: '#a15a18',
  上部结构: '#2a5184',
  支座: '#7c4aa6',
  轮廓: '#1f304a',
  辅助: '#708096',
  草绘: '#007890',
}
function layerColor(layer) {
  const palette = ['#304d84', '#156680', '#1a715f', '#714da0', '#995729', '#3c557c']
  let n = 0
  for (const ch of layer) n = (n * 31 + ch.charCodeAt(0)) % palette.length
  return Object.hasOwn(layerColors, layer) ? layerColors[layer] : palette[n]
}
function layerList() {
  const counts = new Map()
  for (const item of [...design.items, ...row.check.guides])
    counts.set(item.layer, (counts.get(item.layer) || 0) + 1)
  $('layerCount').textContent = counts.size
  $('layers').replaceChildren()
  for (const [name, count] of counts) {
    const label = document.createElement('label'),
      box = document.createElement('input'),
      dot = document.createElement('span'),
      title = document.createElement('span'),
      n = document.createElement('small')
    box.type = 'checkbox'
    box.checked = !hidden.has(name)
    box.setAttribute('aria-label', name)
    dot.className = 'swatch'
    dot.style.backgroundColor = layerColor(name)
    title.className = 'layerName'
    title.textContent = name
    n.textContent = count
    label.append(box, dot, title, n, icon('eye'))
    $('layers').append(label)
    box.onchange = () => {
      showModel()
      box.checked ? hidden.delete(name) : hidden.add(name)
      selected.clear()
      syncLayers()
      paint()
    }
  }
  syncLayers()
}
function syncLayers() {
  for (const label of $('layers').children) {
    const show = !hidden.has(label.querySelector('.layerName').textContent)
    label.querySelector('input').checked = show
    label.classList.toggle('off', !show)
    icon(show ? 'eye' : 'off', label.querySelector('i'))
  }
  let toggle = $('toggleLayers')
  toggle.disabled = !$('layers').childElementCount
  toggle.title = hidden.size ? '全部显示' : '全部隐藏'
  toggle.setAttribute('aria-label', toggle.title)
  icon(hidden.size ? 'off' : 'eye', toggle.querySelector('i'))
}
$('toggleLayers').onclick = () => {
  showModel()
  if (hidden.size) hidden.clear()
  else for (const title of $('layers').querySelectorAll('.layerName')) hidden.add(title.textContent)
  selected.clear()
  syncLayers()
  paint()
}
function report(check) {
  $('stats').replaceChildren()
  for (const [key, value] of Object.entries(check.stats)) {
    let line = document.createElement('div'),
      n = document.createElement('b')
    line.className = 'row'
    n.textContent = value
    line.append(key, n)
    $('stats').append(line)
  }
  $('issues').textContent = check.issues.join('\n')
  $('notice').hidden = !check.entities || !check.issues.length
  $('reportTab').title = check.issues.length ? check.issues.join('\n') : '查看校核结果'
}
function switchPane(showReport) {
  $('parametersPane').hidden = showReport
  $('reportPane').hidden = !showReport
  $('parametersTab').setAttribute('aria-pressed', !showReport)
  $('reportTab').setAttribute('aria-pressed', showReport)
}
$('parametersTab').onclick = () => switchPane(false)
$('reportTab').onclick = () => switchPane(true)
$('collapse').onclick = () => {
  const pane = $('assistantBody')
  pane.hidden = !pane.hidden
  $('collapse').setAttribute('aria-expanded', !pane.hidden)
}
function syncCompare() {
  for (const btn of $('compare').children) btn.classList.toggle('active', btn.textContent === compare)
}

const api = '/api/v1/',
  models = $('engine'),
  say = (msg, error = false) => {
    const el = $('status')
    el.textContent = msg
    el.title = msg
    el.classList.toggle('error', error)
    const message = $('message')
    message.hidden = !error && !task
    message.textContent = msg
    message.classList.toggle('error', error)
  }
let token = '',
  row,
  design,
  session,
  task,
  busy = false,
  previous = [],
  future = [],
  source = '',
  background,
  difference,
  compare = '叠加',
  hidden = new Set()
const button = (box, label, fn) => {
  let b = document.createElement('button')
  b.textContent = label
  b.onclick = fn
  $(box).append(b)
  return b
}
async function call(path, data, blob = false) {
  const form = data instanceof FormData
  let res = await fetch(path.startsWith('/') ? path : api + path, {
    method: data ? 'POST' : 'GET',
    headers: {
      Authorization: 'Bearer ' + token,
      ...(data && !form ? { 'Content-Type': 'application/json' } : {}),
    },
    body: !data ? undefined : form ? data : JSON.stringify(data),
  })
  if (!res.ok) {
    let msg = (await res.json().catch(() => ({}))).detail
    throw Error(typeof msg == 'string' ? msg : JSON.stringify(msg || res.status))
  }
  return blob ? res.blob() : res.json()
}
function execute(fn) {
  return async (e) => {
    if (busy) return
    busy = true
    document
      .querySelectorAll(
        'header,aside button:not(#pause,#cancel,#referenceFile,#partList button),aside select,nav',
      )
      .forEach((n) => (n.inert = true))
    $('controls').inert = false
    say('正在处理…')
    try {
      await fn(e)
    } catch (err) {
      say(err.message, true)
    } finally {
      busy = false
      task = null
      if (!$('message').classList.contains('error')) $('message').hidden = true
      $('controls').hidden = true
      $('referenceFile').hidden = true
      document.querySelectorAll('[inert]').forEach((n) => (n.inert = false))
      if (nativeJob) {
        const pending = nativeJob
        nativeJob = null
        await execute(() => track(pending, true))()
      }
    }
  }
}
const bind = (id, fn) => ($(id).onclick = execute(fn))
const historyLabels = new Map(
  Object.entries({
    import: '导入图纸',
    restore: '恢复历史版本',
    parameters: '修改参数',
    edit: '编辑图元',
    scale: '比例校准',
    vision: '图纸识别',
    text: '文字绘图',
    cloud: '云端绘图',
  }),
)
function body(extra = {}) {
  return { project: row.project, revision: row.revision, ...extra }
}
async function projects() {
  let rows = await call('projects')
  $('projects').replaceChildren(...rows.map((x) => new Option(x.name, x.project)))
  if (row) $('projects').value = row.project
  return rows
}
async function update(r, record = true) {
  if (record && row?.project === r.project) {
    if (row.design.items.length) previous.push(row.revision)
    future = []
  }
  if (record === false) {
    previous = []
    future = []
  }
  row = r
  history.replaceState(null, '', '?project=' + encodeURIComponent(r.project))
  design = r.design
  selected.clear()
  hidden.clear()
  anchor = null
  drag = null
  source = ''
  background = difference = null
  compare = '叠加'
  $('empty').hidden = !!design.items.length
  $('overlay').hidden = true
  layerList()
  syncCompare()
  $('undo').disabled = !previous.length
  $('redo').disabled = !future.length
  $('revision').textContent = 'R' + r.revision
  $('info').textContent = r.check.entities + ' 个图元' + (design.reference ? ' · 参考图' : ' · mm')
  report(r.check)
  $('usage').textContent = design.usage.calls ? usageText(design.usage) : ''
  if (record === false || !Object.keys(design.params).length)
    switchPane(!Object.keys(design.params).length && !!design.items.length)
  $('params').replaceChildren()
  $('options').replaceChildren()
  for (let [k, v] of Object.entries(design.params)) {
    let label = document.createElement('label'),
      input = document.createElement('input')
    input.type = 'number'
    input.step = 'any'
    input.value = v
    input.name = k
    const title = design.program.labels?.[k] || k
    label.append(title)
    input.setAttribute('aria-label', title)
    if (design.origins[k] === '设计假设') {
      let tag = document.createElement('small')
      tag.textContent = '假设'
      label.append(tag)
    }
    label.append(input)
    $('params').append(label)
  }
  $('rebuild').hidden = !Object.keys(design.params).length && !design.reference
  $('alternatives').hidden = !design.params.hole_diameter
  fit()
  await projects()
  $('history').replaceChildren()
  for (let h of await call('projects/' + row.project + '/history')) {
    let b = button(
      'history',
      '',
      execute(() => apply({ mode: 'restore', restore: h.revision })),
    )
    let badge = document.createElement('b'),
      desc = document.createElement('span')
    badge.textContent = 'R' + h.revision
    desc.textContent = historyLabels.get(h.description) || h.description
    desc.className = 'description'
    b.append(badge, desc)
    b.title = desc.textContent
    b.disabled = h.revision === row.revision || h.revision === 0
    b.classList.toggle('active', h.revision === row.revision)
  }
  $('versionCount').textContent = $('history').childElementCount
  let id = design.source.split('|')[1]?.trim()
  if (id && design.overlay.length === 4) {
    let [file, page] = id.split('/')
    source = file
    $('page').value = page
    background = await createImageBitmap(
      await call(
        'image/' +
          id +
          (design.source.startsWith('智能重绘')
            ? '?smart=true'
            : design.source.startsWith('原样复刻')
              ? '?trace=true'
              : ''),
        null,
        true,
      ),
    )
    $('overlay').hidden = false
    paint()
  }
  $('redrawOriginal').hidden = !source
  await syncNative()
  say('R' + r.revision + ' 已保存  ·  滚轮缩放，中键平移，Ctrl 多选')
}
async function openProject() {
  await update(await call('projects/' + $('projects').value), false)
}
async function create(name) {
  await update(await call('projects', { name }), false)
}
bind('refresh', openProject)
$('projects').onchange = execute(openProject)
bind('create', async () => {
  let name = prompt('项目名称', '新图纸')
  if (name?.trim()) await create(name)
  else say('已取消')
})
const api3 = '/api/v3/'
const drawingPath = () => api3 + 'drawings/' + row.project
let nativeJob = null,
  printURL = ''
function usageText(u) {
  return (
    '模型 ' +
    u.calls +
    ' 次 · ' +
    (u.input_tokens + u.output_tokens) +
    ' Token' +
    (u.unreported ? '（部分未报告）' : '')
  )
}
const cap = () => Number($('tokenCap').value) || 0
const apply = (args) => submit(args)
async function travel(a, b) {
  if (!a.length) return say('没有更多记录')
  const old = row.revision
  if (await submit({ mode: 'restore', restore: a.at(-1) }, null)) {
    a.pop()
    b.push(old)
    $('undo').disabled = !previous.length
    $('redo').disabled = !future.length
  }
}
bind('undo', () => travel(previous, future))
bind('redo', () => travel(future, previous))
async function refreshCad() {
  try {
    const r = await call(api3 + 'autocad/status')
    $('connection').textContent = r.connected
      ? 'AutoCAD 已连接'
      : r.installed
        ? '启动 AutoCAD'
        : '未安装插件'
    $('connection').classList.toggle('ready', r.connected)
  } catch {
    $('connection').textContent = '本机服务离线'
  }
}
$('connection').onclick = execute(async () => {
  await call(api3 + 'autocad/start', {})
  say('请查看 AutoCAD 启动窗口')
})
async function viewSheet() {
  const i = Number($('layouts').value)
  $('paper').hidden = i < 0
  $('stage').classList.toggle('paperView', i >= 0)
  if (i < 0) {
    fit()
    return
  }
  const url = URL.createObjectURL(await call(drawingPath() + '/file?format=png&sheet=' + i, null, true))
  if (printURL) URL.revokeObjectURL(printURL)
  $('print').src = printURL = url
  $('print').style.width = '100%'
}
$('print').onclick = () => {
  $('print').style.width = $('print').style.width === '100%' ? '200%' : '100%'
}
$('layouts').onchange = execute(async () => {
  await viewSheet()
  say('预览 · ' + $('layouts').selectedOptions[0].textContent)
})
function showModel() {
  $('layouts').value = '-1'
  $('paper').hidden = true
  $('stage').classList.remove('paperView')
}
async function syncNative() {
  const meta = await call(drawingPath() + '/sheets')
  $('openReview').hidden = !meta.redraw
  $('openReview').onclick = execute(async () => {
    const revised = await reviewRedraw(meta.redraw, call, () => authorizePage())
    if (revised) await track(revised, true)
  })
  $('layouts').replaceChildren(
    ...meta.sheets.map((s, i) => new Option(s.name + ' · ' + s.paper, i)),
    new Option('模型空间 · 测量与对比', -1),
  )
  $('export').disabled = !meta.file
  $('openNative').disabled = !meta.file
  $('publish').hidden = !!meta.file || !design.items.length
  $('progress').hidden = true
  $('openNative').title = meta.file || '请先绘制原生图纸'
  $('openFolder').title = meta.folder
  nativeJob = meta.active
  showParts(meta.components || [], true)
  if (nativeJob) {
    $('tokenCap').value = nativeJob.budget || ''
  }
  try {
    await viewSheet()
  } catch (err) {
    showModel()
    fit()
    throw err
  }
}
bind('projectSettings', async () => {
  const info = await call(drawingPath() + '/sheets')
  const folder = prompt('已有的项目保存目录，留空恢复默认', info.folder)
  if (folder === null) return say('已取消')
  const company = prompt('标题栏中的设计单位', info.company)
  if (company === null) return say('已取消')
  await call(drawingPath() + '/settings', {
    folder: folder === info.folder && info.default_folder ? '' : folder,
    company,
  })
  say('设置将在下次绘制时生效')
})
bind('publish', () => submit({ mode: 'restore', restore: row.revision }))
bind('openNative', async () => {
  await call(drawingPath() + '/open', {})
  say('已在 AutoCAD 中打开')
})
bind('openFolder', async () => {
  await call(drawingPath() + '/folder', {})
  say('已打开项目目录')
})
async function action(action, extra = {}) {
  if (!task) return
  return call(api3 + 'tasks/' + task.id + '/actions', { action, ...extra })
}
$('cancel').onclick = () => action('cancel').catch((e) => say(e.message, true))
$('referenceFile').onclick = async () => {
  try {
    const id = task.id
    const link = document.createElement('a')
    link.href = URL.createObjectURL(await call(api3 + 'tasks/' + id + '/reference', null, true))
    link.download = '未完成参考图-' + id.slice(0, 8) + '.dwg'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  } catch (err) {
    say(err.message, true)
  }
}
$('pause').onclick = async () => {
  try {
    if (task?.state !== 'paused') return await action('pause')
    if (task.smart) await authorizePage()
    if (task.reason === 'component') return retryPart(task.components.find((p) => p.state === 'failed'))
    if (task.migrate) {
      if (task.cloud) await call('projects/' + row.project + '/consent', { consent: true })
      return await action('resume')
    }
    if (task.reason === 'conflict') {
      if (confirm('将保留手动修改，按上一核实版本另建图纸？')) await action('fork')
      return
    }
    let token_budget = task.budget
    if (task.message.includes('预算')) {
      const n = prompt('新的累计 Token 预算，0 表示不限', task.budget)
      if (n === null) return
      token_budget = Number(n)
      $('tokenCap').value = token_budget || ''
    }
    const supplement =
      task.step === 0 && !task.labels.length && !task.message.includes('预算')
        ? prompt('可补充缺少的设计条件，留空按原要求继续', '')
        : ''
    if (supplement !== null) await action('resume', { token_budget, supplement })
  } catch (e) {
    say(e.message, true)
  }
}
async function reviewInput(id) {
  const r = await call(api3 + 'tasks/' + id + '/preview')
  const d = r.design
  const faithful = d.source.startsWith('原样复刻')
  const src = d.source.split('|')[1].trim()
  const bitmap = await createImageBitmap(
    await call('image/' + src + (faithful ? '?trace=true' : ''), null, true),
  )
  const c = $('crop'),
    ctx = c.getContext('2d')
  const [x, y, w, h] = d.overlay
  const factor = 1000 / Math.max(bitmap.width, bitmap.height)
  c.width = Math.max(1, Math.round(bitmap.width * factor))
  c.height = Math.max(1, Math.round(bitmap.height * factor))
  let start, box
  const pt = (e) => [e.offsetX / c.clientWidth, e.offsetY / c.clientHeight]
  const redraw = () => {
    ctx.drawImage(bitmap, 0, 0, c.width, c.height)
    if (box) {
      ctx.strokeStyle = '#437aff'
      ctx.lineWidth = 3
      ctx.strokeRect(
        box[0] * c.width,
        box[1] * c.height,
        (box[2] - box[0]) * c.width,
        (box[3] - box[1]) * c.height,
      )
    }
  }
  c.onpointerdown = (e) => {
    if (d.kind === 'general') {
      start = pt(e)
      c.setPointerCapture(e.pointerId)
    }
  }
  c.onpointermove = (e) => {
    if (start) {
      const [u, v] = pt(e)
      box = [
        Math.max(0, Math.min(start[0], u)),
        Math.max(0, Math.min(start[1], v)),
        Math.min(1, Math.max(start[0], u)),
        Math.min(1, Math.max(start[1], v)),
      ]
      redraw()
    }
  }
  c.onpointerup = () => {
    start = null
  }
  c.ondblclick = () => {
    box = null
    redraw()
  }
  redraw()
  $('framed').checked = faithful
  $('framed').disabled = !faithful
  $('ratio').value = ''
  $('review').returnValue = 'cancel'
  const closed = new Promise((resolve) => ($('review').onclose = resolve))
  $('review').showModal()
  await closed
  bitmap.close()
  if ($('review').returnValue !== 'reference') return action('cancel')
  const crop = box ? [x + w * box[0], y + h * (1 - box[3]), x + w * box[2], y + h * (1 - box[1])] : null
  try {
    await action('reference', {
      crop,
      keep_frame: $('framed').checked,
      ratio: Number($('ratio').value) || null,
    })
  } catch (err) {
    alert(err.message)
  }
}
async function retryPart(p, omit = false) {
  try {
    const supplement = omit
      ? ''
      : prompt(p.name + ' · ' + p.error + '\n补充该构件的修改要求，留空按原条件重试', '')
    if (supplement !== null) await action(omit ? 'omit' : 'resume', { component: p.id, supplement })
  } catch (err) {
    say(err.message, true)
  }
}
function showParts(parts, saved = false) {
  $('parts').hidden = !parts.length
  $('partList').replaceChildren()
  if (!parts.length) return
  const n = parts.filter((p) => p.state === 'verified').length
  $('partTitle').textContent =
    (saved ? '已保存 · ' : '工作图 · ') + n + ' / ' + parts.length + ' 个构件已核实'
  for (const p of parts) {
    const item = document.createElement('div')
    const b = document.createElement('button')
    item.className = 'part ' + p.state
    const names = {
      waiting: '等待',
      writing: '绘制中',
      verified: '已核实',
      failed: '待修正',
      omitted: '已省略',
    }
    b.textContent = p.name
    const status = document.createElement('span')
    status.textContent = names[p.state]
    b.append(status)
    item.append(b)
    b.disabled = p.state !== 'verified' || !p.count
    if (!b.disabled) {
      b.title = '在模型空间高亮此构件'
      b.onclick = () => {
        showModel()
        selected.clear()
        for (const i of p.indices || Array.from({ length: p.count }, (_, i) => p.first + i)) {
          if (i >= design.items.length) continue
          selected.add(i)
          hidden.delete(design.items[i].layer)
        }
        syncLayers()
        fit()
        say(p.name + ' · 已选中 ' + selected.size + ' 个图元')
      }
    }
    if (p.state === 'failed') {
      const reason = document.createElement('small')
      reason.textContent = p.error
      item.append(reason)
      if (task?.state === 'paused' && task.reason === 'component') {
        for (const skip of p.optional ? [false, true] : [false]) {
          const opt = document.createElement('button')
          opt.textContent = skip ? '省略该配件' : '修正并重试'
          opt.onclick = () => retryPart(p, skip)
          item.append(opt)
        }
      }
    }
    $('partList').append(item)
  }
}
async function track(initial, record) {
  const id = initial.id
  $('controls').hidden = false
  $('progress').hidden = false
  let last = -1,
    msg = ''
  while (true) {
    task = await call(api3 + 'tasks/' + id)
    $('referenceFile').hidden = task.state !== 'paused' || !task.count || task.reason !== 'component'
    const u = task.usage
    $('phase').textContent =
      (task.labels.length ? task.step + '/' + task.labels.length + ' · ' : '') + task.message
    $('spend').textContent = task.count + ' 个实体 · ' + usageText(u)
    $('spend').title =
      '输入 ' +
      u.input_tokens +
      ' · 输出 ' +
      u.output_tokens +
      ' · 未通过 ' +
      u.failed +
      ' 次 · 用时 ' +
      Math.round(task.elapsed) +
      ' 秒'
    const parts = task.components || []
    $('meter').max = parts.length ? parts.length + 1 : task.labels.length || 1
    $('meter').value = parts.length
      ? parts.filter((p) => ['verified', 'omitted'].includes(p.state)).length +
        Number(task.state === 'done')
      : task.step
    $('pause').textContent =
      task.state === 'paused'
        ? task.reason === 'conflict'
          ? '另建版本'
          : task.migrate
            ? '分步重试'
            : task.reason === 'component'
              ? '修正构件'
              : '继续'
        : '暂停'
    if (msg !== task.message) {
      showParts(parts)
      if (parts.length) paint()
      msg = task.message
      say(msg, task.state === 'paused')
      const events = await call(api3 + 'tasks/' + id + '/log')
      $('log').textContent = events.map((e) => e.message).join('\n')
      $('log').scrollTop = $('log').scrollHeight
    }
    if (task.state === 'review') {
      if (task.reason === 'dimensions') await reviewRedraw(id, call, () => authorizePage())
      else await reviewInput(id)
      continue
    }
    if (task.state === 'done' || task.state === 'cancelled') break
    if (task.step > 0 && task.step !== last && task.count) {
      last = task.step
      const preview = await call(api3 + 'tasks/' + id + '/preview')
      showModel()
      $('empty').hidden = true
      design = preview.design
      selected.clear()
      row.check = preview.check
      layerList()
      fit()
    }
    await new Promise((resolve) => setTimeout(resolve, 500))
  }
  const done = task.state === 'done'
  if (task.cloud) await call('projects/' + row.project + '/consent', { consent: false })
  await update(await call('projects/' + row.project), done ? record : null)
  $('progress').hidden = false
  say(task.message)
  return done
}
async function submit(args, record = true) {
  const result = await call(
    api3 + 'tasks',
    body({
      operation: crypto.randomUUID().replaceAll('-', ''),
      budget: $('budget').value,
      token_budget: cap(),
      ...args,
    }),
  )
  return track(result, record)
}
models.onchange = () => {
  $('vision').parentElement.hidden = !models.value
  $('remote').hidden = !models.value
}
const generate = execute(async () => {
  let text = $('prompt').value.trim(),
    model = models.value,
    vision = !!model && $('vision').checked
  if (!text && !vision) throw Error('请输入绘图需求')
  let args = { text, mode: model ? (vision ? 'vision' : 'cloud') : 'text' }
  if (model) {
    if (model === 'custom' && !(await call('capabilities')).provider)
      throw Error('请在模型设置中配置接口')
    if (model !== 'custom') args.mimo = model
    if (vision) {
      if (!source) throw Error('请先导入图纸')
      Object.assign(args, {
        source,
        page: Number($('page').value),
        conversion: design.source.startsWith('智能重绘')
          ? 'smart'
          : design.source.startsWith('原样复刻')
            ? 'faithful'
            : 'engineering',
      })
    }
    await call('projects/' + row.project + '/consent', { consent: true })
  }
  try {
    if (await submit(args)) $('prompt').value = ''
  } finally {
    if (model) await call('projects/' + row.project + '/consent', { consent: false })
  }
})
$('generate').onclick = generate
$('prompt').onkeydown = (e) => {
  if (e.ctrlKey && e.key === 'Enter') generate()
}
for (let [title, value] of [
  ['拱桥', '帮我生成一个长20m、宽5m的拱桥'],
  ['提高拱顶', '把拱顶提高1m，桥面宽度保持不变'],
  ['阵列', '画一个外径120的正六边形，分度圆直径80，6个直径8的孔'],
])
  button('examples', title, () => {
    $('prompt').value = value
    $('prompt').focus()
  })
const authorizePage = () => call('projects/' + row.project + '/consent', { consent: true })
$('conversion').onchange = () => {
  $('readerBox').hidden = $('conversion').value !== 'smart'
}
$('reader').value = localStorage.getItem('cadReader') || 'deepseek/deepseek-v4.1-flash-1214'
$('reader').onchange = () => localStorage.setItem('cadReader', $('reader').value)
async function reconstructPage(fileId, conversion) {
  const smart = conversion === 'smart'
  if (smart) {
    const caps = await call('capabilities')
    const reader = $('reader').value
    if (reader === 'custom' && !caps.vision_ready) throw Error('请先在模型设置中保存自定义视觉模型 ID')
    if (reader.startsWith('mimo-') && !caps.mimo_ready)
      throw Error('未配置 MiMo，请选择已配置的读图模型')
    if (reader.startsWith('deepseek/') && !caps.tokenplus_ready)
      throw Error('未配置 TokenPlus，请选择已配置的读图模型')
  }
  if (smart) await authorizePage()
  try {
    const success = await submit({
      mode: 'import',
      reader: smart ? $('reader').value : null,
      text: smart ? $('prompt').value.trim() : '',
      source: fileId,
      page: Number($('page').value),
      conversion,
    })
    if (success && smart) $('prompt').value = ''
  } finally {
    if (smart) await call('projects/' + row.project + '/consent', { consent: false })
  }
}
bind('redrawOriginal', () => reconstructPage(source, 'smart'))
const importFile = execute(async (file) => {
  if (!file) return
  let form = new FormData()
  form.append('file', file)
  let src = await call('imports?project=' + row.project, form)
  await reconstructPage(src.source, $('conversion').value)
})
$('upload').onclick = () => $('file').click()
$('file').onchange = (e) => {
  importFile(e.target.files[0])
  e.target.value = ''
}
window.ondragover = (e) => e.preventDefault()
window.ondrop = (e) => {
  e.preventDefault()
  importFile(e.dataTransfer.files[0])
}
for (let name of ['原图', '线稿', '叠加', '差异'])
  button(
    'compare',
    name,
    execute(async () => {
      if (name === '差异' && !difference)
        difference = await createImageBitmap(
          await call('comparison/' + row.project + '/' + row.revision, null, true),
        )
      showModel()
      compare = name
      syncCompare()
      paint()
      say(name === '差异' ? '红色表示底图未覆盖边缘，蓝色表示新增线条' : name)
    }),
  )
$('alpha').oninput = () => {
  showModel()
  compare = '叠加'
  syncCompare()
  paint()
}
function params() {
  return Object.fromEntries(
    [...$('params').querySelectorAll('input')].map((n) => [n.name, n.valueAsNumber]),
  )
}
bind('rebuild', () => {
  if (design.kind !== 'general' || confirm('已校准比例并核对尺寸？'))
    return apply({ mode: 'parameters', params: params() })
})
bind('alternatives', async () => {
  let r = await call('designs/alternatives', body())
  $('options').replaceChildren()
  for (let o of r.options)
    button(
      'options',
      o.label,
      execute(() => apply({ mode: 'parameters', params: { [r.parameter]: o.value } })),
    )
  say('点击方案保存新版本')
})
bind('verify', async () => {
  let r = await call('drawings/verify', body())
  report(r)
  say(r.entities + ' 个实体 · ' + (r.issues.join('，') || '几何检查通过'))
})
bind('export', async () => {
  let format = $('format').value.toLowerCase()
  const r = row
  let blob = await call(
    drawingPath() + '/file?format=' + format + '&sheet=' + Math.max(0, Number($('layouts').value)),
    null,
    true,
  )
  let a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = 'CAD-R' + r.revision + '.' + format
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
  say('已生成 ' + a.download)
})
bind('settings', async () => {
  let c = await call('capabilities')
  $('providers').textContent =
    'TokenPlus ' +
    (c.tokenplus_ready ? '已配置' : '待配置') +
    ' · MiMo ' +
    (c.mimo_ready ? '已配置' : '待配置') +
    ' · 自定义 ' +
    (c.provider || '待配置')
  $('config').showModal()
  say('模型设置')
})
$('close').onclick = () => $('config').close()
$('account').onsubmit = (e) => {
  e.preventDefault()
  execute(async () => {
    let f = e.target
    await call('settings', Object.fromEntries(new FormData(f)))
    f.reset()
    $('config').close()
    models.value = 'custom'
    models.onchange()
    say('已加密保存')
  })()
}
