package app.dannify

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioManager
import androidx.core.content.ContextCompat
import org.json.JSONObject

/**
 * The phone's own media volume, for the volume slider in Dannify's sound
 * sheet: read, set, and followed while the sheet is open, so the slider moves
 * the moment the phone's volume buttons are pressed (the page hears
 * `dannify:volume` with {level, max, fixed}).
 */
object PhoneVolume {
    private const val CHANGED = "android.media.VOLUME_CHANGED_ACTION"
    private const val STREAM_TYPE = "android.media.EXTRA_VOLUME_STREAM_TYPE"

    private val app get() = DannifyApp.instance
    private val audio get() = app.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private var watching = false

    private val changed = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val stream = intent.getIntExtra(STREAM_TYPE, AudioManager.STREAM_MUSIC)
            if (stream == AudioManager.STREAM_MUSIC) tell()
        }
    }

    /** {level, max, fixed}: the media volume in the phone's own steps. */
    fun state(): String {
        val a = audio
        return JSONObject()
            .put("level", a.getStreamVolume(AudioManager.STREAM_MUSIC))
            .put("max", a.getStreamMaxVolume(AudioManager.STREAM_MUSIC))
            .put("fixed", a.isVolumeFixed)
            .toString()
    }

    /** The media volume at *level* (0 … max), without the phone's own panel. */
    fun set(level: Int) {
        val a = audio
        if (a.isVolumeFixed) return
        val max = a.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        runCatching { a.setStreamVolume(AudioManager.STREAM_MUSIC, level.coerceIn(0, max), 0) }
    }

    /** Follow the volume (the sheet is open) or stop (it closed). */
    fun watch(on: Boolean) {
        if (on == watching) return
        watching = on
        if (on) {
            ContextCompat.registerReceiver(app, changed, IntentFilter(CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED)
            tell()
        } else {
            try { app.unregisterReceiver(changed) } catch (_: IllegalArgumentException) {}
        }
    }

    private fun tell() {
        WebHost.evaluate("window.dispatchEvent(new CustomEvent('dannify:volume', {detail: ${state()}}))")
    }
}
