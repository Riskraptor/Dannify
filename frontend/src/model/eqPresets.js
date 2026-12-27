// The equalizer's ready-made sounds, one gain (dB) for each of the fifteen
// bands: 25 40 63 100 160 250 400 630 1k 1.6k 2.5k 4k 6.3k 10k 16k Hz.
// Fetched with the sound panel, not at start. Gentle on purpose: the pre-amp
// takes the biggest boost back off, so a steep curve mostly means quieter.
//
// Those Dannify had with ten bands keep their sound (within a dB of it, see
// eqDesign.fromLegacy), smoothed where the old shape had bumps of its own.

export const EQ_PRESETS = {
  flat: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  bass: [6, 6, 6, 5.5, 4.5, 3, 1.5, 0.5, 0, 0, 0, 0, 0, 0, 0],
  deepBass: [7.5, 7, 5.5, 3.5, 1.5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  treble: [0, 0, 0, 0, 0, 0, 0, 0.5, 1, 2.5, 4, 5, 5.5, 5, 4.5],
  vocal: [-2, -1.5, -1, 0, 1.5, 3, 4.5, 5, 5, 4.5, 3.5, 2, 1, 0, -0.5],
  // Kick and bass up front, a dip in the boxy middle, bright percussion.
  afrobeats: [5, 5, 4.5, 3.5, 2, 0.5, -0.5, -1, -0.5, 0.5, 1.5, 2, 2, 1.5, 1],
  // The log drum lives at 40 to 80 Hz; shakers and pads above 4 kHz.
  amapiano: [4.5, 6, 6, 4, 1.5, -0.5, -1.5, -1, 0, 0.5, 1, 2, 3, 3.5, 3],
  // Warm bass under voices that carry, guitars and keys with a little shine.
  bongo: [3.5, 4, 3.5, 2.5, 1, -0.5, 0, 1, 2, 3, 3, 2.5, 2, 1.5, 1],
  // The organ's low end, a choir's body, and voices clear above them.
  gospel: [2.5, 3, 3, 2.5, 1.5, 1, 0.5, 0.5, 1, 2, 2.5, 2, 1.5, 2, 2],
  hiphop: [4.5, 5.5, 5, 3, 1, 0, -1, -1, 0, 1, 2, 1.5, 1, 1.5, 1.5],
  pop: [-0.5, 0.5, 2, 3.5, 4.5, 5, 4.5, 3, 1, 0, -0.5, -0.5, 0, 0.5, 1],
  rock: [4, 3.5, 3, 2, 0.5, -1, -2, -2, -1, 0.5, 2, 3.5, 4, 3.5, 3],
  electronic: [4.5, 4.5, 4, 3, 1.5, 0, -1.5, -1, 0, 0.5, 1, 2, 3.5, 3.5, 3.5],
  acoustic: [2.5, 2.5, 2.5, 2, 2, 2, 2.5, 3, 3.5, 4, 4.5, 4, 3, 2, 1],
  jazz: [3, 3, 2, 1, 0.5, 1, 1, 0.5, 0, 0.5, 1, 1.5, 1.5, 1, 0.5],
  classical: [2.5, 2, 1.5, 1, 0.5, 0, 0, -0.5, 0, 0, 0.5, 1, 1.5, 1.5, 1],
  // Talk: rumble gone, voices forward, no hiss.
  podcast: [-8, -6, -3.5, -1.5, 0, 0.5, 1, 1.5, 2, 3, 3.5, 2.5, 1, -0.5, -1.5],
  // A small speaker cannot play the deepest bass: lifting it only rattles.
  // The bass it can play, and voices, instead.
  smallSpeakers: [-3, 0, 3, 5, 4.5, 3, 1.5, 0.5, 0.5, 1, 2, 3, 3, 2.5, 2],
  night: [-3, -2.5, -2, -1.5, -0.5, 0, 1, 1, 1, 0.5, -0.5, -1.5, -2, -2, -2],
  warm: [3, 3, 2.5, 2, 1.5, 1, 0.5, 0, -0.5, -1, -1.5, -2, -2.5, -2.5, -3],
  bright: [-1, -1, -0.5, 0, 0, 0, 0, 0.5, 1, 1.5, 2.5, 3.5, 4, 4.5, 4.5],
}

export const PRESET_NAMES = Object.keys(EQ_PRESETS)
