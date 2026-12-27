package app.dannify

import android.util.Log
import com.chaquo.python.Python
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Your devices (Backend/dannify/devices.py) as the page hears them, also with
 * the page out of sight. The page is told through its own connection to the
 * backend, which Android holds back while the app is put away: a command
 * from another device (play, pause, a move) then waited until the app was
 * opened. The backend hands every such message to the app as well
 * (host.watch_devices), and the app puts it into the page at once, which a
 * page out of sight still runs. The page drops a message it already had (by
 * its id), so hearing one twice does nothing.
 */
object DeviceLink {
    @Volatile private var watching = false

    /** The backend is up (any thread): it hands us its messages from now on. */
    fun attach() {
        if (watching) return
        watching = true
        thread(name = "dannify-devices") {
            runCatching {
                Python.getInstance().getModule("dannify.shell.android.host").callAttr("watch_devices", Watch)
            }.onFailure {
                watching = false
                Log.w("Dannify", "devices: the backend's messages are not followed", it)
            }
        }
    }

    /** Called by the backend, from its line's thread, with one message. */
    object Watch {
        @Suppress("unused")
        fun message(json: String) {
            val script = script(json) ?: return
            WebHost.evaluateLoaded(script)
        }
    }

    /** The page's event for *json* ({type: 'device', ...}), or null when it
     *  is not one: the message read and written again, so nothing in it is
     *  ever run as script. */
    internal fun script(json: String): String? {
        val message = runCatching { JSONObject(json) }.getOrNull() ?: return null
        if (message.optString("type") != "device") return null
        val detail = message.toString()
            // Allowed in JSON, not in every JavaScript before 2019.
            .replace(" ", "\\u2028")
            .replace(" ", "\\u2029")
        return "window.dispatchEvent(new CustomEvent('dannify:device',{detail:$detail}))"
    }
}
