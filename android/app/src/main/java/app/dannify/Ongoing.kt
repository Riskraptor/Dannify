package app.dannify

import android.app.Notification
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import org.json.JSONObject

/**
 * What Dannify goes on doing with the app put away: songs being saved, an
 * update being fetched, a listening room it is in, and the phone kept ready
 * for the person's other devices to play on it (when they turned that on).
 * While any of them goes on,
 * a foreground service ([OngoingService], of the data sync kind) keeps the
 * process running and on the network: without one, Android 15 and later cut
 * a background app's network a few seconds after it leaves the screen, and
 * Samsung's freezer stops it a minute after the screen goes off, so songs
 * failed and a room's connection fell, music paused or not.
 *
 * One calm notification says what goes on (an update over songs over a
 * room over being ready), with the page's own words; it goes when nothing does. A service like
 * this may only be started with Dannify on screen (or while its music already
 * keeps it in the foreground): asked for out of sight, it starts the next
 * time the screen is back. From Android 15 such a service may run 6 hours a
 * day, counted again from each time Dannify is opened: past that, Android
 * asks it to stop ([OngoingService.onTimeout]), and it does.
 *
 * In a room, with the screen away, the page's timers are slowed to a crawl:
 * the page is woken every [WAKE_MS] instead (dannify:room-wake), and pings.
 */
object Ongoing {
    /** What one of them says, and how far it has got (-1: no bar). */
    data class Part(val title: String, val text: String, val percent: Int)

    /** In the order the notification prefers them. */
    enum class Kind { UPDATE, SONGS, ROOM, DEVICE }

    private const val ID = 4001
    private const val CHANNEL_DOWNLOADS = "downloading"
    private const val CHANNEL_ROOM = "room"
    private const val CHANNEL_DEVICES = "devices"
    private const val WAKE_MS = 20_000L
    // Drawn again at most this often (Android drops faster updates anyway).
    private const val REDRAW_MS = 1_000L
    private const val STOP_GRACE_MS = 5_000L
    private const val PREFS = "dannify-ongoing"
    private const val SPENT_AT = "spent-at"
    private const val DAY_MS = 24 * 60 * 60 * 1000L

    private val main = Handler(Looper.getMainLooper())
    private val app get() = DannifyApp.instance

    // Main thread only, all of them.
    private val parts = java.util.EnumMap<Kind, Part>(Kind::class.java)
    private var service: OngoingService? = null
    private var starting = false
    private var onScreen = false
    private var drawnAt = 0L
    private var drawPending = false
    private var waking = false

    /** Songs being saved: {active, percent, text}, or null (any thread). */
    fun songs(state: JSONObject?) = set(Kind.SONGS, state?.takeIf { it.optInt("active") > 0 }?.let(::progress))

    /** The update being fetched: {percent, text}, or null (any thread). */
    fun update(state: JSONObject?) = set(Kind.UPDATE, state?.let(::progress))

    /** In a listening room: {title, text}, or null once out of it (any thread). */
    fun room(state: JSONObject?) = set(Kind.ROOM, state?.let { Part(it.optString("title"), it.optString("text"), -1) })

    /** Kept ready for the person's other devices to play on this phone, or
     *  no longer (the page's "keep this phone ready"): {on} (any thread). */
    fun devicesReady(on: Boolean) =
        set(Kind.DEVICE, if (on) Part(Words.get("devicesReady", R.string.devices_ready), "", -1) else null)

    /** Dannify's screen came into sight, or went (MainActivity onStart/onStop). */
    fun screen(shown: Boolean) {
        onScreen = shown
        // On screen, Android counts the day's 6 hours afresh.
        if (shown) prefs().edit().remove(SPENT_AT).apply()
        changed()
    }

    private fun set(kind: Kind, part: Part?) {
        main.post {
            if (part == null) parts.remove(kind) else parts[kind] = part
            changed()
        }
    }

