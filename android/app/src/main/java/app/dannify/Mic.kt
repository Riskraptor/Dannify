package app.dannify

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import android.util.Log
import android.webkit.PermissionRequest
import androidx.activity.ComponentActivity
import androidx.lifecycle.Lifecycle

/**
 * The microphone, for Name that song (frontend/src/model/recognize/).
 *
 * The page asks first, in its own words, why it wants it; Android's question
 * comes only after the person says yes to that, at the moment it is needed
 * ([ask]). Afterwards the page can tell "said no" (it may ask again) from
 * "said no for good" (only Android's settings can change it: [openSettings]).
 *
 * The page gets the microphone ([grant]) only when all of these hold: it is
 * the app's own page, Android has given Dannify the microphone, Dannify is on
 * screen, and the page has said its listening screen is showing
 * ([listening]). Put away, the page is told at once ([screenGone]) and stops.
 */
object Mic {
    private const val PREFS = "dannify-mic"
    private const val ASKED = "asked"

    @Volatile private var listening = false
    private var answer: ((String) -> Unit)? = null

    private val app: Context get() = DannifyApp.instance

    fun granted(): Boolean =
        app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    /**
     * 'granted', 'ask' (never asked), 'denied' (said no; may be asked again),
     * 'blocked' (said no for good), or 'none' (no microphone at all).
     */
    fun state(): String {
        if (!app.packageManager.hasSystemFeature(PackageManager.FEATURE_MICROPHONE)) return "none"
        if (granted()) return "granted"
        val asked = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(ASKED, false)
        val activity = WebHost.activity
        return refusal(asked, activity?.shouldShowRequestPermissionRationale(Manifest.permission.RECORD_AUDIO))
    }

    /** After a no: Android explains again only while it may still be asked. */
    internal fun refusal(asked: Boolean, rationale: Boolean?): String = when {
        !asked || rationale == null -> "ask"
        rationale -> "denied"
        else -> "blocked"
    }

    /** Android's own question (main thread); *done* gets [state] afterwards. */
    fun ask(done: (String) -> Unit) {
        if (granted()) return done("granted")
        val activity = WebHost.activity as? MainActivity ?: return done(state())
        answer?.invoke(state())
        answer = done
        activity.askForMic()
    }

    /** What Android said (MainActivity). */
    fun answered(yes: Boolean) {
        app.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(ASKED, true).apply()
        val done = answer ?: return
        answer = null
        done(if (yes) "granted" else state())
    }

    /** Android's page for Dannify, where its permissions are. */
    fun openSettings() {
        val intent = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${app.packageName}"))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        runCatching { app.startActivity(intent) }.onFailure { Log.w("Dannify", "app settings did not open", it) }
    }

    /** The page's listening screen is showing (or no longer). */
    fun listening(on: Boolean) {
        listening = on
    }

    /** Dannify went out of sight: the page stops listening now. */
    fun screenGone() {
        if (!listening) return
        listening = false
        WebHost.evaluate("window.dispatchEvent(new Event('dannify:app-hidden'))")
    }

    /** Dannify is on screen: started, which it still is behind Android's own
     *  permission dialog (whose answer can come before it is resumed). */
    private fun onScreen(): Boolean =
        (WebHost.activity as? ComponentActivity)?.lifecycle?.currentState?.isAtLeast(Lifecycle.State.STARTED) == true

    /** The page's getUserMedia (WebHost's WebChromeClient, main thread). */
    fun grant(request: PermissionRequest) {
        val wanted = request.resources.toList()
        val ok = PermissionRequest.RESOURCE_AUDIO_CAPTURE in wanted &&
            WebHost.ownPage(request.origin) && granted() && listening && onScreen()
        if (ok) {
            // The microphone only, whatever else was asked with it.
            request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
        } else {
            Log.i("Dannify", "the page's ${wanted.joinToString()} was refused")
            request.deny()
        }
    }
}
