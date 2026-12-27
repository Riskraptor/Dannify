package app.dannify

import android.annotation.SuppressLint
import android.content.Context
import android.net.wifi.WifiManager
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import org.json.JSONObject

/**
 * Songs being saved, and an update being fetched: the phone kept awake
 * enough to go on fetching them with the screen off, for as long as there
 * are some, and the app kept running and on the network while it is put
 * away ([Ongoing]: a foreground service, with a calm notification of how far
 * they have got, in the page's words).
 */
object Downloads {
    private val main = Handler(Looper.getMainLooper())
    private val app get() = DannifyApp.instance
    private var wake: PowerManager.WakeLock? = null
    private var wifi: WifiManager.WifiLock? = null
    // Main thread only.
    private var songs = false
    private var update = false

    /** Songs: {active, percent, text}, or null once every song is saved (any thread). */
    fun update(state: JSONObject?) {
        val active = state != null && state.optInt("active") > 0
        Ongoing.songs(state)
        main.post {
            songs = active
            locks(songs || update)
        }
    }

    /** The app's update: {percent, text}, or null once it is fetched or given up (any thread). */
    fun updateProgress(state: JSONObject?) {
        Ongoing.update(state)
        main.post {
            update = state != null
            locks(songs || update)
        }
    }

    @SuppressLint("WakelockTimeout")
    private fun locks(on: Boolean) {
        if (on) {
            if (wake == null) {
                val power = app.getSystemService(Context.POWER_SERVICE) as PowerManager
                wake = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "dannify:saving").apply { setReferenceCounted(false) }
            }
            if (wifi == null) wifi = wifiLock(app, "dannify:saving")
            if (wake?.isHeld != true) wake?.acquire()
            if (wifi?.isHeld != true) wifi?.acquire()
        } else {
            wake?.takeIf { it.isHeld }?.release()
            wifi?.takeIf { it.isHeld }?.release()
        }
    }

    /**
     * A Wi-Fi lock that keeps Wi-Fi out of its power saving while held: the
     * high-performance kind. Through Android 13 it holds with the screen off
     * and the app out of sight, which is when it matters (the low-latency
     * kind holds only with the app on screen and the screen on). From Android
     * 14 Android turns either kind into the low-latency one, so there it
     * helps only on screen; out of sight, the foreground service is what
     * keeps the network ([Ongoing]).
     */
    @Suppress("DEPRECATION")
    fun wifiLock(context: Context, tag: String): WifiManager.WifiLock {
        val manager = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        return manager.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, tag).apply { setReferenceCounted(false) }
    }
}
