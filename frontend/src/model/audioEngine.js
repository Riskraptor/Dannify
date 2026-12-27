// The sound path: what happens to the audio between the file and the speakers.
//
//   deck A ─ norm ─ fade ─┐
//                         ├─ headphones ─ equalizer ─ preamp ─┬─ dry ──┬─ balance ─ mono ─ volume ─ limiter ─ out
//   deck B ─ norm ─ fade ─┘                                   └─ reverb ┘
//
// Two decks, so one song can fade into the next (crossfade) or start the
// instant the last one stops (gapless). Each deck has its own level for
// evening out loudness ("norm") and its own fade. After they meet: the
// headphones' correction (AutoEq), the equalizer (bass, fifteen bands,
// treble), the pre-amp that makes room for their boosts, a reverb for the
// remixes, the listener's volume, and a limiter for any peak left over.
//
// The filters themselves are worked out elsewhere (eqDesign.js, mixer.js):
// here each stage is told its filters and sets them. A stage that is flat is
// left out of the path, so it costs nothing at all.
//
// Without Web Audio (a test, or a browser that refuses it) the engine says
// so and the player falls back to setting the element's own volume, exactly
// as it always did.

const dbToGain = (db) => Math.pow(10, db / 20)
const STAGES = ['headphones', 'eq']

/** An equal-power curve from *from* to *to*, for a fade that does not dip. */
export function fadeCurve(from, to, steps = 64) {
  const out = new Float32Array(steps)
  for (let i = 0; i < steps; i++) {
    const x = i / (steps - 1)
    // cos/sin quarter waves: at the crossover both decks are at -3 dB, so the
    // sum stays level instead of dropping in the middle.
    const w = to > from ? Math.sin((x * Math.PI) / 2) : Math.cos((x * Math.PI) / 2)
    out[i] = to > from ? from + (to - from) * w : to + (from - to) * w
  }
  return out
}

// A room's echo, made rather than fetched: noise that dies away, darker as
// it does, a little different in each ear.
function roomEcho(ctx, seconds = 2.6) {
  const rate = ctx.sampleRate || 48000
  const n = Math.floor(rate * seconds)
  const gap = Math.floor(rate * 0.018)
  const buf = ctx.createBuffer(2, n, rate)
  for (let c = 0; c < 2; c++) {
    const d = buf.getChannelData(c)
    let low = 0
    for (let i = gap; i < n; i++) {
      const t = i / n
      low += (Math.random() * 2 - 1 - low) * (0.7 - 0.55 * t)
      d[i] = low * Math.pow(1 - t, 3.2)
    }
  }
  return buf
}

