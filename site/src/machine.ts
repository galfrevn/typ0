import { advance } from "./blood/Spring"
import { portal } from "./portal"
import { computer } from "./computer"
import { playSfx } from "./blood/bloodSfx"
import { beat, machineSound } from "./machineSound"

const vertex = `#version 300 es
void main() {
  vec2 p=vec2(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.);
  gl_Position=vec4(p,0.,1.);
}`

function program(gl: WebGL2RenderingContext, fragment: string) {
  const shader = gl.createProgram()!
  for (const [type, code] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) {
    const part = gl.createShader(type)!
    gl.shaderSource(part, code)
    gl.compileShader(part)
    gl.attachShader(shader, part)
    gl.deleteShader(part)
  }
  gl.linkProgram(shader)
  if (!gl.getProgramParameter(shader, gl.LINK_STATUS)) {
    throw Error(gl.getAttachedShaders(shader)?.map(s => gl.getShaderInfoLog(s)).join(" ") || gl.getProgramInfoLog(shader)!)
  }
  const locations = new Map<string, WebGLUniformLocation>()
  const uniform = (name: string) => {
    if (!locations.has(name)) locations.set(name, gl.getUniformLocation(shader, name)!)
    return locations.get(name)!
  }
  return { shader, uniform }
}

const clamp = (x: number) => Math.max(0, Math.min(1, x))
const still = matchMedia("(prefers-reduced-motion: reduce)")

// The glass canvas is still inside the hero when the first strikes arrive.
function edgeStorm(x: number, y: number) {
  const canvas = document.createElement("canvas")
  canvas.className = "storm"
  canvas.setAttribute("aria-hidden","true")
  const w = innerWidth, h = innerHeight
  const ratio = Math.min(devicePixelRatio,Math.sqrt(1500000/(w*h)))
  canvas.width = Math.round(w*ratio)
  canvas.height = Math.round(h*ratio)
  const ctx = canvas.getContext("2d")!
  ctx.scale(ratio,ratio)
  ctx.lineJoin = "round"
  document.body.append(canvas)

  // Fixed paths let the bright leading edge travel inwards before fading.
  const bolts = Array.from({length:22}, (_,i) => {
    const side = i%4
    const u = .08+.84*Math.random()
    const sx = side===0 ? 0 : side===2 ? w : w*u
    const sy = side===1 ? h : side===3 ? 0 : h*u
    const dx = (i<18 ? x : w/2)-sx, dy = (i<18 ? y : h/2)-sy
    const length = Math.min(Math.hypot(dx,dy)*.57,Math.min(w,h)*(.34+.27*Math.random()))
    const angle = Math.atan2(dy,dx)+.44*(Math.random()-.5)
    const main = new Path2D(), forks = new Path2D()
    main.moveTo(0,0)
    let offset = 0
    for (let j=1; j<=48; j++) {
      const a = length*(j+.92*(Math.random()-.5))/48
      offset = .84*offset+length*.065*(Math.random()-.5)
      if (j===40) forks.moveTo(a,offset)
      if (j<=40) main.lineTo(a,offset)
      else forks.lineTo(a,offset)
      if (j===9 || j===22 || j===34) {
        forks.moveTo(a,offset)
        const spread = (Math.random()<.5 ? -1 : 1)*length*(.012+.014*Math.random())
        for (let k=1; k<=9; k++) {
          forks.lineTo(a+length*k*.022,offset+spread*k+length*.05*(Math.random()-.5))
        }
      }
    }
    return {sx,sy,angle,length,main,forks}
  })
  const sparks = Array.from({length:Math.min(150,Math.round(w/7))}, () => ({
    angle:Math.random()*Math.PI*2, phase:Math.random(), speed:.55+.6*Math.random(),
  }))
  const reach = Math.hypot(w,h)*.8
  let last = -1
  return {
    move(t: number) {
      if (t>=11.5) {
        if (canvas.isConnected) canvas.remove()
        return
      }
      if (t-last<.022) return
      last=t
      ctx.clearRect(0,0,w,h)
      const step = Math.floor(t/beat)
      for (let i=Math.max(0,step-1); i<=step && i<bolts.length; i++) {
        const age = t-i*beat
        const b = bolts[i]
        const light = (1-clamp((age-.13)/.72))**2*(.72+.28*clamp(t/6))
        ctx.save()
        ctx.translate(b.sx,b.sy)
        ctx.rotate(b.angle)
        ctx.beginPath()
        ctx.rect(-3,-b.length,b.length*clamp(age/.12)+3,2*b.length)
        ctx.clip()
        ctx.strokeStyle = "#ff2024"
        ctx.globalAlpha = light*.16
        ctx.lineWidth = 13
        ctx.stroke(b.main)
        ctx.globalAlpha = light*.48
        ctx.lineWidth = 5
        ctx.stroke(b.main)
        ctx.lineWidth = 2
        ctx.stroke(b.forks)
        ctx.strokeStyle = "#fff1cd"
        ctx.globalAlpha = light
        ctx.lineWidth = 1.7
        ctx.stroke(b.main)
        ctx.lineWidth = .8
        ctx.stroke(b.forks)
        ctx.restore()
      }
      if (t>=9.25) return
      const strength = clamp(t/.45)*clamp((9.25-t)/.7)
      for (const p of sparks) {
        const u = (t*p.speed+p.phase)%1
        const radius = reach*(1-u)**2
        const angle = p.angle+u*u*2.25
        const tail = .009+.015*u
        const outer = reach*(1-u+tail)**2
        const back = angle-4.5*u*tail
        ctx.globalAlpha = strength*Math.sin(Math.PI*u)*.78
        ctx.strokeStyle = p.speed>.9 ? "#ff443c" : "#ffdeb0"
        ctx.lineWidth = p.speed*1.8
        ctx.beginPath()
        ctx.moveTo(x+radius*Math.cos(angle),y+radius*Math.sin(angle))
        ctx.lineTo(x+outer*Math.cos(back),y+outer*Math.sin(back))
        ctx.stroke()
      }
    },
    reset: () => canvas.remove(),
  }
}

