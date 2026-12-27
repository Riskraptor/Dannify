package app.dannify

import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.Log
import org.json.JSONObject
import java.io.File
import kotlin.concurrent.thread

/**
 * Installing an update the backend has fetched and checked against the
 * release key (Backend/dannify/updates.py), through a session of Android's
 * own installer: written in, then committed.
 *
 * Android asks once whether Dannify may install apps (asked ahead, in the
 * first-run welcome and on the update page: [askPermission]). From Android 12
 * an update of Dannify by Dannify then needs no confirming at all
 * ([PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED]: the app updates
 * itself, targets a recent Android and declares
 * UPDATE_PACKAGES_WITHOUT_USER_ACTION); before that, and whenever Android
 * still wants it, Android asks to confirm. Play Protect looks at every
 * install, and may ask too.
 *
 * Installing replaces the running app, which closes. It comes back by a
 * notification ([UpdateNotice.afterUpdate]): Android lets an app open itself
 * from the background only before Android 10.
 *
 * The interface is answered only when Android has: an update waiting on the
 * install permission carries on by itself once the person comes back with it
 * allowed, and a confirmation they cancel answers "not installed", so the
 * interface's "be right back" screen goes and the music comes back
 * (model/restart.js).
 */
object Installer {
    /** An update waiting on Android's "install unknown apps" switch. */
    private var waiting: Pair<String, (Boolean) -> Unit>? = null
    /** The answer owed for the install Android is working on. */
    private var owed: ((Boolean) -> Unit)? = null
    /** Asked whether Dannify may install apps, and gone to Android's page for it. */
    private var asking: ((Boolean) -> Unit)? = null
    private var leftForSettings = false

    /** Why the last install did not happen, for the page: "", "cancelled",
     *  "blocked" (Play Protect, or the phone's own rules), "storage",
     *  "incompatible", "permission" or "failed". */
    @Volatile var lastError = ""
        private set

    private val app get() = DannifyApp.instance
    private val main = Handler(Looper.getMainLooper())

    /** Whether Dannify may install its updates (always before Android 8,
     *  where installing from the browser already allowed it). */
    fun canInstall(): Boolean = Build.VERSION.SDK_INT < 26 || app.packageManager.canRequestPackageInstalls()

    /** "on", "ask" (Android's page can allow it) or "none" (this device has
     *  no such page: some televisions). */
    fun permissionState(): String = when {
        canInstall() -> "on"
        settingsIntent().resolveActivity(app.packageManager) != null -> "ask"
        else -> "none"
    }

    private fun settingsIntent() =
        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${app.packageName}"))

    /**
     * Android's page where Dannify is allowed to install apps; *done* hears
     * whether it is, once the person is back. (From Android 11, Android may
     * end the app as the switch is turned on: the page then starts again and
     * reads it afresh.)
     */
    fun askPermission(done: (Boolean) -> Unit) {
        if (canInstall()) return done(true)
        asking?.invoke(false)
        asking = done
        leftForSettings = false
        if (!openSettings()) {
            asking = null
            done(false)
        }
    }