export function createEngine(Ctx = typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext)) {
  if (!Ctx) return { available: false }
  let ctx
  try {
    ctx = new Ctx({ latencyHint: 'playback' })
  } catch {
    return { available: false }
  }

  const input = ctx.createGain() // where the decks meet
  const preamp = ctx.createGain()
  const dry = ctx.createGain()
  // Left and right, and both in one: for one earbud, or one ear.
  const balance = typeof ctx.createStereoPanner === 'function' ? ctx.createStereoPanner() : null
  const mono = ctx.createGain()
  try {
    mono.channelCountMode = 'explicit'
    mono.channelInterpretation = 'speakers'
    mono.channelCount = 2
  } catch {
    // a context that cannot: stereo it stays
  }
  const volume = ctx.createGain()
  const limiter = ctx.createDynamicsCompressor()
  // What is coming out, for the mixer's picture of it. Read only while the
  // mixer is open; it costs next to nothing otherwise.
  const analyser = typeof ctx.createAnalyser === 'function' ? ctx.createAnalyser() : null
  if (analyser) {
    analyser.fftSize = 4096
    analyser.smoothingTimeConstant = 0.82
    analyser.minDecibels = -100
    analyser.maxDecibels = -20
  }
  limiter.threshold.value = -1
  limiter.knee.value = 0
  limiter.ratio.value = 20
  limiter.attack.value = 0.003
  limiter.release.value = 0.25

  const post = balance || mono
  preamp.connect(dry)
  dry.connect(post)
  if (balance) balance.connect(mono)
  mono.connect(volume)
  volume.connect(limiter)
  limiter.connect(ctx.destination)
  if (analyser) limiter.connect(analyser)

  const now = () => ctx.currentTime

  function setParam(param, value, smooth = 0.02) {
    try {
      param.cancelScheduledValues(now())
      param.setTargetAtTime(value, now(), smooth)
    } catch {
      param.value = value
    }
  }
  function setNow(param, value) {
    try {
      param.cancelScheduledValues(now())
      param.setValueAtTime(value, now())
    } catch {
      param.value = value
    }
  }

  // Each stage: a chain of filters, made as they are first needed, and in the
  // path only while one of them does something.
  const stages = Object.fromEntries(STAGES.map((name) => [name, { nodes: [], inPath: false, leave: 0, swap: 0 }]))

  function rewire() {
    const cut = (node) => {
      try {
        node.disconnect()
      } catch {
        // not connected
      }
    }
    cut(input)
    for (const name of STAGES) if (stages[name].nodes.length) cut(stages[name].nodes[stages[name].nodes.length - 1])
    let at = input
    for (const name of STAGES) {
      const s = stages[name]
      if (!s.inPath) continue
      at.connect(s.nodes[0])
      at = s.nodes[s.nodes.length - 1]
    }
    at.connect(preamp)
  }
  rewire()

  function grow(s, n) {
    let added = false
    while (s.nodes.length < n) {
      const f = ctx.createBiquadFilter()
      f.type = 'peaking'
      f.gain.value = 0
      const tail = s.nodes[s.nodes.length - 1]
      if (tail) {
        try {
          tail.disconnect()
        } catch {
          // not connected
        }
        tail.connect(f)
      }
      s.nodes.push(f)
      added = true
    }
    return added
  }

  /**
   * Stage *name*'s filters: [{type, f, gain, q}], in order. A filter at 0 dB
   * passes the sound untouched whatever its kind, so a stage comes into the
   * path flat and glides to its new shape, and leaves only once it has glided
   * back. A filter that changes kind is first glided to flat.
   */
  function setStage(name, specs = []) {
    const s = stages[name]
    if (!s) return
    const wanted = specs.some((x) => x && Math.abs(Number(x.gain) || 0) > 0.001)
    clearTimeout(s.leave)
    clearTimeout(s.swap)
    if (wanted) {
      const added = grow(s, specs.length)
      if (!s.inPath || added) {
        s.inPath = true
        rewire()
      }
    }
    const apply = () =>
      s.nodes.forEach((n, i) => {
        const x = specs[i]
        if (!x) {
          setParam(n.gain, 0, 0.03)
          return
        }
        const resting = Math.abs(n.gain.value) < 0.01
        if (n.type !== x.type) n.type = x.type
        // At rest it may jump; while it sounds it glides, never sweeps.
        const set = resting ? setNow : (p, v) => setParam(p, v, 0.03)
        set(n.frequency, Math.max(10, Math.min(ctx.sampleRate / 2 - 1, Number(x.f) || 1000)))
        set(n.Q, Math.max(0.05, Number(x.q) || Math.SQRT1_2))
        setParam(n.gain, Math.max(-30, Math.min(30, Number(x.gain) || 0)), 0.03)
      })
    const retype = s.nodes.some((n, i) => specs[i] && specs[i].type !== n.type && Math.abs(n.gain.value) >= 0.01)
    if (retype) {
      s.nodes.forEach((n) => setParam(n.gain, 0, 0.012))
      s.swap = setTimeout(apply, 70)
    } else {
      apply()
    }
    if (!wanted && s.inPath) {
      s.leave = setTimeout(() => {
        s.inPath = false
        rewire()
      }, 300)
    }
  }

  // The remixes' room, made the first time it is asked for and in the path
  // only while it is heard.
  let echo = null
  let wet = null
  let echoOn = false
  let echoLeave = 0
  function setReverb(amount) {
    const a = Math.max(0, Math.min(1, Number(amount) || 0))
    clearTimeout(echoLeave)
    if (a > 0 && !echo) {
      try {
        echo = ctx.createConvolver()
        echo.buffer = roomEcho(ctx)
        wet = ctx.createGain()
        wet.gain.value = 0
        echo.connect(wet)
        wet.connect(post)
      } catch {
        echo = null
        return false
      }
    }
    if (!echo) return a === 0
    if (a > 0 && !echoOn) {
      preamp.connect(echo)
      echoOn = true
    }
    setParam(wet.gain, a * 0.9, 0.05)
    // A little less of the song itself, so the room adds space, not level.
    setParam(dry.gain, 1 - a * 0.3, 0.05)
    if (a === 0 && echoOn) {
      echoLeave = setTimeout(() => {
        try {
          preamp.disconnect(echo)
        } catch {
          // not connected
        }
        echoOn = false
      }, 400)
    }
    return true
  }

  // Paused for a while: the audio thread stops altogether until the next
  // play, rather than running silence through the graph all evening.
  let idleTimer = null

  function attach(el) {
    const source = ctx.createMediaElementSource(el)
    const norm = ctx.createGain()
    const fade = ctx.createGain()
    source.connect(norm)
    norm.connect(fade)
    fade.connect(input)
    // The element plays at full level; every level is set in the graph.
    el.volume = 1
    return {
      el,
      setNorm(gain, smooth = 0.25) {
        setParam(norm.gain, gain, smooth)
      },
      setFade(value) {
        try {
          fade.gain.cancelScheduledValues(now())
        } catch {
          // nothing scheduled
        }
        fade.gain.value = value
      },
      /** Fade to *to* over *seconds*; resolves when done. */
      fadeTo(to, seconds) {
        const from = fade.gain.value
        try {
          fade.gain.cancelScheduledValues(now())
          if (seconds > 0.01) fade.gain.setValueCurveAtTime(fadeCurve(from, to), now(), seconds)
          else fade.gain.setValueAtTime(to, now())
        } catch {
          fade.gain.value = to
        }
        return new Promise((resolve) => setTimeout(resolve, Math.max(0, seconds * 1000)))
      },
    }
  }

  return {
    available: true,
    ctx,
    attach,
    setStage,
    setReverb,
    /** The listener's volume, 0 to 1 (0 when muted). */
    setVolume(v, smooth = 0.015) {
      setParam(volume.gain, Math.max(0, Math.min(1, v)), smooth)
    },
    /** Fade the whole output to *v* over *seconds* (the sleep timer). */
    rampVolume(v, seconds) {
      try {
        volume.gain.cancelScheduledValues(now())
        volume.gain.setValueAtTime(volume.gain.value, now())
        volume.gain.linearRampToValueAtTime(Math.max(0, v), now() + seconds)
      } catch {
        volume.gain.value = v
      }
    },
    /** The level ahead of the filters' boosts, in dB (-24 to +12). */
    setPreamp(db) {
      setParam(preamp.gain, dbToGain(Math.max(-24, Math.min(12, Number(db) || 0))), 0.03)
    },
    /** The sound's spectrum now, in dB per bin, into `out`; false without one. */
    spectrum(out) {
      if (!analyser || !out) return false
      analyser.getFloatFrequencyData(out)
      return true
    },
    get bins() {
      return analyser ? analyser.frequencyBinCount : 0
    },
    get sampleRate() {
      return ctx.sampleRate || 48000
    },
    /** -1 (left only) to 1 (right only); 0 is the middle. */
    setBalance(v) {
      if (!balance) return
      setParam(balance.pan, Math.max(-1, Math.min(1, Number(v) || 0)), 0.03)
    },
    /** Both channels mixed into one, heard in both ears. */
    setMono(on) {
      try {
        mono.channelCount = on ? 1 : 2
      } catch {
        // not supported here
      }
    },
    /** Whether stage *name*'s filters are in the path (for tests). */
    inPath(name) {
      return !!(stages[name] && stages[name].inPath)
    },
    /** Paused: let the audio thread rest after a while. */
    idleSoon(ms = 15000) {
      clearTimeout(idleTimer)
      idleTimer = setTimeout(() => {
        idleTimer = null
        if (ctx.state === 'running' && typeof ctx.suspend === 'function') ctx.suspend().catch(() => {})
      }, ms)
    },
    resume() {
      clearTimeout(idleTimer)
      idleTimer = null
      if (ctx.state !== 'running') return ctx.resume().catch(() => {})
      return Promise.resolve()
    },
    async setSink(id) {
      if (typeof ctx.setSinkId !== 'function') return false
      try {
        await ctx.setSinkId(id || '')
        return true
      } catch {
        return false
      }
    },
  }
}
