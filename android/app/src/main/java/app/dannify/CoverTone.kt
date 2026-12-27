package app.dannify

import android.graphics.Bitmap
import android.graphics.Color
import androidx.core.graphics.ColorUtils
import kotlin.math.abs

/**
 * A cover's own colour, made dark enough for white words on it (the home
 * screen's player is tinted with it, the way the page tints the mini player
 * and Now Playing: model/artAccent.js). The most vivid hue, not the average,
 * which for most covers is brown; null for a cover with no real colour.
 */
object CoverTone {
    fun of(cover: Bitmap): Int? {
        val small = Bitmap.createScaledBitmap(cover, 24, 24, true)
        val weights = DoubleArray(12)
        val sums = Array(12) { DoubleArray(3) }
        val hsl = FloatArray(3)
        var seen = 0
        for (y in 0 until small.height) {
            for (x in 0 until small.width) {
                val c = small.getPixel(x, y)
                if (Color.alpha(c) < 200) continue
                seen++
                ColorUtils.colorToHSL(c, hsl)
                val (h, s, l) = Triple(hsl[0], hsl[1], hsl[2])
                if (s < 0.28f || l < 0.12f || l > 0.9f) continue
                val w = s * (1 - abs(l - 0.5) * 1.4)
                val bucket = ((h / 30f).toInt()).coerceIn(0, 11)
                weights[bucket] += w
                sums[bucket][0] += Color.red(c) * w
                sums[bucket][1] += Color.green(c) * w
                sums[bucket][2] += Color.blue(c) * w
            }
        }
        if (small !== cover) small.recycle()
        val best = weights.indices.maxByOrNull { weights[it] } ?: return null
        // A few stray coloured pixels in a grey cover are not its colour.
        if (weights[best] < seen * 0.04) return null
        val w = weights[best]
        val colour = Color.rgb(
            (sums[best][0] / w).toInt().coerceIn(0, 255),
            (sums[best][1] / w).toInt().coerceIn(0, 255),
            (sums[best][2] / w).toInt().coerceIn(0, 255),
        )
        ColorUtils.colorToHSL(colour, hsl)
        // White on lightness 0.22 reads at better than 4.5:1 for any hue.
        hsl[1] = hsl[1].coerceAtMost(0.55f)
        hsl[2] = 0.22f
        return ColorUtils.HSLToColor(hsl)
    }
}
