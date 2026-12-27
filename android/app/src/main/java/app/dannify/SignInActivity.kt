package app.dannify

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.enableEdgeToEdge
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.ProfileStore
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject

/**
 * Google's own sign-in page, as on the desktop (Backend/dannify/shell/
 * <system>/login.py): the app never sees a password. Once Google lands on YouTube
 * Music, the session's cookies are read and handed to the backend, which
 * keeps them as the desktop does.
 *
 * In a browser's frame, the way an app signs in: a bar with the way out,
 * where the page is from (and that it is a secure page), how far it has
 * loaded, and a fresh try when the phone is offline. Back steps back
 * through Google's pages before it leaves. Links that lead away from
 * Google (its help, its terms) open in the phone's own browser. In the
 * app's dark or light, as the app is.
 *
 * Where the phone's WebView allows it, the page has storage of its own (a
 * profile), so signing out wipes it completely and nothing of Google's
 * reaches the app's own page.
 */
class SignInActivity : ComponentActivity() {
    private var web: WebView? = null
    private var delivered = false
    private lateinit var host: TextView
    private lateinit var progress: ProgressBar
    private lateinit var trouble: View
    private lateinit var done: View
    private val dark = MainActivity.pageIsDark
    private val ink get() = if (dark) Color.parseColor("#E8EAED") else Color.parseColor("#1F1F1F")
    private val soft get() = if (dark) Color.parseColor("#9AA0A6") else Color.parseColor("#5F6368")
    private val paper get() = if (dark) Color.parseColor("#1F1F1F") else Color.WHITE

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        // Google's page follows the app's light or dark (prefers-color-scheme
        // comes from the window's theme).
        setTheme(if (dark) android.R.style.Theme_Material_NoActionBar else android.R.style.Theme_Material_Light_NoActionBar)
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !dark
            isAppearanceLightNavigationBars = !dark
        }

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(paper)
        }
        setContentView(root)

        // The bar: out, where this is, again.
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(4), 0, dp(4), 0)
        }
        bar.addView(iconButton(R.drawable.ic_signin_close, R.string.sign_in_close) { finish() }, LinearLayout.LayoutParams(dp(48), dp(48)))
        val words = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(8), 0, dp(8), 0)
        }
        words.addView(TextView(this).apply {
            text = getString(R.string.sign_in_title)
            setTextColor(ink)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
            typeface = Typeface.DEFAULT_BOLD
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        })
        val where = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        where.addView(ImageView(this).apply {
            setImageResource(R.drawable.ic_signin_lock)
            imageTintList = ColorStateList.valueOf(soft)
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }, LinearLayout.LayoutParams(dp(12), dp(12)).apply { marginEnd = dp(4) })
        host = TextView(this).apply {
            text = "accounts.google.com"
            setTextColor(soft)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f)
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.MIDDLE
        }
        where.addView(host)
        words.addView(where)
        bar.addView(words, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        bar.addView(iconButton(R.drawable.ic_signin_reload, R.string.sign_in_reload) { web?.reload() }, LinearLayout.LayoutParams(dp(48), dp(48)))
        root.addView(bar, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(60)))

        // How far the page has loaded: a line under the bar, gone once it has.
        progress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progressTintList = ColorStateList.valueOf(getColor(R.color.dannify_accent))
            progressBackgroundTintList = ColorStateList.valueOf(Color.TRANSPARENT)
        }
        root.addView(progress, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(3)))
        root.addView(View(this).apply { setBackgroundColor(if (dark) Color.parseColor("#3C4043") else Color.parseColor("#E0E0E0")) },
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 1))

        val stage = FrameLayout(this)
        root.addView(stage, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))

        ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            val keyboard = insets.getInsets(WindowInsetsCompat.Type.ime())
            view.setPadding(bars.left, bars.top, bars.right, maxOf(bars.bottom, keyboard.bottom))
            WindowInsetsCompat.CONSUMED
        }

        val view = WebView(this)
        if (WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)) {
            ProfileStore.getInstance().getOrCreateProfile(PROFILE)
            WebViewCompat.setProfile(view, PROFILE)
        }
        view.setBackgroundColor(paper)
        view.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            // The phone's own Chrome, as Google expects to see it: an
            // in-app page says so in its name, and Google turns it away.
            userAgentString = userAgentString.replace("; wv)", ")").replace(Regex("""Version/\S+ """), "")
        }
        cookies().setAcceptThirdPartyCookies(view, true)
        view.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(page: WebView, percent: Int) {
                progress.progress = percent
                progress.visibility = if (percent >= 100) View.INVISIBLE else View.VISIBLE
            }
        }
        view.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(page: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                if (url.scheme != "https" && url.scheme != "http") return true
                // Google's and YouTube's pages stay here; anything else (help,
                // terms, a site linked from them) opens in the browser.
                if (isGoogle(url.host)) return false
                openOutside(url)
                return true
            }

            override fun onPageStarted(page: WebView, url: String, favicon: android.graphics.Bitmap?) {
                host.text = Uri.parse(url).host ?: ""
                trouble.visibility = View.GONE
            }

            override fun onPageFinished(page: WebView, url: String) {
                val where = Uri.parse(url).host ?: return
                if (where == "music.youtube.com" || where == "www.youtube.com") collect()
            }

            override fun onReceivedError(page: WebView, request: WebResourceRequest, error: WebResourceError) {
                // The page itself could not load (offline, a dropped
                // connection): said plainly, with a fresh try.
                if (request.isForMainFrame) trouble.visibility = View.VISIBLE
            }
        }
        stage.addView(view, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        trouble = notice(R.drawable.ic_signin_offline, R.string.sign_in_failed_title, R.string.sign_in_failed_text, R.string.sign_in_retry) {
            trouble.visibility = View.GONE
            web?.reload()
        }
        stage.addView(trouble, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        done = notice(R.drawable.ic_signin_done, R.string.sign_in_done, 0, 0, null)
        stage.addView(done, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        web = view

        // Back goes back through Google's pages first, then out.
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                val page = web
                if (page != null && page.canGoBack() && trouble.visibility != View.VISIBLE) page.goBack() else finish()
            }
        })
        view.loadUrl(LOGIN_URL)
    }

    private fun collect() {
        if (delivered) return
        val raw = cookies().getCookie(ORIGIN) ?: return
        val found = JSONObject()
        for (part in raw.split(';')) {
            val cut = part.indexOf('=')
            if (cut <= 0) continue
            val name = part.substring(0, cut).trim()
            val value = part.substring(cut + 1).trim()
            if (value.isNotEmpty()) found.put(name, value)
        }
        // The session is still settling until Google has set these.
        if (!found.has("__Secure-3PAPISID") && !found.has("SAPISID")) return
        deliver(found)
        // A moment to see it worked, rather than the window vanishing.
        done.visibility = View.VISIBLE
        done.alpha = 0f
        done.animate().alpha(1f).setDuration(180).start()
        done.postDelayed({ finish() }, 900)
    }

    private fun deliver(cookies: JSONObject?) {
        if (delivered) return
        delivered = true
        val then = pending
        pending = null
        then?.invoke(cookies)
    }

    override fun onDestroy() {
        // Closed without signing in.
        deliver(null)
        web?.destroy()
        web = null
        super.onDestroy()
    }

    private fun openOutside(url: Uri) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE))
        } catch (_: ActivityNotFoundException) {
            // no browser: the link goes nowhere
        }
    }

    private fun iconButton(icon: Int, label: Int, onTap: () -> Unit) = ImageButton(this).apply {
        setImageResource(icon)
        imageTintList = ColorStateList.valueOf(ink)
        contentDescription = getString(label)
        val ripple = TypedValue()
        context.theme.resolveAttribute(android.R.attr.selectableItemBackgroundBorderless, ripple, true)
        setBackgroundResource(ripple.resourceId)
        setOnClickListener { onTap() }
    }

    /** A message over the page: a mark, a headline, a line, and a button. */
    private fun notice(icon: Int, title: Int, text: Int, button: Int, onTap: (() -> Unit)?): View =
        LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(32), dp(32), dp(32), dp(32))
            setBackgroundColor(paper)
            isClickable = true
            visibility = View.GONE
            addView(ImageView(context).apply {
                setImageResource(icon)
                imageTintList = ColorStateList.valueOf(if (onTap == null) getColor(R.color.dannify_accent) else soft)
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            }, LinearLayout.LayoutParams(dp(56), dp(56)).apply { bottomMargin = dp(16) })
            addView(TextView(context).apply {
                setText(title)
                setTextColor(ink)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 20f)
                typeface = Typeface.DEFAULT_BOLD
                gravity = Gravity.CENTER
            })
            if (text != 0) {
                addView(TextView(context).apply {
                    setText(text)
                    setTextColor(soft)
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
                    gravity = Gravity.CENTER
                    setPadding(0, dp(8), 0, 0)
                })
            }
            if (button != 0 && onTap != null) {
                addView(Button(context).apply {
                    setText(button)
                    isAllCaps = false
                    setTextColor(Color.parseColor("#0B0B0B"))
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
                    typeface = Typeface.DEFAULT_BOLD
                    stateListAnimator = null
                    background = GradientDrawable().apply {
                        cornerRadius = dp(26).toFloat()
                        setColor(getColor(R.color.dannify_accent))
                    }
                    setPadding(dp(28), 0, dp(28), 0)
                    setOnClickListener { onTap() }
                }, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(52)).apply { topMargin = dp(24) })
            }
        }

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()

    companion object {
        private const val PROFILE = "google-sign-in"
        private const val ORIGIN = "https://music.youtube.com"
        private const val LOGIN_URL =
            "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fmusic.youtube.com%2F"

        private var pending: ((JSONObject?) -> Unit)? = null

        // Google's sign-in pages, its countries' (google.co.ke), YouTube's,
        // and what they load from.
        private fun isGoogle(host: String?): Boolean {
            val h = host?.lowercase() ?: return false
            if (h == "youtube.com" || h.endsWith(".youtube.com") || h == "youtu.be") return true
            if (h.endsWith(".gstatic.com") || h.endsWith(".googleusercontent.com") || h.endsWith(".googleapis.com")) return true
            return Regex("""(^|\.)google(\.com?)?\.[a-z]{2,3}$""").containsMatchIn(h) || h == "google.com" || h.endsWith(".google.com")
        }

        fun start(done: (JSONObject?) -> Unit) {
            pending?.invoke(null)
            pending = done
            val from: android.content.Context = WebHost.activity ?: DannifyApp.instance
            val intent = Intent(from, SignInActivity::class.java)
            if (from !is Activity) intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            from.startActivity(intent)
        }

        /** Sign-out: everything Google's page kept, gone. */
        fun clearSession(done: (Boolean) -> Unit) {
            if (WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)) {
                val store = ProfileStore.getInstance()
                store.getProfile(PROFILE)?.cookieManager?.removeAllCookies { done(true) } ?: done(true)
                return
            }
            // One cookie jar for the whole app: only Google's go, by expiring
            // each of them; the app's own page keeps its session.
            val manager = CookieManager.getInstance()
            for (site in listOf("https://music.youtube.com", "https://www.youtube.com", "https://accounts.google.com", "https://www.google.com")) {
                val raw = manager.getCookie(site) ?: continue
                for (part in raw.split(';')) {
                    val name = part.substringBefore('=').trim()
                    if (name.isEmpty()) continue
                    for (domain in listOf(".youtube.com", ".google.com", "")) {
                        val where = if (domain.isEmpty()) "" else "; Domain=$domain"
                        manager.setCookie(site, "$name=; Max-Age=0; Path=/$where")
                    }
                }
            }
            manager.flush()
            done(true)
        }

        private fun cookies(): CookieManager =
            if (WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)) {
                ProfileStore.getInstance().getOrCreateProfile(PROFILE).cookieManager
            } else {
                CookieManager.getInstance()
            }
    }
}
