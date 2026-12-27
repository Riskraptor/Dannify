package app.dannify

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Shader
import android.os.Handler
import android.os.Looper
import android.text.format.DateUtils
import android.util.Log
import androidx.core.content.ContextCompat
import com.chaquo.python.Python
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.Locale
import kotlin.concurrent.thread

/**
 * The owner's pause (Backend/dannify/control.py), as the parts of the app
 * outside the page show it: the media notification, the lock screen and the
 * home screen's player. While Dannify is paused, or songs from the internet
 * are switched off and the song is one of those, nothing plays: they say so,
 * with the owner's words and when it ends, and offer no play button.
 *
 * Told by the backend itself, in this process ([attach]: whenever the signed
 * file changes, or a look at it ends), so it holds with the page gone too;
 * asked again when the page says the owner changed something. Kept on the
 * phone's storage, so a widget drawn before the backend is up after a
 * restart already shows it.
 */
object OwnerHold {
    data class Hold(
        val paused: Boolean = false,
        /** The pause's own name: "lease" when Dannify has been offline too long. */
        val id: String = "",
        /** The owner's words, by language. */
        val text: Map<String, String> = emptyMap(),
        /** When it ends by itself (seconds since 1970), or 0. */
        val until: Long = 0,
        /** Songs from the internet switched off, with the owner's words. */
        val streamingOff: Boolean = false,
        val offText: Map<String, String> = emptyMap(),
        val offUntil: Long = 0,
    )

    /** What the notification and the widgets say instead of the song. */
    data class Look(val title: String, val line: String)

    private val main = Handler(Looper.getMainLooper())
    private val app get() = DannifyApp.instance
    private val file get() = File(app.filesDir, "owner-hold.json")

    @Volatile var hold: Hold = runCatching { parse(file.readText()) }.getOrDefault(Hold())
        private set

    @Volatile private var watching = false

    /** Whether nothing may play now, with *s* the song in the player. */
    fun blocks(s: MediaLink.Snapshot): Boolean = blocksAt(hold, s, nowSeconds())

    private fun pausedNow(): Boolean = pausedAt(hold, nowSeconds())

    private fun streamingOffFor(s: MediaLink.Snapshot): Boolean = streamingOffAt(hold, s, nowSeconds())

    private fun running(until: Long) = runningAt(until, nowSeconds())

    private fun nowSeconds() = System.currentTimeMillis() / 1000

    // The rules, as they stand at *now* (seconds since 1970).
    internal fun blocksAt(h: Hold, s: MediaLink.Snapshot, now: Long): Boolean = pausedAt(h, now) || streamingOffAt(h, s, now)

    internal fun pausedAt(h: Hold, now: Long): Boolean = h.paused && runningAt(h.until, now)

    // Songs from the internet switched off stop only a song from the
    // internet: a saved one plays on.
    internal fun streamingOffAt(h: Hold, s: MediaLink.Snapshot, now: Long): Boolean =
        h.streamingOff && runningAt(h.offUntil, now) && s.hasTrack && !s.local

    private fun runningAt(until: Long, now: Long) = until <= 0 || now < until

    /** The words shown for *s* while it [blocks], else null. */
    fun look(s: MediaLink.Snapshot): Look? = when {
        pausedNow() && hold.id == "lease" -> Look(Words.get("leaseTitle", R.string.hold_lease_title), "")
        pausedNow() -> Look(
            Words.get("paused", R.string.hold_title),
            line(hold.text, hold.until).ifEmpty { Words.get("pausedLine", R.string.hold_line) },
        )
        streamingOffFor(s) -> Look(Words.get("offTitle", R.string.hold_off_title), line(hold.offText, hold.offUntil))
        else -> null
    }

    // The owner's words, in the interface's language when they wrote it in
    // it, and when it ends.
    private fun line(text: Map<String, String>, until: Long): String {
        val lang = Words.lang().ifEmpty { Locale.getDefault().language }
        val words = text[lang] ?: text["en"] ?: text.values.firstOrNull() ?: ""
        if (until <= 0 || !running(until)) return words
        val at = until * 1000
        val flags = if (at - System.currentTimeMillis() < DateUtils.DAY_IN_MILLIS) DateUtils.FORMAT_SHOW_TIME
        else DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_SHOW_TIME or DateUtils.FORMAT_ABBREV_MONTH
        val back = Words.get("backAt", R.string.hold_until).replace("{time}", DateUtils.formatDateTime(app, at, flags))
        return if (words.isEmpty()) back else "$words · $back"
    }