function debris(x: number, y: number) {
  const restore: (() => void)[] = []
  const title = document.querySelector(".hero-title")!
  const letters: HTMLElement[] = []
  const walker = document.createTreeWalker(title, NodeFilter.SHOW_TEXT)
  const nodes: Node[] = []
  while (walker.nextNode()) nodes.push(walker.currentNode)
  for (const node of nodes) {
    if (node.parentElement!.matches("em")) {
      letters.push(node.parentElement!)
      continue
    }
    const group = document.createElement("span")
    group.style.display = "contents"
    for (const char of node.textContent!) {
      if (char === " ") { group.append(char); continue }
      const letter = document.createElement("span")
      letter.style.display = "inline-block"
      letter.textContent = char
      group.append(letter)
      letters.push(letter)
    }
    node.parentNode!.replaceChild(group, node)
    restore.push(() => group.replaceWith(node))
  }

  const targets = [...letters.reverse(), ...document.querySelectorAll<HTMLElement>(
    ".hero-kicker,.masthead > a,.masthead .bs-lockup,.community > *,.hero-actions p,.try-link,.bs-install-bar,.start-pages,.start-hosts,.bs-hero .wave a"
  )]
  const pieces = targets.flatMap((el, i) => {
    const r = el.getBoundingClientRect()
    if (!r.width || !r.height || r.top > innerHeight || r.bottom < 0) return []
    const dx = r.left + r.width/2 - x, dy = r.top + r.height/2 - y
    const distance = Math.min(1, Math.hypot(dx, dy) / innerWidth)
    const phase = Math.random()*Math.PI*2
    const spin = Math.sin(phase)
    const delay = i < letters.length ? Math.max(0,i*.17+spin*.15) : .62+distance*3.1+Math.random()*1.72
    const duration = 1.35 + distance*.8 + Math.random()*.65
    const frames = Array.from({ length: 41 }, (_, j) => {
      const t = j / 40, pull = t*t*(3-2*t)
      const tug = Math.sin(Math.PI*t)*(1-t)
      const wobble = tug*Math.sin(phase+t*13)
      const turn = dy > Math.abs(dx)*.65 ? 1 : -1
      const a = turn*pull*(.54+pull**3*1.52)+tug*.52*spin+.095*wobble
      const radius = (1-pull)*(1+.11*wobble+.06*tug)
      const sx = (dx*Math.cos(a)-dy*Math.sin(a))*radius - dx
      const sy = (dy*Math.cos(a)+dx*Math.sin(a))*radius - dy
      return {
        translate: sx+"px "+sy+"px", rotate: (a*(1+i%3*.42)+spin*pull*2.4+wobble*.54)+"rad",
        scale: (1-pull*.73-t**12*.27)+" "+(1-pull),
        filter: "brightness("+(1+.96*pull)+")",
      }
    })
    return [{ el, frames, delay, duration }]
  })
  const motions = pieces.map(({el, frames, delay, duration}) => {
    const animation = el.animate(frames, { duration: duration*1000, delay: delay*1000, fill:"forwards", composite:"add" })
    animation.pause()
    restore.push(() => animation.cancel())
    return { animation, delay, end: delay + duration }
  })
  const storm = edgeStorm(x,y)
  restore.push(storm.reset)
  let stream: ReturnType<typeof waveStream> | undefined
  let done = false
  return {
    move(seconds: number) {
      storm.move(seconds)
      if (done && seconds >= 9.2) return
      done = seconds >= 9.2
      if (!stream && seconds >= 5) {
        stream = waveStream(x,y)
        restore.push(stream.reset)
      }
      stream?.move(seconds-5)
      for (const {animation, delay, end} of motions) {
        const time = 1000 * Math.min(end, Math.max(delay, seconds))
        if (animation.currentTime !== time) animation.currentTime = time
      }
    },
    reset: () => restore.forEach(fn => fn()),
  }
}