    private fun openSettings(): Boolean {
        val from = WebHost.activity
        return try {
            if (from != null) from.startActivity(settingsIntent())
            else app.startActivity(settingsIntent().addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            true
        } catch (e: ActivityNotFoundException) {
            Log.w("Dannify", "no page to allow installing apps", e)
            false
        }
    }

    /**
     * *path*, only if it is an update the backend fetched: an .apk in its
     * updates folder (data/updates, Backend/dannify/routes/updates.py). The
     * path comes from the page, and every frame of it hears the bridge.
     */
    fun vetted(path: String, updates: File): File? {
        if (path.isEmpty()) return null
        return try {
            val file = File(path).canonicalFile
            val root = updates.canonicalFile
            if (file.parentFile == root && file.name.endsWith(".apk") && file.isFile) file else null
        } catch (_: java.io.IOException) {
            null
        }
    }

    fun install(path: String, done: (Boolean) -> Unit) {
        lastError = ""
        val apk = vetted(path, File(app.filesDir, "data/updates"))
        if (apk == null) {
            lastError = "failed"
            return done(false)
        }
        if (!canInstall()) {
            // The one-time permission, in Android's own settings.
            waiting?.second?.invoke(false)
            waiting = apk.path to done
            leftForSettings = false
            if (!openSettings()) {
                waiting = null
                lastError = "permission"
                done(false)
            }
            return
        }
        commit(apk.path, done)
    }

    /** Dannify went out of sight (MainActivity.onPause): to Android's page, if asked. */
    fun paused() {
        if (asking != null || waiting != null) leftForSettings = true
    }

    /** Back in the app (MainActivity.onResume): the answer, and an update that
     *  waited on it carries on if allowed. */
    fun resumed() {
        if (!leftForSettings) return
        leftForSettings = false
        val allowed = canInstall()
        asking?.let {
            asking = null
            it(allowed)
        }
        val (path, done) = waiting ?: return
        waiting = null
        if (allowed) commit(path, done)
        else {
            lastError = "permission"
            done(false)
        }
    }

    /** What Android said about the install (InstallResult). */
    fun finished(ok: Boolean, error: String = "") {
        if (!ok) lastError = error.ifEmpty { "failed" }
        val done = owed ?: return
        owed = null
        done(ok)
    }

    // The update (30-40 MB) written into the installer's session on a thread
    // of its own: on the main thread it held the screen still for the copy.
    // Committed back on the main thread, where the answers are kept.
    private fun commit(path: String, done: (Boolean) -> Unit) {
        val file = File(path)
        val onScreen = MainActivity.visible
        thread(name = "dannify-install") {
            val written = runCatching {
                val installer = app.packageManager.packageInstaller
                val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
                    setAppPackageName(app.packageName)
                    setSize(file.length())
                    // Dannify is the installer of its own updates, and asks for
                    // none to be confirmed where Android allows it (see above).
                    if (Build.VERSION.SDK_INT >= 30) setInstallerPackageName(app.packageName)
                    if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
                }
                val id = installer.createSession(params)
                try {
                    installer.openSession(id).use { session ->
                        session.openWrite("dannify.apk", 0, file.length()).use { out ->
                            file.inputStream().use { it.copyTo(out) }
                            session.fsync(out)
                        }
                    }
                } catch (e: Exception) {
                    runCatching { installer.abandonSession(id) }
                    throw e
                }
                id to versionOf(file)
            }
            main.post {
                written.fold(
                    onSuccess = { (id, version) -> send(id, version, onScreen, done) },
                    onFailure = { failed(it, done) },
                )
            }
        }
    }

    private fun send(id: Int, version: String, onScreen: Boolean, done: (Boolean) -> Unit) {
        try {
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
            val result = PendingIntent.getBroadcast(app, id, Intent(app, InstallResult::class.java), flags)
            // An answer still owed for an earlier install: not installed.
            owed?.invoke(false)
            owed = done
            UpdateNotice.installing(version, onScreen)
            app.packageManager.packageInstaller.openSession(id).use { it.commit(result.intentSender) }
        } catch (e: Exception) {
            if (owed === done) owed = null
            runCatching { app.packageManager.packageInstaller.abandonSession(id) }
            failed(e, done)
        }
    }

    private fun failed(e: Throwable, done: (Boolean) -> Unit) {
        Log.w("Dannify", "the update could not be installed", e)
        lastError = if (e is java.io.IOException) "storage" else "failed"
        UpdateNotice.installFailed()
        done(false)
    }

    private fun versionOf(file: File): String = runCatching {
        @Suppress("DEPRECATION")
        app.packageManager.getPackageArchiveInfo(file.path, 0)?.versionName
    }.getOrNull() ?: ""

    /** For the page: the install permission and the last install's trouble. */
    fun describe(): String = JSONObject().put("permission", permissionState()).put("error", lastError).toString()
}

/** Android's answer about an install: asking the person to confirm, if it has to. */
class InstallResult : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                if (confirm == null) {
                    Installer.finished(false)
                    return
                }
                confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                try {
                    context.startActivity(confirm)
                } catch (e: Exception) {
                    // Out of sight by now, and Android would not show it.
                    Log.w("Dannify", "the install could not be confirmed", e)
                    Installer.finished(false, "failed")
                }
            }
            // Installed. Updating itself, Dannify was replaced and this is the
            // new version hearing of it: it is opened where Android allows.
            PackageInstaller.STATUS_SUCCESS -> {
                Installer.finished(true)
                UpdateNotice.afterUpdate(fromInstaller = true)
            }
            else -> {
                Log.w("Dannify", "update not installed: $status ${intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)}")
                UpdateNotice.installFailed()
                Installer.finished(
                    false,
                    when (status) {
                        PackageInstaller.STATUS_FAILURE_ABORTED -> "cancelled"
                        PackageInstaller.STATUS_FAILURE_BLOCKED -> "blocked"
                        PackageInstaller.STATUS_FAILURE_STORAGE -> "storage"
                        PackageInstaller.STATUS_FAILURE_INCOMPATIBLE, PackageInstaller.STATUS_FAILURE_CONFLICT -> "incompatible"
                        else -> "failed"
                    },
                )
            }
        }
    }
}

/** Dannify was replaced by a new version of itself (any installer's doing). */
class PackageReplaced : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) UpdateNotice.afterUpdate(fromInstaller = false)
    }
}
