package app.dannify

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.annotation.OptIn
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.CommandButton
import androidx.media3.session.DefaultMediaNotificationProvider
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import androidx.media3.session.MediaStyleNotificationHelper
import androidx.media3.session.SessionCommand
import androidx.media3.session.SessionResult
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture

/**
 * The media session: the notification with the song and its buttons, the
 * lock screen, headsets, cars and watches. Media3 keeps the service in the
 * foreground for as long as the music plays, which is also what keeps the
 * app (and the page playing the music) alive with the screen off.
 *
 * Beside play, previous and next: a heart for the song, then shuffle and
 * repeat, as the phone's media controls have room for them (a watch or a
 * car shows more). All three are done by the page, which says back what
 * they now are.
 *
 * Started from outside (a headset's or a car's button, the notification's
 * play, the widget), Android may have started it as a foreground service,
 * which then owes a notification within seconds whatever happens: it posts
 * one at once ([onStartCommand]). With no page to play (the process had
 * ended), that one is the last song, paused, a tap away from playing in the
 * app; the service then goes. Never started again by Android on its own:
 * without the page there is nothing it could play.
 */
@OptIn(UnstableApi::class)
class PlaybackService : MediaSessionService() {
    private var session: MediaSession? = null
    private var shownButtons: List<Any>? = null
    private val main = Handler(Looper.getMainLooper())

    override fun onCreate() {
        super.onCreate()
        val player = WebPlayer(Looper.getMainLooper())
        session = MediaSession.Builder(this, player)
            // Tapped, the notification opens the song: Now Playing.
            .setSessionActivity(MainActivity.routeIntent(this, "/now-playing", REQUEST_NOW_PLAYING))
            .setBitmapLoader(ArtworkLoader())
            .setCallback(Callback())
            // Where the song is gets counted on by whoever shows it: told
            // every three seconds, the phone's media controls were drawn
            // again each time, for nothing.
            .setPeriodicPositionUpdateEnabled(false)
            .build()
        setMediaNotificationProvider(
            DefaultMediaNotificationProvider.Builder(this).build().apply {
                setSmallIcon(R.drawable.ic_stat_dannify)
            }
        )
        MediaLink.attach(player) { showButtons(it) }
    }

    // After the transport's own buttons: the heart, shuffle and repeat, each
    // showing what it is now and named for what a press does.
    private fun showButtons(s: MediaLink.Snapshot) {
        // Paused by the owner: nothing to press at all (OwnerHold).
        val held = OwnerHold.blocks(s)
        val now = listOf(s.liked, s.shuffle, s.repeat, held, s.live)
        if (now == shownButtons) return
        shownButtons = now
        if (held) {
            session?.setMediaButtonPreferences(emptyList())
            return
        }
        val heart = button(
            if (s.liked) CommandButton.ICON_HEART_FILLED else CommandButton.ICON_HEART_UNFILLED,
            if (s.liked) R.string.unlike else R.string.like,
            LIKE,
        )
        val shuffle = button(
            if (s.shuffle) CommandButton.ICON_SHUFFLE_ON else CommandButton.ICON_SHUFFLE_OFF,
            if (s.shuffle) R.string.shuffle_stop else R.string.shuffle,
            SHUFFLE,
        )
        val repeat = when (s.repeat) {
            "all" -> button(CommandButton.ICON_REPEAT_ALL, R.string.repeat_song, REPEAT)
            "one" -> button(CommandButton.ICON_REPEAT_ONE, R.string.repeat_stop, REPEAT)
            else -> button(CommandButton.ICON_REPEAT_OFF, R.string.repeat, REPEAT)
        }
        // A live station is not a song: there is nothing to like.
        session?.setMediaButtonPreferences(if (s.live) listOf(shuffle, repeat) else listOf(heart, shuffle, repeat))
    }

    private fun button(icon: Int, name: Int, command: SessionCommand) =
        CommandButton.Builder(icon)
            .setDisplayName(getString(name))
            .setSessionCommand(command)
            .setSlots(CommandButton.SLOT_OVERFLOW)
            .build()