// Feed the crest into the glass strip by strip without touching the live wave.
function waveStream(x: number, y: number) {
  const wave = document.querySelector<HTMLCanvasElement>(".bs-hero .wave canvas")!
  const r = wave.getBoundingClientRect()
  const headline = document.querySelector<HTMLElement>(".headline")!
  const top = headline.getBoundingClientRect().top
  headline.style.setProperty("--glass",x+"px "+(y-top)+"px")
  const strips: HTMLCanvasElement[] = []
  if (r.top < innerHeight) {
    for (let left = 0; left < r.width; left+=32) {
      const slice = document.createElement("canvas")
      slice.setAttribute("aria-hidden","true")
      const ratio = wave.width/r.width
      slice.width = Math.round(Math.min(32,r.width-left)*ratio)
      slice.height = wave.height
      slice.getContext("2d")!.drawImage(wave,-left*ratio,0)
      slice.style.cssText = "left:"+left+"px;width:"+slice.width/ratio+"px"
      strips.push(slice)
    }
    wave.parentElement!.append(...strips)
    wave.style.visibility = "hidden"
  }
  return {
    move(t: number) {
      const sky = clamp((t-1.45)/2.5)
      const rest = 1-sky*sky*(3-2*sky)
      headline.style.setProperty("--sky",String(rest))
      headline.style.setProperty("--horizon",String(rest*rest))
      strips.forEach((slice,i) => {
        const dx = x-r.left-i*32-16, dy = y-r.top-r.height/2
        const phase = i*2.4
        const u = clamp((t-1.82*Math.abs(dx)/r.width-.21*(1+Math.sin(phase)))/1.84)
        const k = u*u*(3-2*u)
        const arc = Math.sin(u*Math.PI)
        const drift = arc*Math.min(94,r.width*.09)
        const sx = dx*k+drift*Math.sin(phase+u*5)
        const sy = dy*k+arc*Math.abs(dx)*.19+drift*Math.cos(phase)
        slice.style.transform = "translate("+sx+"px,"+sy+"px) rotate("+(-u*dx*.085+arc*41*Math.sin(phase))+"deg) scale("+(1-k)+")"
      })
    },
    reset() {
      for (const key of ["--glass","--sky","--horizon"]) headline.style.removeProperty(key)
      strips.forEach(slice => slice.remove())
      wave.style.removeProperty("visibility")
    },
  }
}