    // Whatever changed: the service started, drawn again or stopped, and the
    // room's wake-ups as they should be now.
    private fun changed() {
        wake(parts.containsKey(Kind.ROOM) && !onScreen)
        val running = service
        if (parts.isNotEmpty()) main.removeCallbacks(stopLater)
        when {
            // Stopped a moment later: songs saved one after another say
            // "none" between two, and the next would have to start it again.
            parts.isEmpty() -> if (running != null) {
                main.removeCallbacks(stopLater)
                main.postDelayed(stopLater, STOP_GRACE_MS)
            }
            running != null -> draw()
            !starting && mayStart() -> start()
        }
    }

    private val stopLater = Runnable { if (parts.isEmpty()) service?.let { stop(it) } }

    // On screen; or out of sight with the music in the foreground already,
    // which Android allows too (and refuses, harmlessly, if it does not).
    private fun mayStart(): Boolean = mayStart(onScreen, spent(), MediaLink.snapshot.playing)

    internal fun mayStart(onScreen: Boolean, spent: Boolean, playing: Boolean): Boolean =
        onScreen || (!spent && playing)

    private fun start() {
        starting = true
        try {
            ContextCompat.startForegroundService(app, Intent(app, OngoingService::class.java))
            Log.i("Dannify", "ongoing: starting for ${parts.keys}")
        } catch (e: Exception) {
            // Out of sight and not allowed: it starts when Dannify is next on screen.
            starting = false
            Log.w("Dannify", "ongoing: not started now (${e.javaClass.simpleName}); waits for the screen")
        }
    }

    /** The service is up (its onStartCommand): in the foreground at once. */
    internal fun started(s: OngoingService) {
        starting = false
        service = s
        val shown = pick(parts)
        try {
            ServiceCompat.startForeground(s, ID, notice(shown), dataSyncType())
            drawnAt = SystemClock.elapsedRealtime()
        } catch (e: Exception) {
            // Refused (the day's time is used up): nothing else to do.
            Log.w("Dannify", "ongoing: could not go to the foreground", e)
            markSpent()
            service = null
            s.stopSelf()
            return
        }
        if (shown == null) stop(s)
    }

    /** Android's time for it is up for today (Android 15 on): stop now. */
    internal fun timedOut(s: OngoingService) {
        Log.w("Dannify", "ongoing: Android's time for today is up; stopping until Dannify is opened again")
        markSpent()
        stop(s)
    }

    internal fun gone(s: OngoingService) {
        if (service === s) service = null
    }

    private fun stop(s: OngoingService) {
        if (service === s) service = null
        main.removeCallbacks(redraw)
        main.removeCallbacks(stopLater)
        drawPending = false
        ServiceCompat.stopForeground(s, ServiceCompat.STOP_FOREGROUND_REMOVE)
        s.stopSelf()
        Log.i("Dannify", "ongoing: stopped")
    }

    private val redraw = Runnable {
        drawPending = false
        draw()
    }

    private fun draw() {
        if (service == null) return
        val since = SystemClock.elapsedRealtime() - drawnAt
        if (since < REDRAW_MS) {
            if (!drawPending) {
                drawPending = true
                main.postDelayed(redraw, REDRAW_MS - since)
            }
            return
        }
        drawnAt = SystemClock.elapsedRealtime()
        runCatching { app.getSystemService(NotificationManager::class.java).notify(ID, notice(pick(parts))) }
    }

    /** Which one the notification shows: an update, then songs, then the room. */
    internal fun pick(parts: Map<Kind, Part>): Pair<Kind, Part>? =
        Kind.entries.firstNotNullOfOrNull { kind -> parts[kind]?.let { kind to it } }

    /** {percent, text, title?} as a [Part]: the page's line as the title when it gives no other. */
    internal fun progress(o: JSONObject): Part {
        val text = o.optString("text")
        val title = o.optString("title")
        val raw = o.optDouble("percent", -1.0)
        val percent = if (raw.isNaN() || raw < 0) -1 else raw.toInt().coerceIn(0, 100)
        return if (title.isEmpty()) Part(text, "", percent) else Part(title, text, percent)
    }

