package app.dannify

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.os.Build
import android.util.Log
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * A look for a new version twice a day, with the app closed: the release's
 * own description of itself (packaging/publish.ps1 writes it beside every
 * release), and an [UpdateNotice] if it has a build for this phone that is
 * newer. In a process of its own, so the backend is not started for it.
 *
 * Fetching and checking the update itself is the backend's, when the app is
 * opened (Backend/dannify/updates.py): this only says that there is one.
 */
class UpdateCheck : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        thread(name = "dannify-update-check") {
            runCatching { look() }.onFailure { Log.i("Dannify", "update check: ${it.message}") }
            jobFinished(params, false)
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true

    /**
     * Where the release's description is: the repository updates were moved
     * to, when the owner has moved them (said in the signed live file; the
     * backend writes it here, Backend/dannify/control.py), else the one this
     * build came from.
     */
    private fun latest(): List<String> {
        val moved = runCatching { File(filesDir, "data/update-source.txt").readText().trim() }.getOrDefault("")
        if (REPO_NAME.matches(moved) && moved != REPO) {
            return listOf("https://github.com/$moved/releases/latest/download/latest.json")
        }
        // Dannify's own website first: it carries the newest release's
        // description too, and GitHub's downloads can crawl from some
        // networks (Kenya's, at times). GitHub stays the last word.
        return MIRRORS + "https://github.com/$REPO/releases/latest/download/latest.json"
    }

    /** The release's description from the first place that answers. */
    private fun fetch(url: String): String? {
        val connection = URL(url).openConnection() as HttpURLConnection
        connection.connectTimeout = 15_000
        connection.readTimeout = 15_000
        connection.setRequestProperty("User-Agent", "Dannify-Updater")
        return try {
            if (connection.responseCode != 200) null
            else connection.inputStream.bufferedReader().use { it.readText() }
        } catch (_: Exception) {
            null
        } finally {
            connection.disconnect()
        }
    }

    private fun look() {
        val release = latest().firstNotNullOfOrNull { url ->
            fetch(url)?.let { runCatching { JSONObject(it) }.getOrNull() }?.takeIf { versionOf(it).isNotEmpty() }
        } ?: return
        val version = versionOf(release)
        if (!newer(version, BuildConfig.VERSION_NAME)) return
        // Only a release with this phone's build in it is an update for it.
        val wanted = "android-Dannify-$version-${arch()}.apk"
        if (filesOf(release).contains(wanted)) UpdateNotice.found(version)
    }

    companion object {
        private const val JOB = 4101
        private const val REPO = "Riskraptor/Dannify"
        // The website's copies of the newest release's latest.json (its build
        // mirrors the release, Backend/dannify/updates.py MANIFEST_HOSTS).
        private val MIRRORS = listOf(
            "https://dannify.kavangi.co.ke/latest.json",
            "https://dannify-app.vercel.app/latest.json",
        )
        private val REPO_NAME = Regex("^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")

        /**
         * Once, at every start: Android keeps it, across restarts too, and
         * runs it when it suits the phone (on a network, with the battery
         * not low, batched with other apps' work), at most twice a day. A
         * few kilobytes each time.
         */
        fun schedule(context: Context) {
            val jobs = context.getSystemService(JobScheduler::class.java) ?: return
            // Kept as it is, unless it was set up by a version that asked
            // for less (no care for the battery).
            val pending = jobs.getPendingJob(JOB)
            if (pending != null && pending.isRequireBatteryNotLow) return
            val job = JobInfo.Builder(JOB, ComponentName(context, UpdateCheck::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setRequiresBatteryNotLow(true)
                .setPeriodic(PERIOD, FLEX)
                .setPersisted(true)
                .build()
            runCatching { jobs.schedule(job) }
        }

        private const val PERIOD = 12 * 60 * 60 * 1000L
        private const val FLEX = 2 * 60 * 60 * 1000L

        private fun arch(): String {
            val abi = Build.SUPPORTED_ABIS.firstOrNull().orEmpty()
            return when {
                abi.startsWith("x86") -> "x86_64"
                // A 32-bit TV or stick: the arm64 file cannot install on it.
                abi.startsWith("armeabi") -> "arm32"
                else -> "arm64"
            }
        }

        /** The release's version, from GitHub's description (tag_name "v5.2.0")
         *  or the website's (version "5.2.0"); '' when neither says. */
        fun versionOf(release: JSONObject): String =
            release.optString("tag_name").ifEmpty { release.optString("version") }.trimStart('v', 'V')

        /** The names of the release's files: GitHub's "assets" or the website's "files". */
        fun filesOf(release: JSONObject): Set<String> {
            val list = release.optJSONArray("assets") ?: release.optJSONArray("files") ?: return emptySet()
            return (0 until list.length()).mapNotNull { list.optJSONObject(it)?.optString("name")?.ifEmpty { null } }.toSet()
        }

        /** 4.16.0 over 4.15.2; a build's own "-dev" is not counted. */
        fun newer(candidate: String, current: String): Boolean {
            fun parts(v: String) = v.substringBefore('-').split('.').map { it.toIntOrNull() ?: 0 }
            val a = parts(candidate)
            val b = parts(current)
            for (i in 0 until maxOf(a.size, b.size)) {
                val x = a.getOrElse(i) { 0 }
                val y = b.getOrElse(i) { 0 }
                if (x != y) return x > y
            }
            return false
        }
    }
}