function createScreen(image: HTMLImageElement, canvas = document.createElement("canvas")) {
  canvas.setAttribute("aria-hidden", "true")
  const gl = canvas.getContext("webgl2", { premultipliedAlpha:false, antialias:false, depth:false })
  if (!gl) return
  const {shader, uniform} = program(gl, computer+portal)
  gl.useProgram(shader)
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture())
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true)
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image)
  return { canvas, gl, uniform }
}

type Display = NonNullable<ReturnType<typeof createScreen>>

function mount(orbit: HTMLElement, display: Display) {
  const {gl, canvas, uniform} = display
  const ratio = Math.min(2, devicePixelRatio)
  const w = Math.round(orbit.clientWidth*ratio), h = Math.round(orbit.clientHeight*ratio)
  if (canvas.width !== w) canvas.width = w
  if (canvas.height !== h) canvas.height = h
  gl.viewport(0,0,w,h)
  gl.uniform2f(uniform("resolution"),w,h)
  gl.uniform3f(uniform("camera"),w/2,h/2,w/280)
  gl.uniform1f(uniform("posterAlpha"),1)
  for (const name of ["time","press","boot","intake","pulse","face","dive","blackout"]) gl.uniform1f(uniform(name),0)
  canvas.style.removeProperty("opacity")
  canvas.className = ""
  if (canvas.parentElement !== orbit) orbit.append(canvas)
}

