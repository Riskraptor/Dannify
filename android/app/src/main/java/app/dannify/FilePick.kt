package app.dannify

import android.net.Uri
import android.util.Log
import android.webkit.ValueCallback

/**
 * A file chosen for the page (`<input type="file">`: a picture or a file for
 * a listening room's chat), from Android's own picker: one file, of the kinds
 * the input accepts. Android lends Dannify that one file; no storage
 * permission is needed. The page is always answered, with nothing when the
 * picker is closed, or its input would never ask again.
 */
object FilePick {
    // The page's question still waiting for the picker (main thread).
    private var waiting: ValueCallback<Array<Uri>>? = null

    /** The page asks (WebChromeClient.onShowFileChooser); always answered. */
    fun choose(answer: ValueCallback<Array<Uri>>, accept: Array<String>?): Boolean {
        // An earlier question never answered: answered now, with nothing.
        waiting?.onReceiveValue(null)
        waiting = null
        val activity = WebHost.activity as? MainActivity
        if (activity == null) {
            answer.onReceiveValue(null)
            return true
        }
        waiting = answer
        activity.pickFile(typeFor(accept))
        return true
    }

    /** The picker closed: with a file, or none (MainActivity). */
    fun picked(uri: Uri?) {
        val answer = waiting ?: return
        waiting = null
        Log.i("Dannify", "file picker: ${if (uri == null) "closed with nothing" else "a file chosen"}")
        answer.onReceiveValue(uri?.let { arrayOf(it) })
    }

    // The one type to ask the picker for, from what the input accepts (any
    // picture; "image/png,image/jpeg"; "" for anything): one type as it is,
    // several of one kind as that kind ("image/png,image/webp": any picture),
    // else anything.
    internal fun typeFor(accept: Array<String>?): String {
        val types = accept.orEmpty()
            .flatMap { it.split(',') }
            .map { it.trim().lowercase() }
            .filter { it.isNotEmpty() }
        if (types.isEmpty()) return "*/*"
        // A file name ending (".pdf") is not a type the picker knows.
        if (types.any { !it.contains('/') }) return "*/*"
        if (types.size == 1) return types[0]
        val kinds = types.map { it.substringBefore('/') }.toSet()
        return if (kinds.size == 1) "${kinds.first()}/*" else "*/*"
    }
}
