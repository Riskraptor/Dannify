package app.dannify

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import java.io.File

/**
 * What was playing, kept on the phone's storage: a widget drawn after the
 * app's process has gone (a restart, the phone turned on), with no page and
 * no backend to ask, shows the last song and its cover from here.
 */
object LastPlayed {
    private val prefs get() = DannifyApp.instance.getSharedPreferences("dannify-last-played", Context.MODE_PRIVATE)
    private val coverFile get() = File(DannifyApp.instance.filesDir, "last-cover.jpg")

    fun save(s: MediaLink.Snapshot) {
        if (!s.hasTrack) return
        prefs.edit()
            .putString("key", s.key)
            .putString("title", s.title)
            .putString("artist", s.artist)
            .putString("cover", s.cover)
            .putBoolean("liked", s.liked)
            .putLong("duration", s.durationMs)
            .putBoolean("local", s.local)
            .putBoolean("live", s.live)
            .apply()
    }

    /** The last song, paused: nothing plays until the app is back. */
    fun snapshot(): MediaLink.Snapshot? {
        val p = prefs
        val key = p.getString("key", null) ?: return null
        return MediaLink.Snapshot(
            hasTrack = true,
            key = key,
            title = p.getString("title", "") ?: "",
            artist = p.getString("artist", "") ?: "",
            cover = p.getString("cover", "") ?: "",
            liked = p.getBoolean("liked", false),
            durationMs = p.getLong("duration", 0),
            local = p.getBoolean("local", false),
            live = p.getBoolean("live", false),
        )
    }

    /** The cover found at *key* (its address), kept small, beside the song. */
    fun saveCover(key: String, bitmap: Bitmap) {
        runCatching {
            val part = File(coverFile.path + ".part")
            part.outputStream().use { bitmap.compress(Bitmap.CompressFormat.JPEG, 85, it) }
            part.renameTo(coverFile)
            prefs.edit().putString("coverKey", key).apply()
        }
    }

    /** The cover kept for *key* (its address), if it is that one. */
    fun cover(key: String): Bitmap? {
        if (prefs.getString("coverKey", null) != key || !coverFile.isFile) return null
        return runCatching { BitmapFactory.decodeFile(coverFile.path) }.getOrNull()
    }
}