export async function machine(power: HTMLButtonElement) {
  const orbit = power.parentElement!
  const image = new Image()
  image.src = "./orbit.webp"
  await image.decode()
  let display = createScreen(image)
  if (!display) return
  const canvas = display.canvas
  let pitch = {x:0, v:0}, yaw = pitch
  let x = 0, y = 0, frame = 0, last = 0, clock = 0
  let tracking = false, visible = false
  let active: (() => void) | undefined

  function draw(now: number) {
    const {gl, uniform} = display!
    const dt = last ? Math.min(.08, (now-last)/1000) : 0
    if (!still.matches) {
      frame = requestAnimationFrame(draw)
      if (last && dt < (tracking ? .014 : .032)) return
      clock += dt
    }
    last = now
    const drift = !tracking && !still.matches
    const pan = drift ? .042*Math.sin(clock*1.04) : x
    const nod = drift ? .024*Math.sin(clock*1.42) : y
    yaw = advance(yaw.x,yaw.v,pan,dt,.45)
    pitch = advance(pitch.x,pitch.v,nod,dt,.45)
    gl.uniform1f(uniform("drift"),still.matches ? 0 : clock)
    gl.uniform2f(uniform("tilt"),yaw.x,pitch.x)
    gl.drawArrays(gl.TRIANGLES,0,3)
  }
  function refresh() {
    cancelAnimationFrame(frame)
    if (!display || display.gl.isContextLost() || active || document.hidden || !visible) return
    mount(orbit,display)
    last = 0
    draw(performance.now())
  }
  function leave() {
    tracking = false
    x = y = 0
  }
  function cancel() { active?.() }
  function push() {
    if (active || !display || display.gl.isContextLost()) return
    if (!canvas.isConnected) mount(orbit,display)
    cancelAnimationFrame(frame)
    power.toggleAttribute("data-down", true)
    playSfx("power")
    active = sequence(orbit,display,yaw.x,pitch.x,clock,elapsed => {
      if (!still.matches) clock += elapsed
      active = undefined
      power.removeAttribute("data-down")
      refresh()
    })
  }
  function release() {
    power.removeAttribute("data-down")
    if (!orbit.classList.contains("portal")) cancel()
  }
  orbit.onpointermove = e => {
    if (e.pointerType !== "mouse" || active || still.matches) return
    tracking = true
    const r = orbit.getBoundingClientRect()
    const u = (e.clientX-r.left)/r.width, v = (e.clientY-r.top)/r.height
    const amount = clamp((Math.hypot(u-.547,(v-.748)*.54)-.05)*7)
    x = (u-.5)*.18*amount
    y = (.5-v)*.13*amount
  }
  orbit.onpointerleave = leave
  power.onpointerdown = e => {
    if (!e.isPrimary || e.button || active) return
    if (e.pointerType === "touch") e.preventDefault()
    power.setPointerCapture(e.pointerId)
    push()
  }
  power.onpointerup = power.onpointercancel = power.onlostpointercapture = release
  power.onkeydown = e => {
    if (e.key !== " " && e.key !== "Enter") return
    e.preventDefault()
    if (!e.repeat) push()
  }
  power.onkeyup = e => { if (e.key === " " || e.key === "Enter") release() }
  power.onblur = release
  power.oncontextmenu = e => e.preventDefault()
  // iOS can start text selection even after pointer capture.
  power.addEventListener("touchstart", e => e.preventDefault(), { passive:false })
  window.addEventListener("keydown", e => { if (e.key === "Escape") cancel() })
  for (const event of ["blur", "resize", "scroll", "pagehide"]) window.addEventListener(event, cancel)
  document.addEventListener("visibilitychange", cancel)
  still.addEventListener("change", () => {
    leave()
    pitch = yaw = {x:0,v:0}
    cancel()
    refresh()
  })
  document.addEventListener("visibilitychange", refresh)
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting
    if (!visible) leave()
    refresh()
  }).observe(orbit)
  new ResizeObserver(refresh).observe(orbit)
  canvas.addEventListener("webglcontextlost", e => {
    e.preventDefault()
    power.hidden = true
    cancel()
    cancelAnimationFrame(frame)
    canvas.remove()
  })
  canvas.addEventListener("webglcontextrestored", () => {
    display = createScreen(image,canvas)
    power.hidden = !display
    refresh()
  })
  power.hidden = false
}

