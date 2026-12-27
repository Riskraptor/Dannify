package app.dannify

import android.net.Uri
import android.os.Looper
import android.os.SystemClock
import androidx.annotation.OptIn
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.common.SimpleBasePlayer
import androidx.media3.common.util.UnstableApi
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture

/**
 * The page's player as Media3 sees one: it plays nothing itself. What it
 * shows comes from [MediaLink.snapshot]; what it is asked to do goes to the
 * page. The song before and after the one playing are listed around it, so
 * the notification and headsets offer next and previous.
 */
@OptIn(UnstableApi::class)
class WebPlayer(looper: Looper) : SimpleBasePlayer(looper) {
    private var shown = MediaLink.Snapshot()
    private var currentIndex = 0
    // The last song, put back paused for whoever asked to play with nothing
    // in the player (a headset's play: MediaSession.Callback.onPlaybackResumption),
    // until the page says what it has.
    private var resting: MediaLink.Snapshot? = null

    fun show(snapshot: MediaLink.Snapshot) {
        shown = snapshot
        if (snapshot.hasTrack) resting = null
        invalidateState()
    }

    override fun getState(): State {
        val live = shown.hasTrack
        val s = if (live) shown else resting ?: shown
        val commands = Player.Commands.Builder()
            .addAll(
                COMMAND_PLAY_PAUSE,
                COMMAND_STOP,
                COMMAND_SEEK_IN_CURRENT_MEDIA_ITEM,
                COMMAND_SEEK_TO_PREVIOUS,
                COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
                COMMAND_SEEK_TO_NEXT,
                COMMAND_SEEK_TO_NEXT_MEDIA_ITEM,
                COMMAND_SEEK_TO_MEDIA_ITEM,
                COMMAND_GET_CURRENT_MEDIA_ITEM,
                COMMAND_GET_TIMELINE,
                COMMAND_GET_METADATA,
                COMMAND_SET_SHUFFLE_MODE,
                COMMAND_SET_REPEAT_MODE,
            )
            // Nothing from the page yet: Media3 may put the last song in
            // (playback resumption), and nothing else may.
            .addIf(COMMAND_SET_MEDIA_ITEM, !live)
            .build()
        val held = if (s.hasTrack) OwnerHold.look(s) else null
        if (held != null) return held(s, held)
        val builder = State.Builder().setAvailableCommands(commands)
        if (!s.hasTrack) {
            return builder
                .setPlaybackState(STATE_IDLE)
                .setPlayWhenReady(false, PLAY_WHEN_READY_CHANGE_REASON_USER_REQUEST)
                .build()
        }
        val items = mutableListOf<MediaItemData>()
        // Previous is always there: it starts the song again or goes back.
        items += placeholder("previous", "", "")
        currentIndex = items.size
        val metadata = MediaMetadata.Builder()
            .setTitle(s.title)
            .setArtist(s.artist)
            .setAlbumTitle(s.album.ifEmpty { null })
            .setArtworkUri(artwork(s.cover))
            .setIsPlayable(true)
            .build()
        items += MediaItemData.Builder("now:${s.key}")
            .setMediaItem(MediaItem.Builder().setMediaId(s.key).setMediaMetadata(metadata).build())
            .setMediaMetadata(metadata)
            .setDurationUs(if (s.durationMs > 0) s.durationMs * 1000 else androidx.media3.common.C.TIME_UNSET)
            .setIsSeekable(s.durationMs > 0)
            .build()
        if (s.hasNext) items += placeholder("next", s.nextTitle, s.nextArtist)
        val position = s.positionAt(SystemClock.elapsedRealtime())
        return builder
            .setPlaylist(items)
            .setCurrentMediaItemIndex(currentIndex)
            .setPlayWhenReady(s.playing, PLAY_WHEN_READY_CHANGE_REASON_USER_REQUEST)
            // Waiting for the sound: told as that, with Pause still on offer.
            .setPlaybackState(if (s.buffering) STATE_BUFFERING else STATE_READY)
            .setShuffleModeEnabled(s.shuffle)
            .setRepeatMode(
                when (s.repeat) {
                    "one" -> REPEAT_MODE_ONE
                    "all" -> REPEAT_MODE_ALL
                    else -> REPEAT_MODE_OFF
                }
            )
            .setContentPositionMs(
                if (s.state == MediaLink.PlayState.PLAYING) PositionSupplier.getExtrapolating(position, 1f)
                else PositionSupplier.getConstant(position)
            )
            .build()
    }

