package app.dannify

import android.app.ActivityManager
import android.app.Application
import android.app.ApplicationStartInfo
import android.os.Build
import android.os.Process
import android.util.Log
import androidx.core.app.NotificationManagerCompat

/**
 * The app as a whole. Python and the backend are not started here: Android
 * starts the process for many things that need neither (the widget drawn
 * again, the update just installed, a headset's button, a reply typed into a
 * notification), and starting them here held the main thread for as long as
 * Python took, after an update for seconds. The screen starts them, on a
 * thread of their own ([Backend.start], from [MainActivity]); from Android
 * 15, which says why a process was started, already here when it was
 * started for the screen.
 */
class DannifyApp : Application() {
    override fun onCreate() {
        super.onCreate()
        instance = this
        // The background look for an update (UpdateCheck) needs none of it.
        if (processName().endsWith(":check")) return
        // A new process has no media session yet: a music notification left
        // from the one before (paused, then the process ended) has nothing
        // behind its buttons any more.
        runCatching { NotificationManagerCompat.from(this).cancel(PlaybackService.MEDIA_NOTIFICATION) }
        // Started to show the screen (Android 15 on says so): the backend
        // starts now, while the screen is made, rather than after it.
        if (startedForScreen()) {
            Log.i("Dannify", "started for the screen: the backend starts now")
            Backend.start(this)
        }
        // A widget on the home screen shows the last song again, paused: its
        // play opens the app until the page is up (PlayerWidget.kt).
        PlayerWidgets.refresh()
        UpdateCheck.schedule(this)
    }

    // Whether this process was started for an activity (the screen), as
    // Android 15 and later record it; before, not known here.
    private fun startedForScreen(): Boolean {
        if (Build.VERSION.SDK_INT < 35) return false
        return runCatching {
            val start = getSystemService(ActivityManager::class.java).getHistoricalProcessStartReasons(1).firstOrNull()
            // The newest start is this one: its pid is filled in only once the
            // process is up (0 until then); an older one has another pid.
            start != null && (start.pid == 0 || start.pid == Process.myPid()) &&
                start.startComponent == ApplicationStartInfo.START_COMPONENT_ACTIVITY
        }.getOrDefault(false)
    }

    // Before Android 9 there is no getProcessName(): the kernel says it.
    private fun processName(): String =
        if (Build.VERSION.SDK_INT >= 28) getProcessName()
        else runCatching { java.io.File("/proc/self/cmdline").readText().substringBefore('\u0000').trim() }.getOrDefault("")

    companion object {
        lateinit var instance: DannifyApp
            private set
    }
}