function sequence(orbit: HTMLElement, display: Display, yaw: number, pitch: number, clock: number, done: (elapsed: number) => void) {
  const started = performance.now()
  const {canvas, gl, uniform} = display
  const quiet = still.matches
  const hold = 6
  const audio = machineSound(hold)
  const r = orbit.getBoundingClientRect()
  const smooth = (t: number) => { const u = clamp(t); return u*u*(3-2*u) }
  let objects: ReturnType<typeof debris> | undefined
  let frame = 0, timer = 0, running = false, flying = false
  const idle = getComputedStyle(orbit).transform
  function restore() {
    objects?.reset()
    objects = undefined
    orbit.classList.remove("portal")
    orbit.style.removeProperty("transform")
    orbit.style.removeProperty("opacity")
  }
  function finish() {
    clearTimeout(timer)
    cancelAnimationFrame(frame)
    audio.stop()
    if (!running && !document.hidden) playSfx("release")
    restore()
    if (flying) canvas.remove()
    done((performance.now()-started)/1000)
  }
  function fly(t: number) {
    if (!flying) {
      flying = true
      gl.uniform1f(uniform("posterAlpha"),0)
      orbit.style.opacity = "0"
      canvas.className = "flight"
      document.body.append(canvas)
      const ratio = Math.min(devicePixelRatio,Math.sqrt(1150000/(innerWidth*innerHeight)))
      canvas.width = Math.round(innerWidth*ratio)
      canvas.height = Math.round(innerHeight*ratio)
      gl.viewport(0,0,canvas.width,canvas.height)
      gl.uniform2f(uniform("resolution"),canvas.width,canvas.height)
    }
    const face = smooth((t-9.25)/1.25)
    const zoom = clamp((t-10.5)/2.15)
    const ratio = canvas.width/innerWidth
    const size = Math.min(innerWidth,innerHeight)
    const width = r.width*(1-face)+face*size*1.14
    const x = (r.left+r.width*.5)*(1-face)+face*innerWidth*.5
    const y = (r.top+r.height*.5)*(1-face)+face*innerHeight*.5
    gl.uniform3f(uniform("camera"),x*ratio,canvas.height-y*ratio,width*ratio/280*Math.exp(zoom*zoom*2.46))
    gl.uniform2f(uniform("tilt"),.41*face,.105*face)
    gl.uniform1f(uniform("face"),face)
    gl.uniform1f(uniform("dive"),smooth((t-12.02)/.82))
    gl.uniform1f(uniform("blackout"),smooth((t-13.83)/.45))
    if (t>=14.3) {
      if (objects) restore()
      canvas.style.opacity = String(1-smooth((t-14.3)/.8))
    }
  }
  function ingest(t: number, pulse: number) {
    objects?.move(t)
    const pressure = (.32*smooth(t/.45)+.68*smooth(t/7.8))*(1-smooth((t-8.55)/.7))
    const shock = pressure*(.46+.54*pulse)
    if (t>=9.25) return fly(t)
    const shake = Math.min(8,r.width*.021)*shock
    const x = shake*(Math.sin(t*72)+.45*Math.cos(t*113))
    const y = shake*(Math.sin(t*87)+.23*Math.sin(t*129))
    const roll = 2.5*shock*Math.sin(t*47)
    orbit.style.setProperty("transform",(idle==="none" ? "" : idle)+" translate("+x+"px,"+y+"px) rotate("+roll+"deg)","important")
    gl.uniform1f(uniform("posterAlpha"),1-smooth((t-8.4)/.85))
    gl.uniform2f(uniform("tilt"),.045*shock*Math.sin(t*35),.03*shock*Math.cos(t*41))
  }
  function tick(now: number) {
    const elapsed = Math.max(0,(now-started)/1000)
    const t = elapsed-hold
    if (gl.isContextLost() || t>=15.1) return finish()
    const pulse = quiet || elapsed<beat ? 0 : Math.exp(-7*((elapsed/beat)%1))
    if (t>=0 && !running) {
      running = true
      orbit.classList.add("portal")
      if (!quiet) {
        objects = debris(r.left+r.width*.427,r.top+r.height*.428)
        audio.start()
      }
    }
    if (running && !quiet) ingest(t,pulse)
    else {
      const ease = 1-smooth(elapsed/.32)
      gl.uniform2f(uniform("tilt"),yaw*ease,pitch*ease)
    }
    gl.uniform1f(uniform("intake"),quiet ? Number(running) : clamp(t/.74))
    gl.uniform1f(uniform("pulse"),pulse)
    gl.uniform1f(uniform("drift"),quiet ? 0 : clock+elapsed)
    gl.uniform1f(uniform("time"),quiet ? 1 : elapsed)
    gl.uniform1f(uniform("boot"),quiet ? 0 : clamp((elapsed-.48)/(hold-.48)))
    gl.uniform1f(uniform("press"),quiet ? 1 : clamp(elapsed/.09))
    gl.drawArrays(gl.TRIANGLES,0,3)
    if (!quiet) frame = requestAnimationFrame(tick)
    else if (running) timer = window.setTimeout(finish,2500)
    else timer = window.setTimeout(() => tick(performance.now()),-t*1000)
  }
  tick(started)
  return finish
}