    private inner class Callback : MediaSession.Callback {
        // The heart is offered to whoever connects (the notification, a
        // watch); Media3 offers only its own commands unless told.
        override fun onConnect(session: MediaSession, controller: MediaSession.ControllerInfo): MediaSession.ConnectionResult =
            MediaSession.ConnectionResult.AcceptedResultBuilder(session)
                .setAvailableSessionCommands(
                    MediaSession.ConnectionResult.DEFAULT_SESSION_COMMANDS.buildUpon()
                        .add(LIKE)
                        .add(SHUFFLE)
                        .add(REPEAT)
                        .build()
                )
                .build()

        // Play asked for with nothing in the player (a headset's play, the
        // page up but with no song yet): the last song, shown paused until
        // the page, asked to play, says what it plays.
        override fun onPlaybackResumption(
            mediaSession: MediaSession,
            controller: MediaSession.ControllerInfo,
            isForPlayback: Boolean,
        ): ListenableFuture<MediaSession.MediaItemsWithStartPosition> {
            val last = LastPlayed.snapshot()
                ?: return Futures.immediateFailedFuture(UnsupportedOperationException("nothing played yet"))
            Log.i("Dannify", "playback resumption: the last song (for playing: $isForPlayback)")
            return Futures.immediateFuture(MediaSession.MediaItemsWithStartPosition(listOf(resumptionItem(last)), 0, C.TIME_UNSET))
        }

        override fun onCustomCommand(
            session: MediaSession,
            controller: MediaSession.ControllerInfo,
            customCommand: SessionCommand,
            args: Bundle,
        ): ListenableFuture<SessionResult> {
            // The page does it, and says so back: the button changes then.
            val s = MediaLink.snapshot
            if (OwnerHold.blocks(s)) return Futures.immediateFuture(SessionResult(SessionResult.RESULT_ERROR_NOT_SUPPORTED))
            when (customCommand.customAction) {
                LIKE.customAction -> MediaLink.command("like")
                SHUFFLE.customAction -> MediaLink.command(if (s.shuffle) "shuffle:off" else "shuffle:on")
                // Off, every song again, this one again, off.
                REPEAT.customAction -> MediaLink.command(
                    when (s.repeat) {
                        "all" -> "repeat:one"
                        "one" -> "repeat:off"
                        else -> "repeat:all"
                    }
                )
            }
            return Futures.immediateFuture(SessionResult(SessionResult.RESULT_SUCCESS))
        }
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = session

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Started again by Android after the process ended: without the page
        // there is nothing to play or show (and nothing to start the backend for).
        if (intent == null) {
            Log.i("Dannify", "media service: not restarted without a page")
            stopSelf(startId)
            return START_NOT_STICKY
        }
        val outside = fromOutside(intent.action)
        super.onStartCommand(intent, flags, startId)
        if (outside && !inForeground()) answerInForeground()
        // Never started again by Android if the process ends (see above).
        return START_NOT_STICKY
    }

    // Before Android 10 it cannot be told: answered every time (harmless:
    // Media3 draws its own over it at once).
    private fun inForeground(): Boolean = Build.VERSION.SDK_INT >= 29 && foregroundServiceType != 0

    // A start from outside may have been a foreground one (a headset's button
    // through the media session, the notification's play, the widget's): it
    // is answered with a notification now, before anything else happens.
    private fun answerInForeground() {
        val live = MediaLink.snapshot
        val type = if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK else 0
        try {
            if (live.hasTrack || pageCanPlay()) {
                // The page plays it: Media3's own notification follows as the
                // page answers, and leaves the foreground if nothing plays.
                ServiceCompat.startForeground(this, MEDIA_NOTIFICATION, quickNotice(live), type)
                Log.i("Dannify", "media service: started from outside, page up: notification posted")
                main.postDelayed({ if (session != null) triggerNotificationUpdate() }, SETTLE_MS)
            } else {
                // No page: the last song, paused, a tap away from playing.
                val last = LastPlayed.snapshot()?.takeIf { OwnerHold.look(it) == null }
                ServiceCompat.startForeground(this, RESTING_NOTIFICATION, restingNotice(last), type)
                ServiceCompat.stopForeground(
                    this,
                    if (last != null) ServiceCompat.STOP_FOREGROUND_DETACH else ServiceCompat.STOP_FOREGROUND_REMOVE,
                )
                Log.i("Dannify", "media service: started from outside with no page: " +
                    (if (last != null) "the last song shown" else "nothing to show") + ", stopping")
                stopSelf()
            }
        } catch (e: Exception) {
            Log.w("Dannify", "media service: could not answer in the foreground", e)
        }
    }

    // The page is up and has been seen: it can play out of sight.
    private fun pageCanPlay(): Boolean = WebHost.page != null && WebHost.shown && Backend.ready != null

    private fun mediaChannel() {
        if (Build.VERSION.SDK_INT < 26) return
        val manager = getSystemService(NotificationManager::class.java)
        if (manager.getNotificationChannel(DefaultMediaNotificationProvider.DEFAULT_CHANNEL_ID) != null) return
        manager.createNotificationChannel(
            NotificationChannel(
                DefaultMediaNotificationProvider.DEFAULT_CHANNEL_ID,
                getString(DefaultMediaNotificationProvider.DEFAULT_CHANNEL_NAME_RESOURCE_ID),
                NotificationManager.IMPORTANCE_LOW,
            )
        )
    }

