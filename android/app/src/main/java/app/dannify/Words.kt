package app.dannify

import org.json.JSONObject
import java.io.File

/**
 * The page's words for what the app shows outside it (the notifications, the
 * paused widget), in the interface's language: kept on the phone's storage
 * for when there is no page to ask (desktop/integration.js sends them). Each
 * has an Android resource to fall back on, in the phone's language.
 *
 * A file rather than preferences: the background update check runs in a
 * process of its own, and reads what the main one wrote.
 */
object Words {
    private val file get() = File(DannifyApp.instance.filesDir, "update-words.json")
    @Volatile private var kept: JSONObject? = null
    @Volatile private var keptAt = -1L

    /** The page's words: {channel, title, text, paused, lang, ...}. */
    fun keep(words: JSONObject) {
        runCatching {
            file.writeText(words.toString())
            kept = words
            keptAt = file.lastModified()
        }
    }

    /** The page's word for *key*, else the resource *fallback*. */
    fun get(key: String, fallback: Int): String =
        read().optString(key).ifEmpty { DannifyApp.instance.getString(fallback) }

    /** The interface's language ("en", "sw"…), or "" before the page has said. */
    fun lang(): String = read().optString("lang").substringBefore('-')

    private fun read(): JSONObject {
        val at = runCatching { file.lastModified() }.getOrDefault(0L)
        kept?.let { if (at == keptAt) return it }
        val words = runCatching { JSONObject(file.readText()) }.getOrDefault(JSONObject())
        kept = words
        keptAt = at
        return words
    }
}
