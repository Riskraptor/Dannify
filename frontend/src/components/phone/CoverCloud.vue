<template>
  <!-- The cover's colours behind the phone's player: the picture drawn once,
       tiny and blurred, on a canvas the screen stretches. A CSS blur of 56px
       over an area past the screen's edges was the costliest thing on a
       phone's GPU, done again each time the player opened: it stuttered. -->
  <canvas ref="canvas" width="40" height="40" aria-hidden="true" />
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'

const props = defineProps({ src: { type: String, default: '' } })
const canvas = ref(null)
const SIDE = 40

// Google's image hosts give the picture at the size asked for: a few dozen
// pixels is all the colours need.
function small(url) {
  if (!/(googleusercontent\.com|ggpht\.com|ytimg\.com)/.test(url)) return url
  if (/=w\d+-h\d+/.test(url)) return url.replace(/=w\d+-h\d+[^&]*$/, '=w64-h64-l90-rj')
  if (/=s\d+/.test(url)) return url.replace(/=s\d+[^&]*$/, '=s64')
  return url
}

let asked = 0
function draw() {
  const src = props.src
  const el = canvas.value
  if (!src || !el) return
  const mine = ++asked
  const img = new Image()
  img.decoding = 'async'
  img.onload = () => {
    if (mine !== asked || !canvas.value) return
    const ctx = canvas.value.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, SIDE, SIDE)
    // Blurred at this size it is soft all over once stretched; drawn past
    // the edges so the blur leaves none of them see-through.
    ctx.filter = 'blur(3px) saturate(1.5)'
    ctx.drawImage(img, -6, -6, SIDE + 12, SIDE + 12)
    ctx.filter = 'none'
  }
  img.src = small(src)
}

onMounted(draw)
watch(() => props.src, draw)
</script>