    // What Media3's notification will say, for the moment until it does.
    private fun quickNotice(s: MediaLink.Snapshot): Notification {
        mediaChannel()
        val song = if (s.hasTrack) s else LastPlayed.snapshot() ?: s
        return NotificationCompat.Builder(this, DefaultMediaNotificationProvider.DEFAULT_CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_dannify)
            .setContentTitle(song.title.ifEmpty { getString(R.string.app_name) })
            .setContentText(song.artist)
            .apply { session?.let { setStyle(MediaStyleNotificationHelper.MediaStyle(it)) } }
            .setContentIntent(MainActivity.routeIntent(this, "/now-playing", REQUEST_NOW_PLAYING))
            .setSilent(true)
            .setOngoing(true)
            .build()
    }

    // The last song, paused: tapped (or its Play), Dannify opens and plays it.
    private fun restingNotice(last: MediaLink.Snapshot?): Notification {
        mediaChannel()
        val open = MainActivity.routeIntent(this, "play", REQUEST_PLAY)
        val builder = NotificationCompat.Builder(this, DefaultMediaNotificationProvider.DEFAULT_CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_dannify)
            .setColor(0xFF1ED760.toInt())
            .setContentTitle(last?.title?.ifEmpty { null } ?: getString(R.string.app_name))
            .setContentIntent(open)
            .addAction(R.drawable.ic_widget_play, getString(R.string.widget_play), open)
            .setAutoCancel(true)
            .setSilent(true)
            .setShowWhen(false)
            .setCategory(NotificationCompat.CATEGORY_TRANSPORT)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setTimeoutAfter(RESTING_FOR_MS)
        if (last != null) {
            if (last.artist.isNotEmpty()) builder.setContentText(last.artist)
            LastPlayed.cover(last.cover)?.let { builder.setLargeIcon(it) }
        }
        return builder.build()
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        // Swiped away from the recent apps while paused: nothing to keep the
        // notification for. While playing, the music goes on.
        if (!MediaLink.snapshot.playing || OwnerHold.blocks(MediaLink.snapshot)) {
            MediaLink.letGo()
            stopSelf()
        }
    }

    override fun onDestroy() {
        session?.let { s ->
            (s.player as? WebPlayer)?.let { MediaLink.detach(it) }
            s.player.release()
            s.release()
        }
        session = null
        super.onDestroy()
    }

    companion object {
        /** Media3's own notification (DefaultMediaNotificationProvider's). */
        const val MEDIA_NOTIFICATION = DefaultMediaNotificationProvider.DEFAULT_NOTIFICATION_ID
        /** The last song, paused, posted when there was no page to play it. */
        const val RESTING_NOTIFICATION = 1002
        private const val REQUEST_PLAY = 11
        // Long enough for Media3 to have drawn its own over the one posted at once.
        private const val SETTLE_MS = 3_000L
        private const val RESTING_FOR_MS = 10 * 60 * 1000L
        private const val CUSTOM_ACTION = "androidx.media3.session.CUSTOM_NOTIFICATION_ACTION"

        /** A start of the service from outside the app: a media button, or a
         *  custom button of the notification or the widget. */
        internal fun fromOutside(action: String?): Boolean =
            action == Intent.ACTION_MEDIA_BUTTON || action == CUSTOM_ACTION

        /** The last song as a media item, for playback resumption. */
        internal fun resumptionItem(last: MediaLink.Snapshot): MediaItem {
            val metadata = MediaMetadata.Builder()
                .setTitle(last.title)
                .setArtist(last.artist)
                .setIsPlayable(true)
                .build()
            return MediaItem.Builder().setMediaId(last.key).setMediaMetadata(metadata).build()
        }

        /** The last song's notification has done its job (Dannify is open, or playing). */
        fun restingDone() {
            runCatching { NotificationManagerCompat.from(DannifyApp.instance).cancel(RESTING_NOTIFICATION) }
        }

        /** Like the song playing, or no longer (the page decides which). */
        val LIKE = SessionCommand("app.dannify.LIKE", Bundle.EMPTY)
        /** Shuffle on, or off. */
        val SHUFFLE = SessionCommand("app.dannify.SHUFFLE", Bundle.EMPTY)
        /** The next way round of repeat. */
        val REPEAT = SessionCommand("app.dannify.REPEAT", Bundle.EMPTY)
        private const val REQUEST_NOW_PLAYING = 10
    }
}
