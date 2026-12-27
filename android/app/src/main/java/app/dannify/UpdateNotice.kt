package app.dannify

import android.Manifest
import android.app.ActivityManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.provider.Settings
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import org.json.JSONObject
import java.io.File

/**
 * The notifications Dannify posts of its own about itself (the music's is
 * Media3's): a new version is ready, once for each version and never while
 * Dannify is on screen, where the app says so itself; and, after an update
 * Dannify installed, that it is updated, to open it again.
 *
 * Found by the page while the app runs (model/updates.js), or by
 * [UpdateCheck] while it does not. Their words are the page's, in the
 * interface's language, kept for when there is no page to ask ([Words]).
 */
object UpdateNotice {
    private const val CHANNEL = "updates"
    // Said as it happens, on top of what is on screen: the app just closed
    // to update, and this is the way back into it.
    private const val CHANNEL_DONE = "updated"
    private const val ID = 2001
    private const val ID_DONE = 2002
    private const val REQUEST_OPEN = 30
    private const val REQUEST_OPEN_UPDATED = 31
    // An install started this long ago is not the one that just finished.
    private const val FRESH_MS = 30 * 60 * 1000L

    private val app get() = DannifyApp.instance
    // Files rather than preferences: the background check runs in a process
    // of its own, and each reads what the other wrote.
    private val toldFile get() = File(app.filesDir, "update-told.txt")
    private val startedFile get() = File(app.filesDir, "update-started.json")
    private var answer: ((Boolean) -> Unit)? = null

    /** The page's words: {channel, title, text, …}, "{version}" in the title. */
    fun keepWords(words: JSONObject) = Words.keep(words)

    /** Version *version* is out (any thread). */
    fun found(version: String) {
        if (version.isEmpty() || !allowed() || dannifyOnScreen()) return
        if (runCatching { toldFile.readText().trim() }.getOrNull() == version) return
        val title = Words.get("title", R.string.update_title).replace("{version}", version)
        val text = Words.get("text", R.string.update_text)
        channel(CHANNEL, Words.get("channel", R.string.update_channel), NotificationManager.IMPORTANCE_DEFAULT)
        val notice = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_dannify)
            .setColor(0xFF1ED760.toInt())
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(MainActivity.routeIntent(app, "update", REQUEST_OPEN))
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .setCategory(NotificationCompat.CATEGORY_RECOMMENDATION)
            .build()
        runCatching {
            manager().notify(ID, notice)
            toldFile.writeText(version)
        }
    }

    /** The update is being installed, or was: the notice has done its job. */
    fun clear() {
        manager().cancel(ID)
    }

    /**
     * An update of Dannify's own is about to be installed (Installer): kept
     * on the phone's storage, so the new version, starting in a new process,
     * knows it was asked for here, and whether Dannify was on screen.
     */
    fun installing(version: String, onScreen: Boolean) {
        clear()
        runCatching {
            startedFile.writeText(
                JSONObject().put("version", version).put("at", System.currentTimeMillis()).put("onScreen", onScreen).toString()
            )
        }
    }

    /** It did not install after all. */
    fun installFailed() {
        runCatching { startedFile.delete() }
    }

    /**
     * Dannify was replaced by a new version (the package was replaced, or
     * the install session said so; whichever comes first). Only after an
     * update installed from Dannify: the way back is a notification to tap
     * and, before Android 10 (which lets an app open itself from the
     * background only until then), Dannify opened straight away.
     */
    fun afterUpdate(fromInstaller: Boolean) {
        val started = runCatching { JSONObject(startedFile.readText()) }.getOrNull() ?: return
        val version = plain(started.optString("version"))
        // The old version, hearing of it before it is closed: the new one
        // will say it.
        if (fromInstaller && version.isNotEmpty() && version != plain(BuildConfig.VERSION_NAME)) return
        runCatching { startedFile.delete() }
        if (System.currentTimeMillis() - started.optLong("at") > FRESH_MS) return
        clear()
        if (Build.VERSION.SDK_INT < 29 && started.optBoolean("onScreen")) {
            runCatching {
                app.startActivity(
                    Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                )
                return
            }.onFailure { Log.w("Dannify", "Dannify could not open after its update", it) }
        }
        if (!allowed()) return
        val shown = version.ifEmpty { plain(BuildConfig.VERSION_NAME) }
        val title = Words.get("updatedTitle", R.string.updated_title).replace("{version}", shown)
        val text = Words.get("updatedText", R.string.updated_text)
        channel(CHANNEL_DONE, Words.get("updatedChannel", R.string.updated_channel), NotificationManager.IMPORTANCE_HIGH)
        val open = PendingIntent.getActivity(
            app, REQUEST_OPEN_UPDATED,
            Intent(app, MainActivity::class.java).setAction(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val notice = NotificationCompat.Builder(app, CHANNEL_DONE)
            .setSmallIcon(R.drawable.ic_stat_dannify)
            .setColor(0xFF1ED760.toInt())
            .setContentTitle(title)
            .setContentText(text)
            .setContentIntent(open)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_STATUS)
            .setTimeoutAfter(FRESH_MS)
            .build()
        runCatching { manager().notify(ID_DONE, notice) }
    }

    // A debug build's own "-dev" is not part of the version.
    private fun plain(version: String) = version.removeSuffix("-dev")

    /** Dannify is open again: the way back has done its job. */
    fun clearUpdated() {
        manager().cancel(ID_DONE)
    }

    /** "on": Dannify may notify; "ask": Android's question has not been
     *  answered yes (asking may show it, or not, if it was refused twice). */
    fun state(): String = if (allowed()) "on" else "ask"

    /** Android's own question, from the screen (main thread). */
    fun ask(done: (Boolean) -> Unit) {
        if (allowed() || Build.VERSION.SDK_INT < 33) return done(allowed())
        val activity = WebHost.activity as? MainActivity ?: return done(false)
        answer?.invoke(false)
        answer = done
        activity.askToNotify()
    }

    /** What Android said (MainActivity). */
    fun answered(yes: Boolean) {
        val done = answer ?: return
        answer = null
        done(yes)
    }

    /** Android's page for Dannify's notifications, to turn them on or off there. */
    fun openSettings() {
        val intent = if (Build.VERSION.SDK_INT >= 26) {
            Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, app.packageName)
        } else {
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, android.net.Uri.parse("package:${app.packageName}"))
        }
        app.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    fun allowed(): Boolean {
        if (Build.VERSION.SDK_INT >= 33 &&
            app.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return false
        return NotificationManagerCompat.from(app).areNotificationsEnabled()
    }

    private fun manager() = app.getSystemService(NotificationManager::class.java)

    /** A channel, named in the interface's language (named again each time:
     *  a new language follows). */
    fun channel(id: String, name: String, importance: Int) {
        if (Build.VERSION.SDK_INT >= 26) manager().createNotificationChannel(NotificationChannel(id, name, importance))
    }

    // Asked from the background check's own process too: whether the app's
    // main process has a screen up.
    private fun dannifyOnScreen(): Boolean {
        val manager = app.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        return manager.runningAppProcesses.orEmpty().any {
            it.processName == app.packageName &&
                it.importance <= ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND
        }
    }
}
