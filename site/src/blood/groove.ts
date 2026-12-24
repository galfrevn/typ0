// The original plays a song while an arrow key is held. This page does not, so its hooks rest here and the vendored
// chart keeps its own code.
export type ArrowKey = "ArrowLeft" | "ArrowRight"
export const groovePlaying = () => false
export const grooveBeat = () => 0
export const grooveMeters = (): Float32Array | null => null
export const grooveKey = (key: ArrowKey, _repeat: boolean, step: (delta: 1 | -1) => boolean) => { step(key === "ArrowRight" ? 1 : -1) }
export const grooveDetach = (_step: (delta: 1 | -1) => boolean) => {}
export const sampleDance = () => ({ active: false, gain: 0, kick: 0 })
export const useGrooveRack = (_base: unknown, _rows: number): null => null
