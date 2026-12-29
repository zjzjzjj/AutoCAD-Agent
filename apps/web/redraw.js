/* Shared pixel coordinates keep the drawing and the scan in sync while zooming. */
async function reviewRedraw(id, apiCall, authorize) {
  const el = (id) => document.getElementById(id)
  const url = '/api/v4/reconstruction/' + id
  let data = await apiCall(url)
  const source = await createImageBitmap(
    await apiCall('image/' + data.source + '?smart=true', null, true),
  )
  const modal = el('redraw'),
    canvas = el('rdCanvas'),
    ctx = canvas.getContext('2d')
  const labels = {
    x: '水平',
    y: '竖直',
    aligned: '对齐',
    diameter: '直径',
    angle: '角度',
    radius: '半径',
  }
  const done = data.state === 'done'
  let active = Math.max(
      0,
      data.rows.findIndex((r) => ['冲突', '待核实'].includes(r.status)),
    ),
    zoom = 1,
    dx = 0,
    dy = 0,
    start,
    box,
    scale,
    ox,
    oy,
    width,
    dirty = false,
    waiting = false
  const list = el('rdList')
  const status = (s) => (el('rdStatus').textContent = s)
  const fit = () => {
    zoom = 1
    dx = dy = 0
    paint()
  }
  function paint() {
    const w = canvas.clientWidth,
      h = canvas.clientHeight,
      ratio = window.devicePixelRatio || 1
    canvas.width = w * ratio
    canvas.height = h * ratio
    ctx.scale(ratio, ratio)
    const mode = el('rdMode').value,
      split = mode === '并排对比'
    width = split ? w / 2 : w
    scale = Math.min(width / source.width, h / source.height) * zoom * 0.95
    ox = (width - source.width * scale) / 2 + dx
    oy = (h - source.height * scale) / 2 + dy
    const [x0, y0, W, H] = data.overlay
    const point = (x, y) => [
      ox + ((x - x0) / W) * source.width * scale,
      oy + (1 - (y - y0) / H) * source.height * scale,
    ]
    const stroke = (a, b, color, size = 1.4) => {
      ctx.strokeStyle = color
      ctx.lineWidth = size
      ctx.beginPath()
      ctx.moveTo(...a)
      ctx.lineTo(...b)
      ctx.stroke()
    }
    for (let pane = 0; pane < (split ? 2 : 1); pane++) {
      ctx.save()
      ctx.translate(width * pane, 0)
      ctx.beginPath()
      ctx.rect(0, 0, width, h)
      ctx.clip()
      if (!pane && mode !== '重绘') {
        ctx.globalAlpha = mode === '叠加' ? 0.5 : 1
        ctx.drawImage(source, ox, oy, source.width * scale, source.height * scale)
        ctx.globalAlpha = 1
        const dim = data.graph.dims[active]
        if (dim) {
          const [k, a, b, , x, y] = dim
          const dots = [a, b].map((key) => data.graph.points[key]).filter(Boolean)
          ctx.strokeStyle = '#f59e0b'
          ctx.lineWidth = 2
          ctx.strokeRect(ox + x * scale - 23, oy + y * scale - 18, 46, 36)
          for (const [u, v] of dots) {
            ctx.beginPath()
            ctx.arc(ox + u * scale, oy + v * scale, 5, 0, 7)
            ctx.stroke()
          }
        }
      }
      if (pane || (!split && mode !== '原图')) {
        const color = mode === '叠加' ? '#008bb8' : '#183453'
        for (const item of data.items) {
          const [x, y, r, a, b] = item.v,
            p = point(x, y),
            f = (source.width / W) * scale
          if (item.kind === 'line') stroke(p, point(r, a), item.layer === '中心线' ? '#86a6bc' : color)
          else if (item.kind === 'text') {
            ctx.fillStyle = color
            ctx.font = Math.max(9, r * f) + 'px sans-serif'
            ctx.fillText(item.text, ...p)
          } else {
            ctx.strokeStyle = color
            ctx.beginPath()
            ctx.arc(...p, r * f, (-(b || 360) * Math.PI) / 180, (-(a || 0) * Math.PI) / 180)
            ctx.stroke()
          }
        }
        const selected = data.rows[active]
        if (selected) {
          const [x, y, X, Y, a, b] = selected.v,
            kind = data.graph.dims[active]?.[0]
          const p = point(x, y),
            q = point(X, Y),
            anchor = point(a, b)
          const end = (v) => (kind === 'x' ? [v[0], anchor[1]] : kind === 'y' ? [anchor[0], v[1]] : v)
          for (const v of [p, q]) {
            stroke(v, end(v), '#7194c8')
            ctx.fillStyle = '#2261dc'
            ctx.beginPath()
            ctx.arc(...v, 4, 0, 7)
            ctx.fill()
          }
          stroke(end(p), end(q), '#2261dc', 2)
          ctx.fillStyle = '#184ebc'
          ctx.font = 'bold 15px Segoe UI'
          ctx.fillText(selected.actual + (kind === 'angle' ? '°' : ''), anchor[0] + 4, anchor[1] - 6)
        }
      }
      if (box)
        for (const [key, [x, y]] of Object.entries(data.graph.points)) {
          ctx.fillStyle = '#f59e0b'
          ctx.font = 'bold 12px Segoe UI'
          ctx.fillText(key, ox + x * scale, oy + y * scale)
        }
      if (start?.crop) {
        ctx.strokeStyle = '#f59e0b'
        ctx.strokeRect(start.x, start.y, start.u - start.x, start.v - start.y)
      }
      ctx.restore()
    }
    if (split) stroke([width, 0], [width, h], '#ccd8e8')
  }
  function mark() {
    dirty = true
    el('rdGo').disabled = el('rdReference').disabled = true
    el('rdAlign').disabled = true
    status('修改后请重新计算，再核对实测值')
  }
  function rows() {
    const scroll = list.scrollTop
    list.replaceChildren()
    const dims = data.graph.dims
    el('rdModel').textContent = data.model + (data.cached ? ' · 已复用同图识别结果' : '')
    el('rdIssues').textContent =
      [...data.issues, ...(data.audit || [])].join('\n') || '尺寸方程已通过校核'
    el('rdFacts').textContent =
      Object.entries(data.stats)
        .map(([k, v]) => k + ' ' + v)
        .join('   ·   ') +
      (data.readback ? '   ·   已回读 ' + data.readback + ' 个实体' : '') +
      '   ·   原生可编辑标注，未验证关联更新'
    el('rdGo').textContent = done ? '另建版本修改' : '生成 DWG'
    el('rdGo').disabled = !done && (!data.can_generate || dirty)
    el('rdReference').hidden = el('rdTools').hidden = done
    el('rdReference').disabled = dirty
    el('rdClose').textContent = done ? '关闭' : '取消任务'
    el('rdBox').hidden = done
    el('rdUndo').disabled = !data.undo
    el('rdRedo').disabled = !data.redo
    el('rdAlign').hidden = !data.can_realign
    el('rdAlign').disabled = dirty
    for (const [i, d] of dims.entries()) {
      const row = document.createElement('div'),
        actual = data.rows[i]
      row.className = 'rdDim' + (active === i ? ' selected' : '')
      const name = document.createElement('button')
      name.textContent = i + 1 + ' · ' + labels[d[0]]
      row.onclick = () => {
        active = i
        for (const n of list.children) n.classList.toggle('selected', n === row)
        paint()
      }
      const value = document.createElement('input')
      value.type = 'number'
      value.step = 'any'
      value.value = d[3]
      value.disabled = done
      value.ariaLabel = '标注 ' + (i + 1)
      const info = document.createElement('span')
      info.textContent = (actual?.status || '新增') + ' · ' + (actual?.actual ?? '—')
      if (actual?.status === '冲突' || actual?.status === '待核实') info.className = 'rdWarn'
      const lock = document.createElement('button')
      const locked = () => data.locks.includes(i)
      const toggle = () => {
        lock.textContent = locked() ? '已锁定' : '锁定'
      }
      lock.disabled = done
      toggle()
      lock.onclick = () => {
        data.locks = locked() ? data.locks.filter((k) => k !== i) : [...data.locks, i]
        toggle()
        mark()
      }
      value.oninput = () => {
        d[3] = Number(value.value)
        if (!locked()) data.locks.push(i)
        toggle()
        mark()
      }
      row.append(name, value, info, lock)
      if (actual?.evidence) {
        const evidence = document.createElement('span')
        evidence.className = 'rdSources'
        evidence.textContent = actual.evidence
        row.append(evidence)
      }
      const detail = document.createElement('details'),
        title = document.createElement('summary')
      title.textContent =
        '端点 ' +
        d[1] +
        ' → ' +
        d[2] +
        (d[7] ? ' · 顶点 ' + d[7] : '') +
        '   /   置信度 ' +
        Math.round(100 * d[6]) +
        '%'
      detail.append(title)
      if (!done) {
        for (const j of d[0] === 'angle' ? [1, 2, 7] : [1, 2]) {
          const menu = document.createElement('select')
          for (const key of Object.keys(data.graph.points)) menu.add(new Option(key, key))
          menu.value = d[j]
          menu.onchange = () => {
            d[j] = menu.value
            mark()
            paint()
          }
          detail.append(menu)
        }
        const del = document.createElement('button')
        del.textContent = '删除'
        del.onclick = (e) => {
          e.stopPropagation()
          dims.splice(i, 1)
          data.rows.splice(i, 1)
          data.locks = data.locks.filter((k) => k !== i).map((k) => (k > i ? k - 1 : k))
          active = 0
          mark()
          rows()
        }
        detail.append(del)
      }
      row.append(detail)
      list.append(row)
    }
    list.scrollTop = scroll
    paint()
  }
  modal.showModal()
  return new Promise((resolve) => {
    const observer = new ResizeObserver(paint)
    observer.observe(canvas)
    const finish = (result) => {
      observer.disconnect()
      source.close()
      modal.close()
      resolve(result)
    }
    async function send(action, extra = {}) {
      if (waiting) return
      waiting = true
      status('正在处理…')
      try {
        if (action === 'reopen') await authorize()
        const result = await apiCall(url, { version: data.version, action, ...extra })
        if (result.state !== 'review') return finish(result)
        data = await apiCall(url)
        dirty = false
        rows()
        status('已更新，右列为实测数值')
      } catch (e) {
        status(e.message)
      } finally {
        waiting = false
      }
    }
    el('rdClose').onclick = async () => {
      if (waiting) return
      try {
        if (!done) await apiCall('/api/v3/tasks/' + id + '/actions', { action: 'cancel' })
        finish(null)
      } catch (e) {
        status(e.message)
      }
    }
    modal.oncancel = (e) => {
      e.preventDefault()
    }
    el('rdReport').onclick = () => {
      const a = document.createElement('a')
      a.href = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
      )
      a.download = '重绘复核-' + id.slice(0, 8) + '.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
    }
    el('rdGo').onclick = () => send(done ? 'reopen' : 'generate')
    el('rdReference').onclick = () => send('reference')
    el('rdSolve').onclick = () => send('edit', { dims: data.graph.dims, locks: data.locks })
    el('rdUndo').onclick = () => send('undo')
    el('rdAlign').onclick = () => send('realign')
    el('rdRedo').onclick = () => send('redo')
    el('rdMode').onchange = el('rdFit').onclick = fit
    el('rdAdd').onclick = () => {
      const k = prompt('输入尺寸方向 x、y、aligned、diameter、radius 或 angle', 'x')
      if (!Object.hasOwn(labels, k)) return
      const p = Object.keys(data.graph.points)
      const dim = [k, p[0], p[1] || p[0], 1, ...data.graph.points[p[0]], 1]
      if (k === 'angle') dim.push(p[2])
      active = data.graph.dims.push(dim) - 1
      data.locks.push(active)
      mark()
      rows()
      list.lastChild.querySelector('details').open = true
      list.scrollTop = list.scrollHeight
    }
    el('rdBox').onclick = () => {
      if (dirty) return status('请先重新计算')
      if (data.locks.includes(active)) return status('已锁定，请先解锁并重新计算')
      box = !box
      el('rdMode').value = '原图'
      paint()
      status(box ? '在原图框选第 ' + (active + 1) + ' 条标注文字' : '已退出框选')
    }
    canvas.onwheel = (e) => {
      e.preventDefault()
      const z = Math.max(0.5, Math.min(32, zoom * Math.exp(-e.deltaY * 0.0015)))
      dx = (dx - ((e.offsetX % width) - width / 2)) * (z / zoom) + (e.offsetX % width) - width / 2
      dy = (dy - e.offsetY + canvas.clientHeight / 2) * (z / zoom) + e.offsetY - canvas.clientHeight / 2
      zoom = z
      paint()
    }
    canvas.onpointerdown = (e) => {
      canvas.setPointerCapture(e.pointerId)
      start = { x: e.offsetX, y: e.offsetY, u: e.offsetX, v: e.offsetY, crop: box }
    }
    canvas.onpointermove = (e) => {
      if (!start) return
      if (!start.crop) {
        dx += e.offsetX - start.u
        dy += e.offsetY - start.v
      }
      start.u = e.offsetX
      start.v = e.offsetY
      paint()
    }
    canvas.onpointerup = () => {
      if (start?.crop) {
        const { x, y, u, v } = start
        const rect = [
          Math.max(0, (Math.min(x, u) - ox) / scale),
          Math.max(0, (Math.min(y, v) - oy) / scale),
          Math.min(source.width, (Math.max(x, u) - ox) / scale),
          Math.min(source.height, (Math.max(y, v) - oy) / scale),
        ]
        if (rect[2] - rect[0] > 3 && rect[3] - rect[1] > 3 && !dirty)
          send('reread', { index: active, rect })
        box = false
      }
      start = null
      paint()
    }
    status(data.notice || '选中尺寸查看对应位置 · 实测单位 mm / °')
    rows()
    list.children[active]?.scrollIntoView({ block: 'nearest' })
  })
}
