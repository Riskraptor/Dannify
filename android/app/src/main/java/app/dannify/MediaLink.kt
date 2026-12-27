package app.dannify

import android.content.ComponentName
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.ListenableFuture
import org.json.JSONObject

/**
 * What is playing, between the page that plays it and the system that shows
 * it (the notification, the lock screen, a headset's buttons, a watch).
 *
 * The page reports through the same call the desktop's media keys use
 * (desktop/integration.js: setPlaybackState); commands go back through
 * window.__dannifyMedia, as they do from a desktop's media keys.
 */
object MediaLink {
    /**
     * Paused, asked to play and waiting for the sound, or playing: the one word
     * the page says (player/state.js: playState), and everything that shows it
     * here reads this. There used to be a flag for playing and one for waiting,
     * and the page could have the song loading while the notification said
     * paused, and let the service go while the song was being mended.
     */
    enum class PlayState {
        PAUSED, BUFFERING, PLAYING;

        companion object {
            fun of(word: String): PlayState = when (word) {
                "playing" -> PLAYING
                "buffering" -> BUFFERING
                else -> PAUSED
            }
        }
    }

    data class Snapshot(
        val hasTrack: Boolean = false,
        val state: PlayState = PlayState.PAUSED,
        val title: String = "",
        val artist: String = "",
        val album: String = "",
        val cover: String = "",
        val durationMs: Long = 0,
        val positionMs: Long = 0,
        /** When positionMs was true (SystemClock.elapsedRealtime). */
        val at: Long = 0,
        val key: String = "",
        val hasNext: Boolean = false,
        val nextTitle: String = "",
        val nextArtist: String = "",
        val liked: Boolean = false,
        val shuffle: Boolean = false,
        /** "off", "all" or "one". */
        val repeat: String = "off",
        /** A song saved on the phone, which plays with songs from the
         *  internet switched off (OwnerHold). */
        val local: Boolean = false,
        /** A live radio station: nothing to like, and no length or time. */
        val live: Boolean = false,
    ) {
        /** Asked to play, whether or not the sound has come yet: the button
         *  offers Pause, and the service and its locks are held. */
        val playing: Boolean get() = state != PlayState.PAUSED
        /** Waiting for the sound to arrive. */
        val buffering: Boolean get() = state == PlayState.BUFFERING

        /** Where the song is at [now] (elapsedRealtime): its clock only runs
         *  while the sound does. */
        fun positionAt(now: Long): Long = positionMs + if (state == PlayState.PLAYING) now - at else 0
    }

    private val main = Handler(Looper.getMainLooper())
    @Volatile var snapshot = Snapshot()
        private set
    private var player: WebPlayer? = null
    private var controller: ListenableFuture<MediaController>? = null
    // The media session's buttons (the like), told of each change.
    private var onChange: ((Snapshot) -> Unit)? = null

    /** The page says what is playing (any thread). */
    fun update(json: JSONObject) {
        val next = json.optJSONObject("next")
        val fresh = Snapshot(
            hasTrack = json.optBoolean("hasTrack"),
            state = PlayState.of(json.optString("state")),
            title = json.optString("title"),
            artist = json.optString("artist"),
            album = json.optString("album"),
            cover = json.optString("cover"),
            durationMs = (json.optDouble("duration", 0.0) * 1000).toLong(),
            positionMs = (json.optDouble("position", 0.0) * 1000).toLong(),
            at = SystemClock.elapsedRealtime(),
            key = json.optString("key"),
            hasNext = next != null,
            nextTitle = next?.optString("title") ?: "",
            nextArtist = next?.optString("artist") ?: "",
            liked = json.optBoolean("liked"),
            shuffle = json.optBoolean("shuffle"),
            repeat = json.optString("repeat", "off"),
            local = json.optBoolean("local"),
            live = json.optBoolean("live"),
        )
        main.post {
            val was = snapshot
            snapshot = fresh
            player?.show(fresh)
            onChange?.invoke(fresh)
            PlayerWidgets.changed(was, fresh)
            if (fresh.key != was.key || fresh.title != was.title || fresh.liked != was.liked || fresh.local != was.local || fresh.live != was.live) LastPlayed.save(fresh)
            // The page has its song: the one posted without it has done its job.
            if (fresh.hasTrack && !was.hasTrack) PlaybackService.restingDone()
            PlaybackGuard.playing(fresh.playing)
            WebHost.keepScreenOn(fresh.playing)
            // Paused by the owner: whatever the page was asked, nothing plays.
            if (fresh.playing && OwnerHold.blocks(fresh)) command("pause")
            // The notification comes with the music: a song put back paused
            // as the app opens is not playing anything yet. Once it has
            // played, the notification stays while it is paused.
            if (fresh.playing && controller == null) connect()
        }
    }

    /** The page's process was ended: nothing plays until it is back. */
    fun pageGone() {
        main.post {
            val was = snapshot
            val now = SystemClock.elapsedRealtime()
            snapshot = was.copy(state = PlayState.PAUSED, positionMs = was.positionAt(now), at = now)
            player?.show(snapshot)
            PlaybackGuard.playing(false)
            WebHost.keepScreenOn(false)
        }
    }

    /** The notification and the session's buttons drawn again, as they are
     *  now (the owner's pause began or ended). */
    fun redraw() {
        main.post {
            player?.show(snapshot)
            onChange?.invoke(snapshot)
        }
    }

    /** A command for the page: play, pause, toggle, next, prev, seek:<s>. */
    fun command(cmd: String) {
        WebHost.evaluate("window.__dannifyMedia && window.__dannifyMedia(${JSONObject.quote(cmd)})")
    }

    fun attach(player: WebPlayer, onChange: (Snapshot) -> Unit) {
        this.player = player
        this.onChange = onChange
        player.show(snapshot)
        onChange(snapshot)
    }

    fun detach(player: WebPlayer) {
        if (this.player === player) {
            this.player = null
            onChange = null
        }
    }

    /** Let the session go when nothing is playing: swiped away from the recent
     *  apps while paused, the notification goes too. (A controller still
     *  bound to the service would keep it.) */
    fun letGo() {
        controller?.let { MediaController.releaseFuture(it) }
        controller = null
    }

    /** Pause, and let the notification and the service go. */
    fun stop() {
        command("pause")
        PlaybackGuard.playing(false)
        controller?.let { MediaController.releaseFuture(it) }
        controller = null
        val app = DannifyApp.instance
        app.stopService(Intent(app, PlaybackService::class.java))
    }

    // Connecting starts the service that holds the media session; staying
    // connected keeps it for as long as there is something to play.
    private fun connect() {
        val app = DannifyApp.instance
        val token = SessionToken(app, ComponentName(app, PlaybackService::class.java))
        controller = MediaController.Builder(app, token).buildAsync()
    }
}
