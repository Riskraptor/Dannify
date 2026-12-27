package app.dannify

import android.Manifest
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.util.TypedValue
import android.content.res.ColorStateList
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.enableEdgeToEdge
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import androidx.webkit.WebViewCompat
import kotlinx.coroutines.launch

/**
 * The one screen: the page (see [WebHost]), edge to edge. It draws under the
 * system's bars and is told how big they are ([Screen]); only the keyboard
 * pushes it up.
 */
class MainActivity : ComponentActivity() {
    private lateinit var frame: FrameLayout
    private var back: OnBackPressedCallback? = null
    // The first start's mark and its word that it is getting ready.
    private var welcome: View? = null
    // Android's question about notifications (Android 13 on), asked when
    // the page asks (UpdateNotice.ask): only to say an update is ready.
    private val notifyAsk = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        UpdateNotice.answered(it)
    }

    fun askToNotify() {
        if (Build.VERSION.SDK_INT >= 33) notifyAsk.launch(Manifest.permission.POST_NOTIFICATIONS)
        else UpdateNotice.answered(true)
    }

    // Android's own picker, for the page's <input type="file"> (FilePick).
    private val picker = registerForActivityResult(ActivityResultContracts.GetContent()) { FilePick.picked(it) }

    /** One file of type *mime*, from Android's picker; FilePick hears which. */
    fun pickFile(mime: String) {
        try {
            picker.launch(mime)
        } catch (_: ActivityNotFoundException) {
            FilePick.picked(null)
        }
    }

    // The phone's storage, asked for before Android 10 only, to save a
    // room's file into its public folders (FileSave); *done* either way.
    private var writeDone: (() -> Unit)? = null
    private val writeAsk = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        writeDone?.invoke()
        writeDone = null
    }

    fun askToWrite(done: () -> Unit) {
        writeDone?.invoke()
        writeDone = done
        writeAsk.launch(Manifest.permission.WRITE_EXTERNAL_STORAGE)
    }

    // The microphone, for Name that song: Android's question, asked only
    // after the page has said why in its own words (Mic.ask).
    private val micAsk = registerForActivityResult(ActivityResultContracts.RequestPermission()) {
        Mic.answered(it)
    }

    fun askForMic() {
        try {
            micAsk.launch(Manifest.permission.RECORD_AUDIO)
        } catch (_: ActivityNotFoundException) {
            Mic.answered(false)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        val splash = installSplashScreen()
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val oldWebView = webViewToUpdate()
        // The backend, now that something needs it (DannifyApp starts nothing):
        // on a thread of its own while the page is made.
        if (oldWebView == null) Backend.start(this)
        // The mark stays until the page is on screen, so it goes straight to
        // the app with nothing black between (and never longer than ten
        // seconds). A first start, which unpacks the backend and takes
        // longer, has the mark drawn by the app instead, with a word that it
        // is getting ready.
        val firstStart = !getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(READY_ONCE, false)
        val since = SystemClock.uptimeMillis()
        splash.setKeepOnScreenCondition {
            oldWebView == null && !firstStart && !painted &&
                Backend.state.value !is Backend.State.Failed &&
                SystemClock.uptimeMillis() - since < 10_000
        }

        frame = FrameLayout(this)
        setContentView(frame)
        // The page's own bottom bar runs under three-button navigation too,
        // rather than under a grey wash the system would lay over it.
        if (Build.VERSION.SDK_INT >= 29) window.isNavigationBarContrastEnforced = false
        // As the page last was: a page kept from before shows at once.
        showTheme()
        ViewCompat.setOnApplyWindowInsetsListener(frame) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            val typing = insets.isVisible(WindowInsetsCompat.Type.ime())
            val keyboard = insets.getInsets(WindowInsetsCompat.Type.ime())
            // The keyboard is the one thing the page is moved for: the bars
            // it draws under, knowing their size. With the keyboard up the
            // bottom bar is under it, and the page's foot is the keyboard's top.
            view.setPadding(0, 0, 0, if (typing) keyboard.bottom else 0)
            Screen.update(
                bars.left, bars.top, bars.right, if (typing) 0 else bars.bottom,
                resources.displayMetrics.density, resources.configuration.fontScale,
            )
            WindowInsetsCompat.CONSUMED
        }
        if (oldWebView != null) {
            showMessage(getString(R.string.webview_old), getString(R.string.webview_update)) { openStore(oldWebView) }
            return
        }

        val web = WebHost.obtain(this)
        frame.addView(web, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        if (firstStart && !painted) showWelcome()

        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                Backend.state.collect { state ->
                    when (state) {
                        is Backend.State.Up -> WebHost.load(state.ready.url)
                        is Backend.State.Failed -> showFailure()
                        Backend.State.Starting -> Unit
                    }
                }
            }
        }

        // Back is the page's while it has somewhere to go back to (a sheet,
        // Now Playing, a page opened from another), and it says so as that
        // changes. On Home with nothing open it is Android's: the app goes
        // home, still playing, and Android's back gesture shows it doing so.
        // Before Android 12 the system's back would close the app instead.
        back = object : OnBackPressedCallback(pageHasBack || Build.VERSION.SDK_INT < 31) {
            override fun handleOnBackPressed() {
                web.evaluateJavascript("window.__dannifyBack ? window.__dannifyBack() : false") { handled ->
                    if (handled != "true") moveTaskToBack(true)
                }
            }
        }.also { onBackPressedDispatcher.addCallback(this, it) }

        handleLink(intent)
        Shortcuts.publish(this)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLink(intent)
    }

    override fun onStart() {
        super.onStart()
        // On screen: a song can be started from outside now (a widget, a
        // headset) with the page out of sight again; until it has been, a
        // page that never played anything holds back its first song.
        WebHost.shown = true
        PlayerWidgets.refresh()
        // Open again after an update: its "tap to open" has done its job.
        UpdateNotice.clearUpdated()
        // So has the last song's, posted when there was no page to play it.
        PlaybackService.restingDone()
        OwnerHold.refresh()
        // Songs, an update or a room waiting for the screen to keep going.
        Ongoing.screen(true)
    }

    override fun onStop() {
        Ongoing.screen(false)
        super.onStop()
    }

    override fun onResume() {
        super.onResume()
        visible = true
        WebHost.applyScreenOn()
        // Back from Android's "install unknown apps" screen: what was asked
        // is answered, and an update that waited on it carries on.
        Installer.resumed()
        // In front again: the page asks at once whether the owner paused
        // Dannify or lifted a pause meanwhile (model/control.js).
        WebHost.evaluate("window.dispatchEvent(new Event('dannify:app-resumed'))")
    }

    override fun onPause() {
        visible = false
        Installer.paused()
        // Out of sight: Name that song stops listening at once.
        Mic.screenGone()
        super.onPause()
    }

    // Android is short of memory: what can be fetched again goes, before it has
    // to close something. On a 1 GB TV it closed Dannify while it was on screen.
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        if (level < TRIM_MEMORY_RUNNING_LOW) return
        Thread {
            runCatching {
                if (com.chaquo.python.Python.isStarted()) {
                    com.chaquo.python.Python.getInstance().getModule("dannify.shell.android.host").callAttr("trim")
                }
            }
        }.start()
    }

    override fun onDestroy() {
        WebHost.release(this)
        super.onDestroy()
    }

    /** Behind the system's bars, the page's own colour, and their icons
     *  light on dark or dark on light (or as a screen of the page's asks:
     *  Now Playing is dark whatever the theme). */
    private fun showTheme() {
        val darkUnder = barsOver ?: dark
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !darkUnder
            isAppearanceLightNavigationBars = !darkUnder
        }
        frame.setBackgroundColor(background)
    }

    /**
     * A Spotify or YouTube link shared to Dannify, or opened with it: handed
     * to the page, which opens it the way a pasted link opens.
     */
    private fun handleLink(intent: Intent?) {
        // A place in the app (the notification's Now Playing, a shortcut, a
        // widget's play): taken by the page as soon as it is up.
        if (intent?.action == ACTION_ROUTE) {
            WebBridge.pendingRoute = intent.getStringExtra(EXTRA_ROUTE) ?: return
            WebHost.evaluate("window.__dannifyOpen && window.__dannifyOpen()")
            return
        }
        val text = when (intent?.action) {
            Intent.ACTION_SEND -> intent.getStringExtra(Intent.EXTRA_TEXT)
            Intent.ACTION_VIEW -> intent.dataString
            else -> null
        } ?: return
        WebBridge.pendingLink = Regex("""(https?://\S+|spotify:\S+|dannify://\S+)""").find(text)?.value ?: return
        // The page takes it (android_take_link), now if it is up, or as soon
        // as it is.
        WebHost.evaluate("window.__dannifyOpen && window.__dannifyOpen()")
    }

    private fun showFailure() {
        welcomeDone()
        showMessage(getString(R.string.backend_failed))
    }

    /** The mark where the splash had it, the words under it, and a line that
     *  moves: Dannify is getting ready, the first time. */
    private fun showWelcome() {
        val dp = resources.displayMetrics.density
        val box = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#08080A"))
            isClickable = true
        }
        box.addView(ImageView(this).apply {
            setImageResource(R.drawable.splash_icon)
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }, FrameLayout.LayoutParams((288 * dp).toInt(), (288 * dp).toInt(), Gravity.CENTER))
        // The whole width, less a margin: words measured against the line
        // under them were cut to its width.
        val words = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding((32 * dp).toInt(), 0, (32 * dp).toInt(), 0)
        }
        words.addView(TextView(this).apply {
            setText(R.string.starting_first)
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
            typeface = android.graphics.Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
        })
        words.addView(TextView(this).apply {
            setText(R.string.starting_first_more)
            setTextColor(Color.argb(170, 255, 255, 255))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            gravity = Gravity.CENTER
            setPadding(0, (6 * dp).toInt(), 0, (18 * dp).toInt())
        })
        words.addView(ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = true
            indeterminateTintList = ColorStateList.valueOf(getColor(R.color.dannify_accent))
        }, LinearLayout.LayoutParams((140 * dp).toInt(), (4 * dp).toInt()))
        box.addView(words, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER,
        ).apply { topMargin = (190 * dp).toInt() })
        frame.addView(box, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        welcome = box
    }

    private fun welcomeDone() {
        val box = welcome ?: return
        welcome = null
        box.animate().alpha(0f).setDuration(260).withEndAction { frame.removeView(box) }.start()
    }

    /** A few words on Dannify's black instead of the page, and a button. */
    private fun showMessage(words: String, button: String? = null, onTap: () -> Unit = {}) {
        if (frame.findViewWithTag<LinearLayout>(MESSAGE) != null) return
        val gap = (24 * resources.displayMetrics.density).toInt()
        val message = LinearLayout(this).apply {
            tag = MESSAGE
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(gap, gap, gap, gap)
            setBackgroundColor(Color.parseColor("#08080A"))
            // Over the page, and taking its taps.
            isClickable = true
            addView(TextView(context).apply {
                text = words
                setTextColor(Color.WHITE)
                textSize = 16f
                gravity = Gravity.CENTER
            })
            if (button != null) {
                addView(
                    Button(context).apply {
                        text = button
                        setOnClickListener { onTap() }
                    },
                    LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                        .apply { topMargin = gap },
                )
            }
        }
        frame.addView(message, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
    }

    /**
     * The WebView's package when it is too old for the interface, or missing
     * (turned off, or never installed): the interface's colours are mixed by
     * the browser (CSS color-mix), which WebView has done since version 111.
     * Null when it is fine.
     */
    private fun webViewToUpdate(): String? {
        val current = try { WebViewCompat.getCurrentWebViewPackage(this) } catch (_: Exception) { null }
            ?: return GOOGLE_WEBVIEW
        val major = current.versionName?.substringBefore('.')?.toIntOrNull() ?: return null
        return if (major < MIN_WEBVIEW) current.packageName else null
    }

    private fun openStore(pkg: String) {
        for (address in listOf("market://details?id=$pkg", "https://play.google.com/store/apps/details?id=$pkg")) {
            try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(address)))
                return
            } catch (_: ActivityNotFoundException) {
                // no store: the web page next
            }
        }
    }

    companion object {
        const val ACTION_ROUTE = "app.dannify.ROUTE"
        const val EXTRA_ROUTE = "route"

        /** Opens the app at *route* (a page's path, or "play": the song
         *  last playing, played). */
        fun routeIntent(context: Context, route: String, request: Int): PendingIntent =
            PendingIntent.getActivity(
                context, request,
                Intent(context, MainActivity::class.java)
                    .setAction(ACTION_ROUTE)
                    .putExtra(EXTRA_ROUTE, route)
                    .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )

        /** Whether Dannify is on screen now (between onResume and onPause). */
        @Volatile var visible = false
            private set

        private const val MESSAGE = "dannify-message"
        private const val MIN_WEBVIEW = 111
        private const val GOOGLE_WEBVIEW = "com.google.android.webview"

        // The page's theme, kept for as long as the page is.
        private var dark = true
        private var background = Color.parseColor("#08080A")
        // What is under the system's bars when a screen of the page says
        // (true: dark), whatever the theme; null: the theme's.
        private var barsOver: Boolean? = null
        // Whether the page has a step back of its own to take.
        private var pageHasBack = true
        // Whether the page has been drawn since this process began.
        private var painted = false
        private const val PREFS = "dannify-app"
        private const val READY_ONCE = "ready-once"

        /** The page is on screen (it says so once it has drawn itself). */
        fun pageReady() {
            if (painted) return
            painted = true
            (WebHost.activity as? MainActivity)?.welcomeDone()
            DannifyApp.instance.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(READY_ONCE, true).apply()
        }

        /** Whether the page is dark now (the sign-in window follows it). */
        val pageIsDark: Boolean get() = dark

        /** The page has (or has not) a step back of its own to take. */
        fun canGoBack(can: Boolean) {
            pageHasBack = can
            (WebHost.activity as? MainActivity)?.back?.isEnabled = can || Build.VERSION.SDK_INT < 31
        }

        /** A screen of the page is dark (or light) under the system's bars;
         *  null: as the theme. */
        fun barsUnder(darkUnder: Boolean?) {
            barsOver = darkUnder
            (WebHost.activity as? MainActivity)?.showTheme()
        }

        /**
         * The page switched to *mode* ('dark' or 'light'). Its palette's own
         * background is read off the page itself: there are several of each.
         */
        fun themeChanged(mode: String) {
            dark = mode != "light"
            background = Color.parseColor(if (dark) "#08080A" else "#E7E9ED")
            (WebHost.activity as? MainActivity)?.showTheme()
            WebHost.evaluate("getComputedStyle(document.body).backgroundColor") { css ->
                parseCss(css)?.let { color ->
                    background = color
                    (WebHost.activity as? MainActivity)?.showTheme()
                }
            }
        }

        // "rgb(8, 8, 10)" as evaluateJavascript hands it back, quoted.
        private fun parseCss(css: String?): Int? {
            val parts = Regex("""\d+""").findAll(css ?: return null).map { it.value.toInt() }.toList()
            if (parts.size < 3) return null
            return Color.rgb(parts[0].coerceIn(0, 255), parts[1].coerceIn(0, 255), parts[2].coerceIn(0, 255))
        }
    }
}
