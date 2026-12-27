package app.dannify

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import androidx.annotation.OptIn
import androidx.media3.common.util.BitmapLoader
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.util.Util
import com.google.common.util.concurrent.ListenableFuture
import com.google.common.util.concurrent.MoreExecutors
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * The cover for the notification and the lock screen. A song's picture is
 * either on YouTube's servers or, for saved songs, served by the backend on
 * 127.0.0.1, which answers only with the app's key.
 */
@OptIn(UnstableApi::class)
class ArtworkLoader : BitmapLoader {
    private val executor = MoreExecutors.listeningDecorator(Executors.newSingleThreadExecutor())

    override fun supportsMimeType(mimeType: String): Boolean = Util.isBitmapFactorySupportedMimeType(mimeType)

    override fun decodeBitmap(data: ByteArray): ListenableFuture<Bitmap> = executor.submit<Bitmap> { decode(data, MAX) }

    override fun loadBitmap(uri: Uri): ListenableFuture<Bitmap> = executor.submit<Bitmap> { decode(fetch(uri), MAX) }

    companion object {
        private const val MAX = 720

        /** The cover at *cover* (a song's, as the page names it), at most
         *  about *max* px; null when it cannot be had. Blocks: off the main
         *  thread only. */
        fun load(cover: String, max: Int): Bitmap? {
            if (cover.isEmpty()) return null
            val full = if (cover.startsWith("/")) (Backend.ready?.base ?: return null) + cover else cover
            return runCatching { decode(fetch(Uri.parse(full)), max) }.getOrNull()
        }

        /**
         * Whether *address* is the backend's own, the one place its key may
         * go. Any 127.0.0.1 used to have it: another app listening on
         * another port of the phone was handed the key with the request,
         * and with it everything the backend answers.
         */
        fun isBackend(address: String, base: String?): Boolean =
            !base.isNullOrEmpty() && address.startsWith("$base/")

        private fun fetch(uri: Uri): ByteArray {
            val address = uri.toString()
            val connection = URL(address).openConnection() as HttpURLConnection
            connection.connectTimeout = 10_000
            connection.readTimeout = 15_000
            val ready = Backend.ready
            if (ready != null && isBackend(address, ready.base)) {
                connection.setRequestProperty("X-Dannify-Key", ready.token)
                // The key goes to this address only, never on to another.
                connection.instanceFollowRedirects = false
            }
            try {
                if (connection.responseCode !in 200..299) throw IOException("cover: HTTP ${connection.responseCode}")
                return connection.inputStream.use { it.readBytes() }
            } finally {
                connection.disconnect()
            }
        }

        // Big enough for a lock screen, small enough not to keep 4K covers
        // in memory for a notification.
        private fun decode(data: ByteArray, max: Int): Bitmap {
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(data, 0, data.size, bounds)
            var sample = 1
            while (bounds.outWidth / (sample * 2) >= max && bounds.outHeight / (sample * 2) >= max) sample *= 2
            val options = BitmapFactory.Options().apply { inSampleSize = sample }
            return BitmapFactory.decodeByteArray(data, 0, data.size, options)
                ?: throw IOException("cover: not a picture")
        }
    }
}
