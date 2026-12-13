import { useEffect, useRef, useState } from 'react'
import { easeOutCubic, prefersReducedMotion } from '../components/vectorMath'

export function useAnimatedNumber(target: number, durationMs = 550): number {
  const [display, setDisplay] = useState(target)
  const prevRef = useRef(target)

  useEffect(() => {
    if (prefersReducedMotion() || !Number.isFinite(target)) {
      prevRef.current = target
      setDisplay(target)
      return
    }
    const startVal = prevRef.current
    if (startVal === target) return

    let rafId = 0
    const t0 = performance.now()

    const tick = (now: number) => {
      const progress = Math.min(1, (now - t0) / durationMs)
      const val = startVal + (target - startVal) * easeOutCubic(progress)
      setDisplay(val)
      if (progress < 1) {
        rafId = requestAnimationFrame(tick)
      } else {
        prevRef.current = target
      }
    }

    rafId = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(rafId)
  }, [target, durationMs])

  return display
}