    // Paused by the owner: the notification and the lock screen say so, with
    // the owner's words, and offer nothing to press. Without the commands,
    // Media3 draws no buttons and turns down whatever asks to play.
    private fun held(s: MediaLink.Snapshot, look: OwnerHold.Look): State {
        val commands = Player.Commands.Builder()
            .addAll(COMMAND_GET_CURRENT_MEDIA_ITEM, COMMAND_GET_TIMELINE, COMMAND_GET_METADATA)
            .build()
        val metadata = MediaMetadata.Builder()
            .setTitle(look.title)
            .setArtist(look.line.ifEmpty { null })
            .setArtworkData(OwnerHold.artPng(), MediaMetadata.PICTURE_TYPE_FRONT_COVER)
            .setIsPlayable(false)
            .build()
        val item = MediaItemData.Builder("held:${s.key}")
            .setMediaItem(MediaItem.Builder().setMediaId("held").setMediaMetadata(metadata).build())
            .setMediaMetadata(metadata)
            .build()
        currentIndex = 0
        return State.Builder()
            .setAvailableCommands(commands)
            .setPlaylist(listOf(item))
            .setCurrentMediaItemIndex(0)
            .setPlayWhenReady(false, PLAY_WHEN_READY_CHANGE_REASON_USER_REQUEST)
            .setPlaybackState(STATE_READY)
            .build()
    }

    private fun placeholder(id: String, title: String, artist: String): MediaItemData {
        val metadata = MediaMetadata.Builder().setTitle(title).setArtist(artist).build()
        return MediaItemData.Builder(id)
            .setMediaItem(MediaItem.Builder().setMediaId(id).setMediaMetadata(metadata).build())
            .setMediaMetadata(metadata)
            .build()
    }

    private fun artwork(cover: String): Uri? {
        if (cover.isEmpty()) return null
        // The backend's own pictures are named from its root.
        val full = if (cover.startsWith("/")) (Backend.ready?.base ?: return null) + cover else cover
        return Uri.parse(full)
    }

    override fun handleSetPlayWhenReady(playWhenReady: Boolean): ListenableFuture<*> {
        MediaLink.command(if (playWhenReady) "play" else "pause")
        // Shown as asked at once, when the page has a song: it says so back,
        // playing only once it is. With none (yet), nothing is shown playing
        // that may never play.
        if (shown.hasTrack) {
            shown = shown.copy(
                state = if (playWhenReady) MediaLink.PlayState.BUFFERING else MediaLink.PlayState.PAUSED,
                positionMs = positionNow(),
                at = SystemClock.elapsedRealtime(),
            )
        }
        return Futures.immediateVoidFuture()
    }

    // Playback resumption's song, while the page has none: shown paused.
    override fun handleSetMediaItems(mediaItems: MutableList<MediaItem>, startIndex: Int, startPositionMs: Long): ListenableFuture<*> {
        val item = mediaItems.getOrNull(startIndex.coerceAtLeast(0))
        if (!shown.hasTrack && item != null) resting = restingFrom(item)
        return Futures.immediateVoidFuture()
    }

    private fun restingFrom(item: MediaItem): MediaLink.Snapshot {
        val last = LastPlayed.snapshot()
        if (last != null && last.key == item.mediaId) return last
        val m = item.mediaMetadata
        return MediaLink.Snapshot(
            hasTrack = true,
            key = item.mediaId,
            title = m.title?.toString() ?: "",
            artist = m.artist?.toString() ?: "",
            cover = m.artworkUri?.toString() ?: "",
        )
    }

    override fun handleStop(): ListenableFuture<*> {
        MediaLink.command("pause")
        shown = shown.copy(state = MediaLink.PlayState.PAUSED, positionMs = positionNow(), at = SystemClock.elapsedRealtime())
        return Futures.immediateVoidFuture()
    }

    override fun handleSeek(mediaItemIndex: Int, positionMs: Long, seekCommand: Int): ListenableFuture<*> {
        when {
            mediaItemIndex > currentIndex -> MediaLink.command("next")
            mediaItemIndex < currentIndex -> MediaLink.command("prev")
            else -> {
                val at = if (positionMs == androidx.media3.common.C.TIME_UNSET) 0 else positionMs
                MediaLink.command("seek:${at / 1000.0}")
                shown = shown.copy(positionMs = at, at = SystemClock.elapsedRealtime())
            }
        }
        return Futures.immediateVoidFuture()
    }

    override fun handleSetShuffleModeEnabled(shuffleModeEnabled: Boolean): ListenableFuture<*> {
        MediaLink.command(if (shuffleModeEnabled) "shuffle:on" else "shuffle:off")
        shown = shown.copy(shuffle = shuffleModeEnabled)
        return Futures.immediateVoidFuture()
    }

    override fun handleSetRepeatMode(repeatMode: Int): ListenableFuture<*> {
        val mode = when (repeatMode) {
            REPEAT_MODE_ONE -> "one"
            REPEAT_MODE_ALL -> "all"
            else -> "off"
        }
        MediaLink.command("repeat:$mode")
        shown = shown.copy(repeat = mode)
        return Futures.immediateVoidFuture()
    }

    private fun positionNow(): Long = shown.positionAt(SystemClock.elapsedRealtime())
}
