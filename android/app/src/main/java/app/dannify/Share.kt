package app.dannify

import android.content.Intent
import android.util.Base64
import androidx.core.content.FileProvider
import java.io.File

/**
 * A picture the page made (Your Soundtrack's summary), or a line of text,
 * handed to Android's share sheet: a chat, a story, the gallery. A picture
 * is kept in the app's cache, shared for reading only, and replaced by the
 * next one.
 */
object Share {
    fun image(name: String, base64: String) {
        val activity = WebHost.activity ?: return
        val dir = File(activity.cacheDir, "shared").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() }
        val safe = name.replace(Regex("""[^\p{L}\p{N} ._-]"""), "").trim().take(60).ifEmpty { "Dannify" }
        val file = File(dir, "$safe.png")
        file.writeBytes(Base64.decode(base64.substringAfter(","), Base64.DEFAULT))
        val uri = FileProvider.getUriForFile(activity, "${activity.packageName}.files", file)
        val send = Intent(Intent.ACTION_SEND)
            .setType("image/png")
            .putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        activity.startActivity(Intent.createChooser(send, null))
    }

    /** A line of text (a listening room's code) to the share sheet. */
    fun text(body: String) {
        val activity = WebHost.activity ?: return
        val send = Intent(Intent.ACTION_SEND)
            .setType("text/plain")
            .putExtra(Intent.EXTRA_TEXT, body.take(1000))
        activity.startActivity(Intent.createChooser(send, null))
    }
}
