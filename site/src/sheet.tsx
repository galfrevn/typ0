// The page's material, after anomalyco/blood's sheet.tsx: the ink filter, the grain, the lockup, the corner and the footer.
import { type CSSProperties, type ReactNode, useEffect, useState, useSyncExternalStore } from "react"
import { isSfxMuted, playSfxIfUnlocked, subscribeSfx, toggleSfxMuted } from "./blood/bloodSfx"
import data from "./data.json"
import { fetchStars } from "./stars"
import { Wave } from "./Wave"

export const SITE = "https://typ0.sh", REPO = "https://github.com/galfrevn/typ0"

// A chart flip stirs the hero's ink. The energy decays with a time constant of 0.6 s.
let energy = 0, at = 0
export function getSheetKineticEnergy(): number {
  if (!energy) return 0
  const now = performance.now()
  energy *= Math.exp(-(now - at) / 600)
  at = now
  return energy < 1e-4 ? energy = 0 : energy
}
export function addSheetKineticImpulse(amount: number): void {
  const e = getSheetKineticEnergy()
  energy = e + (1 - e) * Math.max(0, Math.min(1, amount))
  at = performance.now()
}

export function SheetInk() {
  return <>
    <svg width={0} height={0} className="bs-ink-defs" aria-hidden="true">
      <filter id="bs-ink" x="-6%" y="-6%" width="112%" height="112%" colorInterpolationFilters="sRGB">
        <feTurbulence type="fractalNoise" baseFrequency="0.025 0.0325" numOctaves={2} seed={3} result="n"/>
        <feDisplacementMap in="SourceGraphic" in2="n" scale={1.9} xChannelSelector="R" yChannelSelector="G"/>
      </filter>
      {[7, 19, 31, 43].map((seed, i) =>
        <filter key={seed} id={`bs-stamp-ink${i ? `-${i + 1}` : ""}`} x="-12%" y="-25%" width="124%" height="150%" colorInterpolationFilters="sRGB">
          <feTurbulence type="fractalNoise" baseFrequency="0.055 0.085" numOctaves={2} seed={seed} result="n"/>
          <feDisplacementMap in="SourceGraphic" in2="n" scale={3.4} xChannelSelector="R" yChannelSelector="G"/>
        </filter>)}
    </svg>
    <div className="bs-ink-grain" aria-hidden="true"/>
    <div className="bs-ink-grain bs-ink-paper" aria-hidden="true"/>
  </>
}

export function OutArrow() {
  return <svg className="bs-out" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth={1.5} strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
    <path d="M2.25 9.75 9.5 2.5" vectorEffect="non-scaling-stroke"/>
    <path d="M4.25 2.25H9.75V7.75" vectorEffect="non-scaling-stroke"/>
  </svg>
}