    private fun notice(shown: Pair<Kind, Part>?): Notification {
        val kind = shown?.first ?: Kind.SONGS
        val part = shown?.second ?: Part("", "", -1)
        val room = kind == Kind.ROOM
        val ready = kind == Kind.DEVICE
        val channel = when (kind) {
            Kind.ROOM -> CHANNEL_ROOM
            Kind.DEVICE -> CHANNEL_DEVICES
            else -> CHANNEL_DOWNLOADS
        }
        UpdateNotice.channel(
            channel,
            when (kind) {
                Kind.ROOM -> Words.get("roomChannel", R.string.room_channel)
                Kind.DEVICE -> Words.get("devicesChannel", R.string.devices_channel)
                else -> Words.get("downloadsChannel", R.string.downloads_channel)
            },
            NotificationManager.IMPORTANCE_LOW,
        )
        val route = when (kind) {
            Kind.UPDATE -> "update"
            Kind.SONGS -> "/downloads"
            Kind.ROOM -> "notify:room"
            Kind.DEVICE -> "open"
        }
        return NotificationCompat.Builder(app, channel)
            .setSmallIcon(R.drawable.ic_stat_dannify)
            .setColor(0xFF1ED760.toInt())
            .setContentTitle(part.title.take(200).ifEmpty { app.getString(R.string.app_name) })
            .apply { if (part.text.isNotEmpty()) setContentText(part.text.take(300)) }
            .apply {
                if (part.percent >= 0) setProgress(100, part.percent, false)
                else if (!room && !ready) setProgress(0, 0, true)
            }
            .setContentIntent(MainActivity.routeIntent(app, route, REQUEST_BASE + kind.ordinal))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .setShowWhen(false)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setCategory(if (room || ready) NotificationCompat.CATEGORY_SERVICE else NotificationCompat.CATEGORY_PROGRESS)
            .build()
    }

    private const val REQUEST_BASE = 80

    private fun dataSyncType(): Int =
        if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0

    // --- The day's 6 hours (Android 15 on), as last heard -----------------------

    private fun prefs() = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun markSpent() = prefs().edit().putLong(SPENT_AT, System.currentTimeMillis()).apply()

    // Used up, and Dannify not on screen since: starting out of sight would be refused.
    private fun spent(): Boolean {
        val at = prefs().getLong(SPENT_AT, 0)
        return at > 0 && System.currentTimeMillis() - at < DAY_MS
    }

    // --- The room's wake-ups ---------------------------------------------------------

    /** What wakes the page: its room pings the relay when it hears it. */
    const val WAKE_SCRIPT = "window.dispatchEvent(new Event('dannify:room-wake'))"

    private val wakeUp: Runnable = object : Runnable {
        override fun run() {
            if (!waking) return
            if (BuildConfig.DEBUG) Log.d("Dannify", "room: waking the page")
            WebHost.evaluate(WAKE_SCRIPT)
            main.postDelayed(this, WAKE_MS)
        }
    }

    private fun wake(on: Boolean) {
        if (on == waking) return
        waking = on
        main.removeCallbacks(wakeUp)
        if (on) main.postDelayed(wakeUp, WAKE_MS)
        Log.i("Dannify", if (on) "room: page woken every ${WAKE_MS / 1000} s while out of sight" else "room: wake-ups off")
    }
}

/**
 * The foreground service behind [Ongoing]: of the data sync kind, the one
 * Android has for fetching and sending data the person asked for (songs, an
 * update, a room's messages and state with its relay). All it does is be
 * there; [Ongoing] says what for.
 */
class OngoingService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        Ongoing.started(this)
        // Not started again by Android if the process ends: the page that
        // asked for it ended with it.
        return START_NOT_STICKY
    }

    // Android 15 on: the day's time for data sync is used up.
    override fun onTimeout(startId: Int, fgsType: Int) {
        Ongoing.timedOut(this)
    }

    override fun onDestroy() {
        Ongoing.gone(this)
        super.onDestroy()
    }
}
