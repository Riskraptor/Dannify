package app.dannify

import android.Manifest
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Log
import android.webkit.MimeTypeMap
import android.widget.Toast
import androidx.core.app.NotificationCompat
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.util.concurrent.Executors

/**
 * A picture or a file someone sent in a listening room's chat, saved on the
 * phone when the page asks (android_save_file): fetched from the room
 * server only, at most [MAX_BYTES], into the phone's own public folders,
 * Pictures/Dannify for a picture and Download/Dannify for anything else, where
 * the gallery and the files app find it. No permission is needed for that from
 * Android 10; before, Android is asked once for the phone's storage.
 *
 * When it is saved, a notification says so, and opens it (a short message
 * instead, with Dannify's notifications off). The page hears how it went too:
 * dannify:file-saved, {url, ok, name}.
 */
object FileSave {
    /** Where the files of a room's chat come from: the room server, nowhere else. */
    private val HOSTS = setOf("dannify-relay.onrender.com")
    const val MAX_BYTES = 50L * 1024 * 1024
    private const val CHANNEL = "saved"
    private const val ID_BASE = 5000
    private const val REQUEST_BASE = 900
    private const val FOLDER = "Dannify"

    private val main = Handler(Looper.getMainLooper())
    // One at a time, in the order asked.
    private val worker = Executors.newSingleThreadExecutor { Thread(it, "dannify-save-file") }
    private var count = 0

    /** Whether *url* may be fetched: https, on the room server, one of its files. */
    internal fun allowed(url: String): Boolean = runCatching {
        val u = URI(url)
        u.scheme == "https" && u.host in HOSTS && u.port in listOf(-1, 443) &&
            u.rawUserInfo == null && (u.rawPath ?: "").startsWith("/m/")
    }.getOrDefault(false)

    /** A name that is only a name: no folders, no characters a file system refuses. */
    internal fun safeName(name: String): String {
        val base = name.substringAfterLast('/').substringAfterLast('\\')
        val clean = base.filter { it >= ' ' && it !in "<>:\"|?*\u007f" }.trim().trim('.').take(120)
        return clean.ifEmpty { "Dannify file" }
    }

    /** The type as given, if it is a type ("image/png"); else "". */
    internal fun cleanMime(mime: String): String {
        val m = mime.substringBefore(';').trim().lowercase()
        return if (Regex("^[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*$").matches(m)) m else ""
    }

    internal fun isPicture(mime: String) = mime.startsWith("image/")

    /**
     * Fetch and save the file at *url* as *name*: false at once when it may
     * not be (not the room server's), true when it has been set going.
     */
    fun save(url: String, name: String, mime: String): Boolean {
        if (!allowed(url)) {
            Log.w("Dannify", "save file: refused, not a file of the room server")
            return false
        }
        val wanted = cleanMime(mime)
        main.post {
            if (Build.VERSION.SDK_INT < 29 && !canWriteShared()) {
                val activity = WebHost.activity as? MainActivity
                if (activity != null) {
                    activity.askToWrite { worker.execute { fetch(url, name, wanted) } }
                    return@post
                }
            }
            worker.execute { fetch(url, name, wanted) }
        }
        return true
    }

    private fun app() = DannifyApp.instance

    private fun canWriteShared() =
        app().checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED

    // On the worker thread.
    private fun fetch(url: String, name: String, mime: String) {
        val saved = runCatching { download(url, name, mime) }
            .onFailure { Log.w("Dannify", "save file: failed (${it.javaClass.simpleName}: ${it.message})") }
            .getOrNull()
        main.post {
            told(url, saved)
            if (saved == null) Toast.makeText(app(), Words.get("saveFailed", R.string.save_failed), Toast.LENGTH_SHORT).show()
            else show(saved)
        }
    }

    private class Saved(val uri: Uri, val name: String, val mime: String, val picture: Boolean)

    private fun download(address: String, name: String, mime: String): Saved {
        var url = URL(address)
        var connection: HttpURLConnection
        var hops = 0
        while (true) {
            connection = (url.openConnection() as HttpURLConnection).apply {
                connectTimeout = 15_000
                readTimeout = 30_000
                instanceFollowRedirects = false
                setRequestProperty("User-Agent", "Dannify")
            }
            val code = connection.responseCode
            if (code in 300..399 && hops < 3) {
                // The room server may hand its file over from its storage: only over https.
                val next = URL(url, connection.getHeaderField("Location") ?: throw IOException("redirect without a place"))
                connection.disconnect()
                if (next.protocol != "https") throw IOException("redirect off https")
                url = next
                hops += 1
                continue
            }
            if (code != 200) {
                connection.disconnect()
                throw IOException("HTTP $code")
            }
            break
        }
        try {
            val length = connection.contentLengthLong
            if (length > MAX_BYTES) throw IOException("too big: $length bytes")
            val type = mime.ifEmpty { cleanMime(connection.contentType ?: "") }.ifEmpty { "application/octet-stream" }
            val picture = isPicture(type)
            val file = withExtension(safeName(name), type)
            connection.inputStream.use { input ->
                val uri = if (Build.VERSION.SDK_INT >= 29) intoMediaStore(input, file, type, picture) else intoFolder(input, file, type, picture)
                Log.i("Dannify", "save file: saved ${if (picture) "a picture" else "a file"} into ${if (picture) "Pictures" else "Download"}/$FOLDER")
                // Android may have named it apart from one already there ("photo (1).jpg").
                return Saved(uri, nameOf(uri) ?: file, type, picture)
            }
        } finally {
            connection.disconnect()
        }
    }