// The name at rest, and the blood type it hides on hover. The drop is Blood's; the letters are Anton's outlines at BLOOD's own
// stretch, so nothing waits for the font. Each part is its width and its outline, 1760 units tall.
const CAP = 1760, DROP_CAPS = 316 / 450.54 + .2
const DROP = "M 494.75 307.36 A 20 20 0 0 1 529.25 307.36 L 648.24 510 A 158 158 0 1 1 375.76 510 Z"
const BLOOD: Part = [4938, "M0 0V-1760H504Q707 -1760 800 -1666Q892 -1573 892 -1358V-1281Q892 -1157 845 -1080Q798 -1003 702 -979Q828 -949 870 -838Q913 -728 913 -569Q913 -398 879 -270Q846 -142 757 -71Q668 0 504 0ZM364 -1097H440Q491 -1097 506 -1135Q521 -1173 521 -1226V-1403Q521 -1488 442 -1488H364ZM401 -310Q545 -310 545 -440V-660Q545 -735 522 -778Q498 -822 432 -822H364V-312Q387 -310 401 -310ZM975 0V-1760H1347V-300H1730V0ZM2223 16Q2000 16 1882 -112Q1764 -239 1764 -480V-1316Q1764 -1542 1881 -1659Q1998 -1776 2223 -1776Q2448 -1776 2565 -1659Q2681 -1542 2681 -1316V-480Q2681 -239 2564 -112Q2446 16 2223 16ZM2226 -308Q2310 -308 2310 -463V-1322Q2310 -1452 2228 -1452Q2135 -1452 2135 -1319V-461Q2135 -379 2156 -344Q2177 -308 2226 -308ZM3202 16Q2979 16 2861 -112Q2743 -239 2743 -480V-1316Q2743 -1542 2860 -1659Q2977 -1776 3202 -1776Q3427 -1776 3544 -1659Q3661 -1542 3661 -1316V-480Q3661 -239 3543 -112Q3425 16 3202 16ZM3205 -308Q3290 -308 3290 -463V-1322Q3290 -1452 3207 -1452Q3114 -1452 3114 -1319V-461Q3114 -379 3136 -344Q3157 -308 3205 -308ZM3723 0V-1760H4234Q4435 -1760 4537 -1654Q4638 -1549 4638 -1346V-522Q4638 -272 4546 -136Q4453 0 4222 0ZM4097 -311H4161Q4264 -311 4264 -405V-1313Q4264 -1401 4239 -1426Q4214 -1452 4138 -1452H4097Z"]
const TYP: Part = [2711, "M221 0V-1422H0V-1760H814V-1422H593V0ZM1125 0V-579L828 -1760H1197L1300 -1164L1404 -1760H1772L1476 -579V0ZM1806 0V-1760H2297Q2452 -1760 2542 -1695Q2632 -1630 2671 -1510Q2711 -1390 2711 -1224Q2711 -1064 2678 -946Q2645 -827 2561 -762Q2477 -697 2323 -697H2171V0ZM2171 -1013H2193Q2296 -1013 2319 -1068Q2343 -1123 2343 -1230Q2343 -1330 2320 -1384Q2297 -1439 2213 -1439H2171Z"]
const E: Part = [1068, "M62 0V-1760H806V-1420H440V-1077H791V-746H440V-343H830V0Z"]
const ZERO: Part = [1047, "M555 16Q319 16 190 -109Q62 -234 62 -469V-1263Q62 -1511 184 -1644Q306 -1776 555 -1776Q804 -1776 926 -1644Q1047 -1511 1047 -1263V-469Q1047 -234 919 -109Q791 16 555 16ZM555 -308Q598 -308 622 -345Q647 -382 647 -428V-1297Q647 -1359 632 -1406Q618 -1452 555 -1452Q491 -1452 477 -1406Q463 -1359 463 -1297V-428Q463 -382 487 -345Q512 -308 555 -308ZM450 -770 660 -1210V-960L450 -520Z"]
type Part = readonly [width: number, path: string]

const Letters = ({ part: [width, path], className = "" }: { part: Part; className?: string }) =>
  <svg className={`bs-lockup-word ${className}`} viewBox={`0 -${CAP} ${width} ${CAP}`} style={{ aspectRatio: `${width} / ${CAP}` }} fill="currentColor" aria-hidden="true"><path d={path}/></svg>

const Hidden = ({ caps, children }: { caps: number; children: ReactNode }) =>
  <span className="lockup-hidden" style={{ "--caps": caps } as CSSProperties}>{children}</span>

export function Lockup() {
  const caps = DROP_CAPS + (BLOOD[0] + TYP[0] + E[0] + ZERO[0]) / CAP
  return <div className="bs-lockup" role="img" aria-label="typ0, as in Blood Type 0" tabIndex={0} style={{ "--bs-lockup-caps": caps.toFixed(3) } as CSSProperties}
    onPointerEnter={() => playSfxIfUnlocked("drop")}>
    <Hidden caps={DROP_CAPS + BLOOD[0] / CAP}>
      <svg className="lockup-drop" viewBox="354 297.48 316 450.54" fill="currentColor" aria-hidden="true"><path d={DROP}/></svg>
      <Letters part={BLOOD}/>
    </Hidden>
    <Letters part={TYP}/>
    <Hidden caps={E[0] / CAP}><Letters part={E}/></Hidden>
    <Letters part={ZERO} className="lockup-zero bs-lockup-drop"/>
  </div>
}

const starKey = "github-stars"
function savedStars() {
  try {
    const saved = JSON.parse(localStorage.getItem(starKey) || "null")
    if (Number.isSafeInteger(saved?.count) && saved.count >= 0 && Number.isFinite(saved.time) && saved.time <= Date.now()) {
      return { count: saved.count as number, time: saved.time as number }
    }
  } catch {}
  return { count: data.stars, time: 0 }
}