    /** The backend is up (any thread): it tells us from now on. */
    fun attach() {
        if (watching) return
        watching = true
        thread(name = "dannify-owner-hold") {
            runCatching {
                Python.getInstance().getModule("dannify.shell.android.host").callAttr("watch_owner", Watch)
            }.onFailure {
                watching = false
                Log.w("Dannify", "the owner's state is not followed", it)
            }
        }
    }

    /** The picture shown instead of the cover: Dannify's mark, in the
     *  pause's amber, on dark. */
    val art: Bitmap by lazy {
        val size = 384
        val out = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(out)
        canvas.drawPaint(Paint().apply {
            shader = LinearGradient(0f, 0f, 0f, size.toFloat(), 0xFF3A2C10.toInt(), 0xFF141210.toInt(), Shader.TileMode.CLAMP)
        })
        ContextCompat.getDrawable(app, R.drawable.ic_stat_dannify)?.mutate()?.apply {
            setTint(0xFFF5B83D.toInt())
            val inset = size / 4
            setBounds(inset, inset, size - inset, size - inset)
            draw(canvas)
        }
        out
    }

    private val png: ByteArray by lazy {
        ByteArrayOutputStream().also { art.compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray()
    }

    fun artPng(): ByteArray = png

    /** Ask the backend again (the page saw the owner change something). */
    fun refresh() {
        if (Backend.ready == null) return
        thread(name = "dannify-owner-hold") {
            runCatching {
                Python.getInstance().getModule("dannify.shell.android.host").callAttr("owner_state").toString()
            }.onSuccess { json -> main.post { apply(json) } }
        }
    }

    /** Called by the backend, from its own thread, when the state changed. */
    object Watch {
        @Suppress("unused")
        fun changed(json: String) {
            main.post { apply(json) }
        }
    }

    private fun apply(json: String) {
        val fresh = runCatching { parse(json) }.getOrNull() ?: return
        if (fresh == hold) return
        val wasBlocking = blocks(MediaLink.snapshot)
        hold = fresh
        runCatching { file.writeText(json) }
        shown(wasBlocking)
    }

    // Everything outside the page draws itself again; music playing when the
    // hold began stops.
    private fun shown(wasBlocking: Boolean) {
        val s = MediaLink.snapshot
        if (blocks(s) && !wasBlocking && s.playing) MediaLink.command("pause")
        MediaLink.redraw()
        PlayerWidgets.refresh()
        main.removeCallbacks(ends)
        val now = System.currentTimeMillis() / 1000
        val end = listOf(hold.until, hold.offUntil).filter { it > now }.minOrNull()
        if (end != null) main.postDelayed(ends, (end - now) * 1000 + 1_000)
    }

    // A pause that ends by itself: drawn again as it ends, and the backend
    // asked, whose own look follows a moment later.
    private val ends = Runnable {
        shown(true)
        refresh()
    }

    /** The backend's state (host.owner_state) as a [Hold]. */
    internal fun parse(json: String): Hold {
        val o = JSONObject(json)
        val pause = o.optJSONObject("pause")
        val streaming = o.optJSONObject("off")?.optJSONObject("streaming")
        return Hold(
            paused = pause != null,
            id = pause?.optString("id") ?: "",
            text = texts(pause?.optJSONObject("text")),
            until = pause?.optDouble("until", 0.0)?.toLong() ?: 0,
            streamingOff = streaming != null,
            offText = texts(streaming?.optJSONObject("text")),
            offUntil = streaming?.optDouble("until", 0.0)?.toLong() ?: 0,
        )
    }

    private fun texts(o: JSONObject?): Map<String, String> {
        if (o == null) return emptyMap()
        return o.keys().asSequence().associateWith { o.optString(it) }.filterValues { it.isNotEmpty() }
    }
}