    private fun nameOf(uri: Uri): String? = runCatching {
        app().contentResolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        }
    }.getOrNull()?.takeIf { it.isNotEmpty() }

    // A name with no extension gets the type's ("photo" as image/jpeg: photo.jpg).
    private fun withExtension(name: String, mime: String): String {
        if (name.contains('.')) return name
        val ext = MimeTypeMap.getSingleton().getExtensionFromMimeType(mime) ?: return name
        return "$name.$ext"
    }

    // Copied over, stopping past MAX_BYTES whatever the server said the size was.
    private fun copyCapped(input: InputStream, out: OutputStream) {
        val buffer = ByteArray(64 * 1024)
        var total = 0L
        while (true) {
            val n = input.read(buffer)
            if (n < 0) break
            total += n
            if (total > MAX_BYTES) throw IOException("too big")
            out.write(buffer, 0, n)
        }
    }

    // Android 10 on: the shared collections, no permission needed.
    private fun intoMediaStore(input: InputStream, name: String, mime: String, picture: Boolean): Uri {
        val resolver = app().contentResolver
        val collection = if (picture) MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        else MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, (if (picture) Environment.DIRECTORY_PICTURES else Environment.DIRECTORY_DOWNLOADS) + "/" + FOLDER)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = resolver.insert(collection, values) ?: throw IOException("no place to save it")
        try {
            resolver.openOutputStream(uri)?.use { copyCapped(input, it) } ?: throw IOException("could not write")
            resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
            return uri
        } catch (e: Exception) {
            runCatching { resolver.delete(uri, null, null) }
            throw e
        }
    }

    // Before Android 10: the public folder when Android allowed it, else the
    // app's own folder on the phone's storage (still opened from the notification).
    @Suppress("DEPRECATION")
    private fun intoFolder(input: InputStream, name: String, mime: String, picture: Boolean): Uri {
        val app = app()
        val kind = if (picture) Environment.DIRECTORY_PICTURES else Environment.DIRECTORY_DOWNLOADS
        val root = if (canWriteShared()) Environment.getExternalStoragePublicDirectory(kind)
        else app.getExternalFilesDir(kind) ?: throw IOException("no storage")
        val dir = File(root, FOLDER).apply { mkdirs() }
        var file = File(dir, name)
        var n = 1
        while (file.exists()) {
            file = File(dir, name.substringBeforeLast('.', name) + " ($n)" + (if (name.contains('.')) "." + name.substringAfterLast('.') else ""))
            n += 1
        }
        val part = File(dir, file.name + ".part")
        try {
            part.outputStream().use { copyCapped(input, it) }
            if (!part.renameTo(file)) throw IOException("could not name it")
        } finally {
            part.delete()
        }
        MediaScannerConnection.scanFile(app, arrayOf(file.path), arrayOf(mime), null)
        // A FileProvider address names the file by its last part (DISPLAY_NAME).
        return FileProvider.getUriForFile(app, "${app.packageName}.files", file)
    }

    // Saved: a notification that opens it, or a short message.
    private fun show(saved: Saved) {
        val app = app()
        val where = Words.get(if (saved.picture) "savedPictures" else "savedDownloads", if (saved.picture) R.string.saved_pictures else R.string.saved_downloads)
        if (!UpdateNotice.allowed()) {
            Toast.makeText(app, where, Toast.LENGTH_SHORT).show()
            return
        }
        UpdateNotice.channel(CHANNEL, Words.get("savedChannel", R.string.saved_channel), NotificationManager.IMPORTANCE_LOW)
        val view = Intent(Intent.ACTION_VIEW)
            .setDataAndType(saved.uri, saved.mime)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        val slot = count++ % 50
        val open = PendingIntent.getActivity(app, REQUEST_BASE + slot, view, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notice = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_dannify)
            .setColor(0xFF1ED760.toInt())
            .setContentTitle(saved.name)
            .setContentText(where)
            .setContentIntent(open)
            .setAutoCancel(true)
            .setSilent(true)
            .setCategory(NotificationCompat.CATEGORY_STATUS)
            .build()
        runCatching { app.getSystemService(NotificationManager::class.java).notify(ID_BASE + slot, notice) }
    }

    private fun told(url: String, saved: Saved?) {
        val detail = JSONObject().put("url", url).put("ok", saved != null).put("name", saved?.name ?: "")
        WebHost.evaluate("window.dispatchEvent(new CustomEvent('dannify:file-saved',{detail:$detail}))")
    }
}