function Corner() {
  const muted = useSyncExternalStore(subscribeSfx, isSfxMuted, () => false)
  const [stars] = useState(savedStars)
  useEffect(() => {
    // Refresh for the next visit without changing the visible counter.
    if (Date.now() - stars.time < 900_000) return
    fetchStars(data.comparison.agents[0].name).then(count => {
      if (count !== undefined) localStorage.setItem(starKey, JSON.stringify({ count, time: Date.now() }))
    }).catch(() => {})
  }, [stars])
  return <div className="bs-corner">
    <a className="bs-corner-btn repo-link" href={REPO} aria-label={`GitHub, ${stars.count} stars`}>
      <span className="repo-name">GitHub</span>
      <svg width="15" height="15" viewBox="0 0 16 16" aria-hidden="true" fill="currentColor">
        <path d="M8 0.5 10.3 5.3 15.6 6 11.8 9.7 12.7 15 8 12.5 3.3 15 4.2 9.7.4 6 5.7 5.3Z"/>
      </svg>
      <span className="repo-stars">{stars.count.toLocaleString("en-US")}</span>
    </a>
    <span className="bs-corner-rule" aria-hidden="true"/>
    <button type="button" className="bs-corner-btn" data-muted={muted ? "" : undefined} aria-pressed={!muted}
      aria-label={muted ? "Unmute sound effects" : "Mute sound effects"} title={muted ? "Sound off (click to enable)" : "Sound on (click to mute)"}
      onClick={() => { toggleSfxMuted() }}>
      <svg viewBox="0 0 16 16" width={15} height={15} fill="none" stroke="currentColor" strokeWidth={1.35} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M2.5 6.2h2.6L8.5 3.4v9.2L5.1 9.8H2.5z"/>
        {muted ? <path d="M11 6.2l3 3.6M14 6.2l-3 3.6"/> : <><path d="M10.8 5.9a2.8 2.8 0 0 1 0 4.2"/><path d="M12.7 4.2a5.2 5.2 0 0 1 0 7.6"/></>}
      </svg>
    </button>
  </div>
}

export const Masthead = () => <nav className="masthead" aria-label="Main">
  <Lockup/>
  <a href="#try">try it</a>
  <a href="#bench">benchmarks</a>
  <a href="#fits">features</a>
  <a href="./ports/">will it run?</a>
  <Corner/>
</nav>

export function Footer({ name, version }: { name: string; version: string }) {
  return <footer className="site-footer">
    <Wave text=" git clone git switch -c fix /help /model /diff /undo /redo /compact /fork git status git add git commit git push gh pr create gh pr review gh pr merge ">
      <a className="to-top" href="#top">
        <svg width="76" height="72" viewBox="0 0 19 18" shapeRendering="crispEdges" aria-hidden="true">
          <path fill="#ff4258" d="M7 0h3v2H7zM8 2h1v2H8zM4 4h9v1h2v2h1v6h-2v2H4v-1H2V7h1V5h1z"/>
          <path fill="#d51a37" d="M3 8h1V6h2V5h7v1h2v1h1v6h-2v2H4v-1H3z"/>
          <path fill="#890e25" d="M2 12h2v1h10v-1h2v2h-2v1h-1v2h-2v-2H7v2H5v-2H4v-1H2z"/>
          <path fill="#ff4258" d="M4 17h4v1H4zM11 17h4v1h-4zM0 10h2v3H0zM16 9h2v3h-2zM17 8h2v2h-2z"/>
          <path fill="#180e12" d="M5 7h10v5H5z"/>
          <path fill="#fff3e9" d="M7 8h2v3H7zM12 8h2v3h-2z"/>
        </svg>
        <span>back to top ↑</span>
      </a>
    </Wave>
    <div className="footer-links">
      <div className="footer-about">
        <a className="footer-brand" aria-label={name} href="#top">
          <Letters part={TYP}/><Letters part={ZERO}/>
        </a>
        <p>Made by <a href="https://github.com/galfrevn">@galfrevn</a> and <a href={`${REPO}/graphs/contributors`}>contributors</a>.</p>
        <p><a href={`${REPO}/releases`}>v{version}</a> · <a href={`${REPO}/blob/HEAD/LICENSE`}>Apache-2.0</a></p>
      </div>
      <nav aria-label="Project">
        <h2>Project</h2>
        <a href={`${REPO}#quick-start`}>Quick start <OutArrow/></a>
        <a href="./ports/">Will it run?</a>
        <a className="play-sonar" href="/play/"><span aria-hidden="true">▶</span> Play Sonar</a>
        <a href={REPO}>Source code <OutArrow/></a>
        <a href={`${REPO}/releases`}>Releases <OutArrow/></a>
      </nav>
      <nav aria-label="Community">
        <h2>Community</h2>
        <a href={`${REPO}/issues`}>Report an issue <OutArrow/></a>
        <a href={`${REPO}/blob/HEAD/CONTRIBUTING.md`}>Contribute <OutArrow/></a>
        <a href={`${REPO}#sponsor`}>Sponsor <OutArrow/></a>
      </nav>
    </div>
  </footer>
}

/** True once the element has come near the screen. */
export function useNear(ref: { current: Element | null }, margin = "300px") {
  const [near, set] = useState(false)
  useEffect(() => {
    if (!ref.current) return
    const io = new IntersectionObserver(([e]) => { if (e?.isIntersecting) { set(true); io.disconnect() } }, { rootMargin: margin })
    io.observe(ref.current)
    return () => io.disconnect()
  }, [])
  return near
}
