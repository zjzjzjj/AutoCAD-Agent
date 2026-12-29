let fitZoom = 1,
  gridOn = true,
  zoom = 1,
  ox = 0,
  oy = 0,
  tool = '选择',
  anchor = null,
  drag = null,
  selected = new Set(),
  snap = true
const rad = Math.PI / 180
function fit() {
  if (!row) return
  let [x, y, X, Y] = row.check.bounds
  if (design.overlay.length === 4) {
    let [u, v, w, h] = design.overlay
    x = Math.min(x, u)
    y = Math.min(y, v)
    X = Math.max(X, u + w)
    Y = Math.max(Y, v + h)
  }
  const toolbar = $('tools')
  const top = toolbar.offsetTop + toolbar.offsetHeight + 28
  const bottom = canvas.clientHeight - $('viewTools').offsetTop + 16
  const height = Math.max(80, canvas.clientHeight - top - bottom)
  fitZoom = zoom = Math.min((canvas.clientWidth * 0.9) / Math.max(X - x, 1), height / Math.max(Y - y, 1))
  ox = (canvas.clientWidth - (x + X) * zoom) / 2
  oy = top + (height + (y + Y) * zoom) / 2
  paint()
}
function path(s) {
  let [x, y, a, b, c] = s.v
  ctx.beginPath()
  if (s.kind === 'line') {
    ctx.moveTo(x, y)
    ctx.lineTo(a, b)
  } else if (s.kind === 'text') ctx.rect(x, y, a * Math.max(1, s.text.length), a)
  else ctx.arc(x, y, a, (b || 0) * rad, s.kind === 'circle' ? 2 * Math.PI : c * rad)
}
function paint() {
  let w = canvas.clientWidth,
    h = canvas.clientHeight,
    dpr = devicePixelRatio
  canvas.width = w * dpr
  canvas.height = h * dpr
  ctx.scale(dpr, dpr)
  if (!design) return
  $('zoom').textContent = Math.round((100 * zoom) / fitZoom) + '%'
  if (gridOn) {
    const step = 10 ** Math.floor(Math.log10(36 / zoom)) * zoom
    const size = step < 8 ? step * 5 : step < 17 ? step * 2 : step
    function grid(g, color) {
      ctx.strokeStyle = color
      ctx.lineWidth = 1
      ctx.beginPath()
      for (let x = ox % g; x < w; x += g) {
        let u = Math.floor(x) + 0.5
        ctx.moveTo(u, 0)
        ctx.lineTo(u, h)
      }
      for (let y = oy % g; y < h; y += g) {
        let v = Math.floor(y) + 0.5
        ctx.moveTo(0, v)
        ctx.lineTo(w, v)
      }
      ctx.stroke()
    }
    grid(size, 'rgba(72,103,147,.075)')
    grid(size * 5, 'rgba(72,103,147,.09)')
  }
  ctx.translate(ox, oy)
  ctx.scale(zoom, -zoom)
  function bitmap(im, a) {
    if (!im) return
    let [x, y, W, H] = design.overlay
    ctx.save()
    ctx.globalAlpha = a
    ctx.scale(1, -1)
    ctx.drawImage(im, x, -y - H, W, H)
    ctx.restore()
  }
  if (compare !== '线稿') bitmap(background, compare === '原图' ? 1 : $('alpha').value / 100)
  function draw(s, i) {
    if (hidden.has(s.layer)) return
    let color = selected.has(i) ? '#ed6200' : layerColor(s.layer)
    ctx.strokeStyle = ctx.fillStyle = color
    ctx.lineWidth = (s.layer === '标注' ? 0.8 : 1.5) / zoom
    if (s.kind === 'text') {
      let [x, y, a] = s.v
      ctx.save()
      ctx.translate(x, y)
      ctx.rotate((s.rotation || 0) * rad)
      ctx.scale(1, -1)
      ctx.font = Math.max(a, 10 / zoom) + 'px Microsoft YaHei'
      ctx.fillText(s.text, 0, 0)
      ctx.restore()
    } else {
      path(s)
      ctx.stroke()
    }
  }
  if (compare !== '原图') {
    design.items.forEach(draw)
    row.check.guides.forEach((s) => draw(s, -1))
  }
  if (compare === '差异') bitmap(difference, 1)
  if (task?.reason === 'component') {
    for (const p of task.components) {
      if (p.state !== 'failed' || !p.issue?.bounds) continue
      ctx.save()
      ctx.lineWidth = 2 / zoom
      ctx.strokeStyle = '#cf491d'
      ctx.fillStyle = 'rgba(236,95,27,.17)'
      ctx.fillRect(...p.issue.bounds)
      ctx.setLineDash([5 / zoom, 3 / zoom])
      ctx.strokeRect(...p.issue.bounds)
      ctx.restore()
    }
  }
  if (anchor) {
    ctx.fillStyle = '#de5600'
    ctx.fillRect(anchor[0] - 3 / zoom, anchor[1] - 3 / zoom, 6 / zoom, 6 / zoom)
  }
  if (drag?.box) {
    ctx.strokeStyle = '#1760cf'
    ctx.lineWidth = 1 / zoom
    ctx.strokeRect(...drag.box)
  }
}
new ResizeObserver(fit).observe(canvas)
function point(e) {
  let x = (e.offsetX - ox) / zoom,
    y = (oy - e.offsetY) / zoom,
    best = 9 / zoom,
    out = [x, y]
  if (tool !== '平移' && snap && !drag && tool !== '选择' && compare !== '原图')
    for (let s of design.items) {
      if (hidden.has(s.layer)) continue
      let [a, b, r, u, v] = s.v,
        pts = [[a, b]]
      if (s.kind === 'line') pts.push([r, u], [(a + r) / 2, (b + u) / 2])
      if (s.kind === 'arc')
        for (let t of [u, v]) pts.push([a + r * Math.cos(t * rad), b + r * Math.sin(t * rad)])
      for (let p of pts) {
        let dist = Math.hypot(x - p[0], y - p[1])
        if (dist < best) {
          best = dist
          out = p
        }
      }
    }
  return out
}
function mode(name) {
  tool = name
  anchor = drag = null
  selected.clear()
  for (let b of $('tools').querySelectorAll('[data-tool]')) {
    const active = b.dataset.tool === name
    b.classList.toggle('active', active)
    b.setAttribute('aria-pressed', active)
  }
  canvas.style.cursor = name === '平移' ? 'grab' : name === '选择' ? 'default' : 'crosshair'
  paint()
  say(
    name === '选择'
      ? '单击或框选，拖动移动图元，Ctrl 多选'
      : name === '平移'
        ? '拖动画布平移，Esc 返回选择'
        : name + ' · 请依次点击两点，Esc 取消',
  )
}
function addTool(name, key, action) {
  let b = button('tools', '', action || (() => mode(name)))
  b.setAttribute('aria-label', name)
  b.title = name
  b.append(icon(key))
  if (!action) b.dataset.tool = name
}
function divider() {
  $('tools').append(document.createElement('em'))
}
divider()
addTool('选择', 'select')
addTool('平移', 'pan')
divider()
addTool('测量', 'measure')
addTool('校准', 'scale')
mode('选择')
function toggle(btn, state) {
  btn.classList.toggle('active', state)
  btn.setAttribute('aria-pressed', state)
}
$('snap').onclick = () => {
  snap = !snap
  toggle($('snap'), snap)
}
$('grid').onclick = () => {
  gridOn = !gridOn
  toggle($('grid'), gridOn)
  paint()
}
$('fit').onclick = $('zoom').onclick = fit
$('focus').onclick = () => {
  const focused = document.body.classList.toggle('focused')
  toggle($('focus'), focused)
  $('focus').title = focused ? '显示侧栏' : '隐藏侧栏'
}
for (const bar of [$('tools'), $('viewTools')]) {
  const hint = $('toolHint')
  bar.onpointerover = (e) => {
    const target = e.target.closest('button')
    if (!target || target.disabled || e.pointerType === 'touch') {
      hint.hidden = true
      return
    }
    const above = bar.id === 'viewTools'
    hint.textContent = target.getAttribute('aria-label') || target.title
    hint.hidden = false
    const center =
      bar.offsetLeft - (above ? 0 : bar.offsetWidth / 2) + target.offsetLeft + target.offsetWidth / 2
    hint.style.left =
      Math.max(5, Math.min(center - hint.offsetWidth / 2, canvas.clientWidth - hint.offsetWidth - 5)) +
      'px'
    hint.style.top = bar.offsetTop + (above ? -hint.offsetHeight - 8 : bar.offsetHeight + 8) + 'px'
  }
  bar.onpointerleave = bar.onclick = () => {
    hint.hidden = true
  }
}
function magnify(factor, x = canvas.clientWidth / 2, y = canvas.clientHeight / 2) {
  let k = Math.min(1e6, Math.max(1e-6, zoom * factor)) / zoom
  ox = x + (ox - x) * k
  oy = y + (oy - y) * k
  zoom *= k
  paint()
}
$('minus').onclick = () => magnify(0.82)
$('plus').onclick = () => magnify(1 / 0.82)
canvas.onwheel = (e) => {
  e.preventDefault()
  magnify(e.deltaY > 0 ? 0.82 : 1 / 0.82, e.offsetX, e.offsetY)
}
canvas.onpointerdown = (e) => {
  if (!design || busy) return
  let [x, y] = point(e)
  if (tool === '平移' || e.button === 1 || e.button === 2) {
    canvas.setPointerCapture(e.pointerId)
    drag = { pan: true, x: e.offsetX, y: e.offsetY }
    return
  }
  if (tool === '选择') {
    if (compare === '原图') return
    let ix = -1
    ctx.save()
    ctx.resetTransform()
    ctx.lineWidth = 12 / zoom
    for (let i = design.items.length - 1; i >= 0; i--) {
      let s = design.items[i]
      if (hidden.has(s.layer)) continue
      path(s)
      if (ctx.isPointInStroke(x, y) || (s.kind === 'text' && ctx.isPointInPath(x, y))) {
        ix = i
        break
      }
    }
    ctx.restore()
    if (!e.ctrlKey && !selected.has(ix)) selected.clear()
    if (ix >= 0) {
      if (e.ctrlKey && selected.has(ix)) selected.delete(ix)
      else selected.add(ix)
    }
    drag = { x, y, move: ix >= 0 }
    canvas.setPointerCapture(e.pointerId)
    paint()
    say('已选 ' + selected.size + ' 个图元')
    return
  }
  if (!anchor) {
    anchor = [x, y]
    paint()
    return
  }
  let [a, b] = anchor
  anchor = null
  paint()
  let length = Math.hypot(x - a, y - b)
  if (!length) return
  if (tool === '测量')
    return say(
      '距离 ' + length.toFixed(3) + '   ΔX ' + (x - a).toFixed(3) + '   ΔY ' + (y - b).toFixed(3),
    )
  if (tool === '校准') {
    let real = Number(prompt('请输入两点的实际距离（毫米）'))
    if (real > 0) execute(() => apply({ mode: 'scale', ratio: real / length }))()
    return
  }
}
canvas.oncontextmenu = (e) => e.preventDefault()
canvas.onpointermove = (e) => {
  if (!design) return
  let [x, y] = point(e)
  $('coords').textContent = 'X  ' + x.toFixed(2) + '    Y  ' + y.toFixed(2)
  if (!drag) return
  if (drag.pan) {
    ox += e.offsetX - drag.x
    oy += e.offsetY - drag.y
    drag.x = e.offsetX
    drag.y = e.offsetY
  } else if (!drag.move) drag.box = [drag.x, drag.y, x - drag.x, y - drag.y]
  paint()
}
canvas.onpointercancel = () => {
  drag = null
  paint()
}
canvas.onpointerup = (e) => {
  if (!drag) return
  let d = drag,
    [x, y] = point(e)
  drag = null
  if (d.pan) return
  if (d.box)
    design.items.forEach((s, i) => {
      let [a, b, u, v] = s.v
      let inside = (m, n) => (m - x) * (m - d.x) <= 0 && (n - y) * (n - d.y) <= 0
      if (!hidden.has(s.layer) && inside(a, b) && (s.kind !== 'line' || inside(u, v))) selected.add(i)
    })
  say('已选 ' + selected.size + ' 个图元')
  paint()
}
window.onkeydown = (e) => {
  if (busy || $('config').open || e.target.matches('input,textarea,select')) return
  if (!e.ctrlKey && !e.altKey && e.key.toLowerCase() === 'f') fit()
  if (e.key === 'Escape') mode('选择')
  if (e.ctrlKey && e.key === 'z') $('undo').click()
  if (e.ctrlKey && e.key === 'y') $('redo').click()
}
execute(async () => {
  token = (await (await fetch('/session', { headers: { 'X-Cad-Client': 'web' } })).json()).token
  let caps = await call('capabilities')
  await refreshCad()
  setInterval(refreshCad, 6000)
  if (caps.tokenplus_ready) models.selectedIndex = 1
  models.onchange()
  const choices = await projects()
  const requested = new URLSearchParams(location.search).get('project')
  if (choices.some((p) => p.project === requested)) $('projects').value = requested
  if (choices.length) await openProject()
  else await create('我的第一张图')
})()
