package app.dannify

import android.app.UiModeManager
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.os.Build
import android.view.HapticFeedbackConstants
import android.view.WindowManager
import org.json.JSONObject
import kotlin.math.roundToInt

/**
 * What the page is told about the screen it is on, and what it may ask of
 * it: how big the system's bars are (the page draws under them and keeps its
 * own controls clear), the size of type chosen in the phone's settings, a
 * touch felt in the hand, the screen kept on.
 */
object Screen {
    @Volatile private var known = JSONObject()

    /** The bars' sizes in px of *density*, and the phone's font scale. */
    fun update(left: Int, top: Int, right: Int, bottom: Int, density: Float, fontScale: Float) {
        fun dp(px: Int) = "${(px / density).roundToInt()}px"
        val next = JSONObject()
            .put("top", dp(top))
            .put("right", dp(right))
            .put("bottom", dp(bottom))
            .put("left", dp(left))
            .put("fontScale", fontScale.toDouble())
        if (next.toString() == known.toString()) return
        known = next
        WebHost.evaluate("window.__dannifyScreen && window.__dannifyScreen($next)")
    }

    /** As last known, for a page that has just started and asks. */
    fun current(): String = if (known.length() == 0) "null" else known.toString()

    /**
     * A television (Android TV, Google TV, Fire TV): a remote's arrows and
     * OK instead of a finger, and a screen across the room. Fire TV says so
     * through its feature, not its mode.
     */
    val isTv: Boolean by lazy {
        val app = DannifyApp.instance
        val mode = app.getSystemService(UiModeManager::class.java)?.currentModeType
        mode == Configuration.UI_MODE_TYPE_TELEVISION ||
            app.packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK) ||
            app.packageManager.hasSystemFeature("amazon.hardware.fire_tv")
    }

    /**
     * A touch felt in the hand, the phone's own way: its haptics setting is
     * respected, and no permission is needed (the Vibration API wants one,
     * and is louder). Newer kinds fall back to the nearest older one.
     */
    fun haptic(kind: String) {
        val web = WebHost.page ?: return
        val sdk = Build.VERSION.SDK_INT
        if (pattern(kind)) return
        val constant = when (kind) {
            "long-press" -> HapticFeedbackConstants.LONG_PRESS
            "confirm" -> if (sdk >= 30) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.VIRTUAL_KEY
            "reject" -> if (sdk >= 30) HapticFeedbackConstants.REJECT else HapticFeedbackConstants.LONG_PRESS
            "threshold" -> if (sdk >= 34) HapticFeedbackConstants.GESTURE_THRESHOLD_ACTIVATE else HapticFeedbackConstants.CONTEXT_CLICK
            "gesture-end" -> if (sdk >= 30) HapticFeedbackConstants.GESTURE_END else return
            "tick" -> if (sdk >= 34) HapticFeedbackConstants.SEGMENT_TICK else HapticFeedbackConstants.CLOCK_TICK
            "tap" -> HapticFeedbackConstants.KEYBOARD_TAP
            "toggle-on" -> if (sdk >= 34) HapticFeedbackConstants.TOGGLE_ON else HapticFeedbackConstants.CONTEXT_CLICK
            "toggle-off" -> if (sdk >= 34) HapticFeedbackConstants.TOGGLE_OFF else HapticFeedbackConstants.CLOCK_TICK
            else -> return
        }
        web.performHapticFeedback(constant)
    }

    /**
     * Play, pause, skip and like each have a pattern of their own, made of the
     * phone's own haptic shapes: play swells and lands, pause lands and falls
     * away, a skip rises and clicks, a like is two soft knocks. Phones without
     * those shapes (and anyone with touch feedback off) get the plain touch.
     */
    private fun pattern(kind: String): Boolean {
        if (Build.VERSION.SDK_INT < 31) return false
        val app = DannifyApp.instance
        val on = runCatching {
            android.provider.Settings.System.getInt(app.contentResolver, android.provider.Settings.System.HAPTIC_FEEDBACK_ENABLED, 1)
        }.getOrDefault(1) != 0
        if (!on) return kind in PATTERNS
        val shapes = PATTERNS[kind] ?: return false
        val vibrator = app.getSystemService(android.os.VibratorManager::class.java)?.defaultVibrator ?: return false
        if (!vibrator.hasVibrator() || !vibrator.areAllPrimitivesSupported(*shapes.map { it.first }.distinct().toIntArray())) return false
        val effect = android.os.VibrationEffect.startComposition().apply {
            for ((shape, scale, delay) in shapes) addPrimitive(shape, scale, delay)
        }.compose()
        return runCatching {
            if (Build.VERSION.SDK_INT >= 33) {
                vibrator.vibrate(effect, android.os.VibrationAttributes.createForUsage(android.os.VibrationAttributes.USAGE_TOUCH))
            } else {
                vibrator.vibrate(effect)
            }
            true
        }.getOrDefault(false)
    }

    // Each pattern: (shape, strength 0..1, ms after the one before).
    private val PATTERNS: Map<String, List<Triple<Int, Float, Int>>> by lazy {
        if (Build.VERSION.SDK_INT < 31) return@lazy emptyMap()
        val slowRise = android.os.VibrationEffect.Composition.PRIMITIVE_SLOW_RISE
        val thud = android.os.VibrationEffect.Composition.PRIMITIVE_THUD
        val lowTick = android.os.VibrationEffect.Composition.PRIMITIVE_LOW_TICK
        val quickFall = android.os.VibrationEffect.Composition.PRIMITIVE_QUICK_FALL
        val quickRise = android.os.VibrationEffect.Composition.PRIMITIVE_QUICK_RISE
        val click = android.os.VibrationEffect.Composition.PRIMITIVE_CLICK
        mapOf(
            "play" to listOf(Triple(slowRise, 0.5f, 0), Triple(thud, 0.7f, 20), Triple(lowTick, 0.6f, 40)),
            "pause" to listOf(Triple(thud, 0.7f, 0), Triple(quickFall, 0.5f, 30)),
            "next" to listOf(Triple(quickRise, 0.6f, 0), Triple(click, 0.8f, 10)),
            "like" to listOf(Triple(thud, 0.6f, 0), Triple(thud, 0.8f, 110)),
        )
    }

    /**
     * The colours Android 12 and later take from the wallpaper (Material You):
     * the accent and the two neutral ranges, each from its lightest tone (0)
     * to its darkest (1000), as #rrggbb. "null" on older Androids.
     */
    fun wallpaperColours(): String {
        if (Build.VERSION.SDK_INT < 31) return "null"
        val app = DannifyApp.instance
        val res = app.resources
        val out = JSONObject()
        for (group in listOf("accent1", "accent2", "neutral1", "neutral2")) {
            val tones = JSONObject()
            for (tone in TONES) {
                val id = res.getIdentifier("system_${group}_$tone", "color", "android")
                if (id == 0) return "null"
                tones.put(tone.toString(), String.format("#%06X", app.getColor(id) and 0xFFFFFF))
            }
            out.put(group, tones)
        }
        return out.toString()
    }

    private val TONES = listOf(0, 10, 50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000)

    /** The screen kept on (the words of a song being sung along to), or not. */
    fun keepOn(on: Boolean) {
        val window = WebHost.activity?.window ?: return
        if (on) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }
}
