package app.dannify

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Paint
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.SizeF
import android.view.View
import android.widget.RemoteViews
import androidx.annotation.OptIn
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.CustomCommandPendingIntentBuilder
import androidx.media3.session.PlaybackPendingIntentBuilder
import kotlin.concurrent.thread

/** The home screen's player: see [PlayerWidgets]. */
class PlayerWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        PlayerWidgets.refresh()
    }
}

/** The home screen's cover: the picture fills it, the song's buttons on it. */
class CoverWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        PlayerWidgets.refresh()
    }
}

/**
 * Dannify on the home screen, in two widgets.
 *
 * The player grows with the room it is given: the cover and play (2 x 1); the
 * song with previous, play and next and how far it has got (4 x 1); the song
 * over its buttons (4 x 2, short); the song, its clock and every button (4 x 2);
 * and under that, given the room, a row of four shortcuts or two rows of eight:
 * the songs played last and the artists played most ([WidgetPicks]).
 * The cover widget lets the picture fill it, with the song and the same
 * buttons laid on it.
 *
 * Behind both, the cover's own colours, blurred and darkened at the bottom so
 * white words read on any picture; with no cover, the theme's colour. The
 * buttons are big: play 60 to 66 dp with a glyph of 30 to 34, previous and
 * next 54 to 58 (Samsung's launcher draws a widget smaller than it says, and
 * these still land under a thumb).
 *
 * The time and the line along it are moved on once a second while the song
 * plays and the screen is on, and not at all otherwise.
 *
 * Its buttons go to the media session as a headset's would, starting it in
 * the foreground first: Android lets a widget do that, and the page may then
 * play with the app out of sight. A page that has not been on screen since
 * the app started holds back its first song, so until it has been, play
 * opens the app and plays there.
 */
@OptIn(UnstableApi::class)
object PlayerWidgets {
    private val main = Handler(Looper.getMainLooper())
    private var cover: Bitmap? = null
    // The cover's colours, blurred, for behind the player (Android 12 on,
    // where a widget's corners clip what is drawn in it).
    private var blur: Bitmap? = null
    // The colour laid on the player, from the cover (null: the theme's).
    private var tone: Int? = null
    // Which cover those are: its address (some songs have no key of their
    // own, and a key-less song never had its cover looked for).
    private var coverOf: String? = null
    private var pending = false
    private var ticking = false

    /** The page reported a change (main thread). */
    fun changed(was: MediaLink.Snapshot, now: MediaLink.Snapshot) {
        val shown = was.key == now.key && was.title == now.title && was.artist == now.artist &&
            was.playing == now.playing && was.liked == now.liked && was.cover == now.cover &&
            was.buffering == now.buffering && was.shuffle == now.shuffle &&
            was.durationMs == now.durationMs && Math.abs(now.positionAt(now.at) - was.positionAt(now.at)) < 1500
        if (!shown) refresh()
        // A launcher still busy with the tap that started the music can miss
        // that drawing (seen once on a Galaxy, which kept showing Play): play
        // and pause are drawn once more when things have settled.
        if (was.playing != now.playing) {
            main.removeCallbacks(settle)
            main.postDelayed(settle, 1_500)
        }
        if (now.playing) startTicking()
    }

    private val settle = Runnable { render() }

    /** Draw them again (a moment later, once for a burst of changes). */
    fun refresh() {
        if (pending) return
        pending = true
        main.postDelayed({
            pending = false
            render()
        }, 250)
    }

    private fun ids(c: Context, kind: Class<*>): IntArray =
        AppWidgetManager.getInstance(c).getAppWidgetIds(ComponentName(c, kind))

    private fun render() {
        val app = DannifyApp.instance
        val manager = AppWidgetManager.getInstance(app)
        val players = ids(app, PlayerWidget::class.java)
        val covers = ids(app, CoverWidget::class.java)
        if (players.isEmpty() && covers.isEmpty()) return
        val live = MediaLink.snapshot
        val s = if (live.hasTrack) live else LastPlayed.snapshot() ?: live
        val art = coverFor(s)
        if (players.isNotEmpty()) {
            val views = sized { id -> layout(app, id, s, art) }
            players.forEach { manager.updateAppWidget(it, views) }
        }
        if (covers.isNotEmpty()) {
            val views = layout(app, R.layout.widget_cover, s, art)
            covers.forEach { manager.updateAppWidget(it, views) }
        }
        if (s.playing) startTicking()
    }

    // The player's sizes: Android shows the largest that fits the room the
    // launcher gives it (older Androids, the 4 x 1 always).
    private fun sized(make: (Int) -> RemoteViews): RemoteViews =
        if (Build.VERSION.SDK_INT >= 31) {
            RemoteViews(SIZES.mapValues { (_, id) -> make(id) })
        } else {
            make(R.layout.widget_player_wide)
        }

    // The song's cover, loaded once off the main thread and kept for when the
    // app is next started without its page; meanwhile, the one kept. Its
    // colour and its blur come with it.
    private fun coverFor(s: MediaLink.Snapshot): Bitmap? {
        if (s.cover == coverOf) return cover
        coverOf = s.cover
        cover = LastPlayed.cover(s.cover)
        tone = cover?.let { CoverTone.of(it) }
        blur = cover?.let { blurOf(it) }
        if (cover == null && s.cover.isNotEmpty()) {
            val wanted = s.cover
            thread(name = "dannify-widget-cover") {
                val art = ArtworkLoader.load(wanted, 320) ?: return@thread
                val colour = CoverTone.of(art)
                val soft = blurOf(art)
                LastPlayed.saveCover(wanted, art)
                main.post {
                    if (coverOf == wanted) {
                        cover = art
                        tone = colour
                        blur = soft
                        render()
                    }
                }
            }
        }
        return cover
    }

    /**
     * The cover's colours as a soft field: shrunk to 32 px, blurred three
     * times, a little more colourful, and grown to 128 px with smoothing (the
     * launcher grows it to the widget the same way, so no edge shows).
     */
    internal fun blurOf(src: Bitmap): Bitmap? = try {
        val n = 32
        val small = Bitmap.createScaledBitmap(src, n, n, true)
        val px = IntArray(n * n)
        small.getPixels(px, 0, n, 0, 0, n, n)
        repeat(3) { boxBlur(px, n, n, 3) }
        val soft = Bitmap.createBitmap(n, n, Bitmap.Config.ARGB_8888)
        soft.setPixels(px, 0, n, 0, 0, n, n)
        val vivid = Bitmap.createBitmap(n, n, Bitmap.Config.ARGB_8888)
        val paint = Paint(Paint.FILTER_BITMAP_FLAG).apply {
            colorFilter = ColorMatrixColorFilter(ColorMatrix().apply { setSaturation(1.35f) })
        }
        Canvas(vivid).drawBitmap(soft, 0f, 0f, paint)
        Bitmap.createScaledBitmap(vivid, 128, 128, true)
    } catch (e: RuntimeException) {
        null
    }

    // A box blur over packed colours, across then down, with the edges held.
    private fun boxBlur(px: IntArray, w: Int, h: Int, r: Int) {
        val out = IntArray(px.size)
        fun pass(get: (Int, Int) -> Int, put: (Int, Int, Int) -> Unit, len: Int, lines: Int) {
            for (line in 0 until lines) {
                for (i in 0 until len) {
                    var a = 0; var rr = 0; var g = 0; var b = 0
                    for (k in -r..r) {
                        val c = get(line, (i + k).coerceIn(0, len - 1))
                        a += c ushr 24; rr += (c shr 16) and 0xFF; g += (c shr 8) and 0xFF; b += c and 0xFF
                    }
                    val m = 2 * r + 1
                    put(line, i, ((a / m) shl 24) or ((rr / m) shl 16) or ((g / m) shl 8) or (b / m))
                }
            }
        }
        pass({ y, x -> px[y * w + x] }, { y, x, c -> out[y * w + x] = c }, w, h)
        pass({ x, y -> out[y * w + x] }, { x, y, c -> px[y * w + x] = c }, h, w)
    }

    private fun layout(c: Context, id: Int, s: MediaLink.Snapshot, art: Bitmap?): RemoteViews {
        OwnerHold.look(s)?.let { return held(c, id, it) }
        return playing(c, id, s, art)
    }

    private fun has(id: Int, part: Part) = part in (PARTS[id] ?: emptySet())

    // How many shortcuts there is room for: a row of four, or two.
    private fun slotsOf(id: Int) = when (id) {
        R.layout.widget_player_large -> WidgetPicks.SLOTS
        R.layout.widget_player_tall -> WidgetPicks.SLOTS / 2
        else -> 0
    }

    // Paused by the owner: the widget says so in the owner's words, with no
    // button to start the music; a tap opens Dannify, which says the rest.
    private fun held(c: Context, id: Int, look: OwnerHold.Look) =
        RemoteViews(c.packageName, id).apply {
            val slots = slotsOf(id)
            themed(c, this, id, slots)
            if (has(id, Part.WORDS)) {
                setTextViewText(R.id.title, look.title)
                setTextViewText(R.id.artist, look.line)
            }
            if (has(id, Part.COVER)) {
                setImageViewBitmap(R.id.cover, OwnerHold.art)
                setContentDescription(R.id.cover, look.title)
            }
            setViewVisibility(R.id.play, View.GONE)
            for (button in listOf(R.id.prev, R.id.next, R.id.like, R.id.shuffle, R.id.lyrics)) {
                if (has(id, BUTTON_PART.getValue(button))) setViewVisibility(button, View.GONE)
            }
            if (has(id, Part.TIME)) setViewVisibility(R.id.time_row, View.GONE)
            if (has(id, Part.PROGRESS) && !has(id, Part.TIME)) setViewVisibility(R.id.progress, View.GONE)
            val open = MainActivity.routeIntent(c, "open", 24)
            setOnClickPendingIntent(android.R.id.background, open)
            setOnClickPendingIntent(R.id.song, open)
            if (has(id, Part.BLOCK)) setInt(R.id.artist, "setMaxLines", 3)
            // The shortcuts make way: the words sit in the middle.
            if (slots > 0) setViewVisibility(R.id.picks, View.GONE)
        }

    // The theme's own colours. A launcher lays a new drawing over the views it
    // shows, so what an earlier one changed (the cover's colour) stays unless
    // it is put back: every colour is set, every time.
    // (A colour filter wins over a tint, and none can be taken off from
    // here: each is set to the theme's colour instead.)
    private fun themed(c: Context, views: RemoteViews, id: Int, slots: Int) {
        views.setImageViewResource(R.id.bg, R.drawable.widget_bg_shape)
        tint(c, views, R.id.bg, R.color.widget_bg)
        views.setViewVisibility(R.id.scrim, View.GONE)
        if (has(id, Part.WORDS)) {
            textColor(c, views, R.id.title, R.color.widget_text)
            textColor(c, views, R.id.artist, R.color.widget_text_soft)
        }
        views.setInt(R.id.play, "setBackgroundResource", R.drawable.widget_play_bg)
        tint(c, views, R.id.play, R.color.widget_on_accent)
        for (button in listOf(R.id.prev, R.id.next, R.id.like, R.id.lyrics)) {
            if (has(id, BUTTON_PART.getValue(button))) tint(c, views, button, R.color.widget_text)
        }
        if (has(id, Part.MARK)) tint(c, views, R.id.mark, R.color.widget_text_soft)
        if (has(id, Part.TIME)) {
            textColor(c, views, R.id.elapsed, R.color.widget_text_soft)
            textColor(c, views, R.id.length, R.color.widget_text_soft)
        }
        if (has(id, Part.PROGRESS) && Build.VERSION.SDK_INT >= 31) {
            views.setColorStateList(R.id.progress, "setProgressTintList", R.color.widget_accent)
            views.setColorStateList(R.id.progress, "setProgressBackgroundTintList", R.color.widget_track)
        }
        if (has(id, Part.BLOCK)) views.setInt(R.id.artist, "setMaxLines", 1)
        for (n in 0 until slots) textColor(c, views, SLOT_LABELS[n], R.color.widget_text)
    }

    // On the cover's colours: white words and buttons, play a white disc with
    // the cover's colour in it.
    private fun onColour(views: RemoteViews, id: Int, colour: Int?, slots: Int) {
        if (has(id, Part.WORDS)) {
            views.setTextColor(R.id.title, Color.WHITE)
            views.setTextColor(R.id.artist, SOFT_WHITE)
        }
        views.setInt(R.id.play, "setBackgroundResource", R.drawable.widget_play_bg_light)
        views.setInt(R.id.play, "setColorFilter", colour ?: INK)
        for (button in listOf(R.id.prev, R.id.next, R.id.like, R.id.lyrics)) {
            if (has(id, BUTTON_PART.getValue(button))) views.setInt(button, "setColorFilter", Color.WHITE)
        }
        if (has(id, Part.MARK)) views.setInt(R.id.mark, "setColorFilter", SOFT_WHITE)
        if (has(id, Part.TIME)) {
            views.setTextColor(R.id.elapsed, SOFT_WHITE)
            views.setTextColor(R.id.length, SOFT_WHITE)
        }
        if (has(id, Part.PROGRESS) && Build.VERSION.SDK_INT >= 31) {
            views.setColorStateList(R.id.progress, "setProgressTintList", ColorStateList.valueOf(Color.WHITE))
            views.setColorStateList(R.id.progress, "setProgressBackgroundTintList", ColorStateList.valueOf(TRACK_WHITE))
        }
        if (has(id, Part.BLOCK)) views.setInt(R.id.artist, "setMaxLines", 1)
        for (n in 0 until slots) views.setTextColor(SLOT_LABELS[n], Color.WHITE)
    }

    // From Android 12 the colour is the launcher's to read (the wallpaper's,
    // in its light or dark), not the app's.
    private fun textColor(c: Context, views: RemoteViews, view: Int, colour: Int) {
        if (Build.VERSION.SDK_INT >= 31) views.setColorStateList(view, "setTextColor", colour)
        else views.setTextColor(view, c.getColor(colour))
    }

    private fun tint(c: Context, views: RemoteViews, view: Int, colour: Int) {
        if (Build.VERSION.SDK_INT >= 31) views.setColor(view, "setColorFilter", colour)
        else views.setInt(view, "setColorFilter", c.getColor(colour))
    }

    private fun playing(c: Context, id: Int, s: MediaLink.Snapshot, art: Bitmap?) =
        RemoteViews(c.packageName, id).apply {
            val slots = slotsOf(id)
            if (has(id, Part.WORDS)) {
                setTextViewText(R.id.title, s.title.ifEmpty { c.getString(R.string.widget_nothing) })
                setTextViewText(R.id.artist, s.artist)
            }
            if (has(id, Part.COVER)) {
                if (art != null) setImageViewBitmap(R.id.cover, art) else setImageViewResource(R.id.cover, R.drawable.widget_cover_empty)
            }
            // What lies behind: the picture itself where it fills the widget,
            // else its blurred colours (Android 12 on clips them to the
            // corners), else its colour on the widget's shape, else the theme.
            val fills = id == R.layout.widget_player_small || id == R.layout.widget_cover
            val behind = when {
                fills && art != null && Build.VERSION.SDK_INT >= 31 -> art
                !fills && Build.VERSION.SDK_INT >= 31 -> blur
                else -> null
            }
            when {
                behind != null -> {
                    setImageViewBitmap(R.id.bg, behind)
                    setInt(R.id.bg, "setColorFilter", Color.TRANSPARENT)
                    setViewVisibility(R.id.scrim, View.VISIBLE)
                    onColour(this, id, tone, slots)
                }
                tone != null -> {
                    setImageViewResource(R.id.bg, R.drawable.widget_bg_shape)
                    setInt(R.id.bg, "setColorFilter", tone!!)
                    setViewVisibility(R.id.scrim, View.GONE)
                    onColour(this, id, tone, slots)
                }
                else -> themed(c, this, id, slots)
            }
            setImageViewResource(R.id.play, if (s.playing) R.drawable.ic_widget_pause else R.drawable.ic_widget_play)
            setContentDescription(R.id.play, c.getString(if (s.playing) R.string.widget_pause else R.string.widget_play))
            setViewVisibility(R.id.play, View.VISIBLE)
            setOnClickPendingIntent(R.id.play, playPause(c))
            val nowPlaying = MainActivity.routeIntent(c, "/now-playing", 20)
            setOnClickPendingIntent(android.R.id.background, nowPlaying)
            setOnClickPendingIntent(R.id.song, nowPlaying)
            if (has(id, Part.STEPS)) {
                setViewVisibility(R.id.prev, View.VISIBLE)
                setViewVisibility(R.id.next, View.VISIBLE)
                setOnClickPendingIntent(R.id.prev, step(c, Player.COMMAND_SEEK_TO_PREVIOUS))
                setOnClickPendingIntent(R.id.next, step(c, Player.COMMAND_SEEK_TO_NEXT))
            }
            // A live station: nothing to like and no words to show; their
            // places are kept, so the player keeps its shape.
            if (has(id, Part.LIKE)) {
                setViewVisibility(R.id.like, if (s.live) View.INVISIBLE else View.VISIBLE)
                setImageViewResource(R.id.like, if (s.liked) R.drawable.ic_widget_heart_fill else R.drawable.ic_widget_heart)
                setContentDescription(R.id.like, c.getString(if (s.liked) R.string.unlike else R.string.like))
                setOnClickPendingIntent(R.id.like, custom(c, PlaybackService.LIKE))
            }
            if (has(id, Part.SHUFFLE)) {
                setViewVisibility(R.id.shuffle, View.VISIBLE)
                // On, it stands out; off, it waits a shade quieter.
                val lit = behind != null || tone != null
                when {
                    lit -> setInt(R.id.shuffle, "setColorFilter", if (s.shuffle) Color.WHITE else QUIET_WHITE)
                    else -> tint(c, this, R.id.shuffle, if (s.shuffle) R.color.widget_accent else R.color.widget_text_soft)
                }
                setContentDescription(R.id.shuffle, c.getString(if (s.shuffle) R.string.shuffle_stop else R.string.shuffle))
                setOnClickPendingIntent(R.id.shuffle, custom(c, PlaybackService.SHUFFLE))
            }
            if (has(id, Part.LYRICS)) {
                setViewVisibility(R.id.lyrics, if (s.live) View.INVISIBLE else View.VISIBLE)
                setOnClickPendingIntent(R.id.lyrics, MainActivity.routeIntent(c, "lyrics", 25))
            }
            showTime(this, id, s)
            if (slots > 0) {
                setViewVisibility(R.id.picks, View.VISIBLE)
                showPicks(c, this, slots)
            }
        }

    // Where the song has got to: the line, and the clock beside it.
    private fun showTime(views: RemoteViews, id: Int, s: MediaLink.Snapshot) {
        val now = SystemClock.elapsedRealtime()
        // Live radio has no length: no line and no clock.
        val length = if (s.live) 0 else s.durationMs
        val at = s.positionAt(now).coerceIn(0, maxOf(length, 0))
        if (has(id, Part.PROGRESS)) {
            views.setViewVisibility(R.id.progress, if (length > 0) View.VISIBLE else View.INVISIBLE)
            views.setProgressBar(R.id.progress, 1000, if (length > 0) (at * 1000 / length).toInt() else 0, false)
        }
        if (has(id, Part.TIME)) {
            views.setViewVisibility(R.id.time_row, if (length > 0) View.VISIBLE else View.INVISIBLE)
            views.setTextViewText(R.id.elapsed, clock(at))
            views.setTextViewText(R.id.length, clock(length))
        }
    }

    // m:ss (h:mm:ss past the hour), as the player shows it.
    private fun clock(ms: Long): String {
        val all = ms / 1000
        val h = all / 3600
        val m = (all / 60) % 60
        val sec = all % 60
        return if (h > 0) String.format(java.util.Locale.ROOT, "%d:%02d:%02d", h, m, sec)
        else String.format(java.util.Locale.ROOT, "%d:%02d", m, sec)
    }

    // The shortcuts: each slot a picture and its name, opening (or playing)
    // what it shows; slots with nothing for them stay as empty room.
    private fun showPicks(c: Context, views: RemoteViews, slots: Int) {
        val picks = WidgetPicks.list()
        for (n in 0 until slots) {
            val pick = picks.getOrNull(n)
            if (pick == null) {
                views.setViewVisibility(SLOTS[n], View.INVISIBLE)
                continue
            }
            views.setViewVisibility(SLOTS[n], View.VISIBLE)
            views.setTextViewText(SLOT_LABELS[n], pick.title)
            val art = WidgetPicks.art(pick)
            if (art != null) views.setImageViewBitmap(SLOT_ARTS[n], art)
            else views.setImageViewResource(SLOT_ARTS[n], R.drawable.widget_cover_empty)
            views.setContentDescription(SLOTS[n], pick.title)
            views.setOnClickPendingIntent(SLOTS[n], MainActivity.routeIntent(c, "pick:${pick.id}", PICK_REQUEST + n))
        }
    }

    /** The shortcuts changed, or their pictures came: draw them. */
    fun picksChanged() = refresh()

    // Once a second while the song plays and the screen is on, the line along
    // the clock is moved on; nothing else is sent. With the screen off it
    // only looks every few seconds whether it is back on.
    private fun startTicking() {
        if (ticking) return
        ticking = true
        main.post(tick)
    }

    private val tick = object : Runnable {
        override fun run() {
            val app = DannifyApp.instance
            val s = MediaLink.snapshot
            val players = ids(app, PlayerWidget::class.java)
            val covers = ids(app, CoverWidget::class.java)
            if (!s.playing || s.durationMs <= 0 || (players.isEmpty() && covers.isEmpty()) || OwnerHold.look(s) != null) {
                ticking = false
                return
            }
            val awake = (app.getSystemService(Context.POWER_SERVICE) as PowerManager).isInteractive
            if (awake) {
                try {
                    val manager = AppWidgetManager.getInstance(app)
                    if (players.isNotEmpty()) manager.partiallyUpdateAppWidget(players, sized { id -> moved(app, id, s) })
                    if (covers.isNotEmpty()) manager.partiallyUpdateAppWidget(covers, moved(app, R.layout.widget_cover, s))
                } catch (e: RuntimeException) {
                    // A launcher that will not take a part of a drawing: the
                    // line moves only with the song's changes, as it did.
                    ticking = false
                    return
                }
            }
            main.postDelayed(this, if (awake) 1_000 else 5_000)
        }
    }

    private fun moved(c: Context, id: Int, s: MediaLink.Snapshot) =
        RemoteViews(c.packageName, id).apply {
            val length = s.durationMs
            val at = s.positionAt(SystemClock.elapsedRealtime()).coerceIn(0, length)
            if (has(id, Part.PROGRESS)) setProgressBar(R.id.progress, 1000, (at * 1000 / length).toInt(), false)
            if (has(id, Part.TIME)) setTextViewText(R.id.elapsed, clock(at))
        }

    private fun warm() = WebHost.shown && MediaLink.snapshot.hasTrack

    private fun playPause(c: Context): PendingIntent =
        if (warm()) {
            PlaybackPendingIntentBuilder(c, Player.COMMAND_PLAY_PAUSE, PlaybackService::class.java)
                .setStartAsForegroundService(true)
                .build()
        } else {
            MainActivity.routeIntent(c, "play", 21)
        }

    private fun step(c: Context, command: Int): PendingIntent =
        if (warm()) PlaybackPendingIntentBuilder(c, command, PlaybackService::class.java).build()
        else MainActivity.routeIntent(c, "/now-playing", 22)

    private fun custom(c: Context, command: androidx.media3.session.SessionCommand): PendingIntent =
        if (warm()) CustomCommandPendingIntentBuilder(c, PlaybackService::class.java, command).build()
        else MainActivity.routeIntent(c, "/now-playing", 23)

    // What each layout holds, so nothing is set on a view it does not have.
    private enum class Part { WORDS, COVER, STEPS, LIKE, SHUFFLE, LYRICS, PROGRESS, TIME, BLOCK, MARK }

    private val BUTTON_PART = mapOf(
        R.id.prev to Part.STEPS, R.id.next to Part.STEPS, R.id.like to Part.LIKE,
        R.id.shuffle to Part.SHUFFLE, R.id.lyrics to Part.LYRICS,
    )

    private val FULL = setOf(Part.WORDS, Part.COVER, Part.STEPS, Part.LIKE, Part.SHUFFLE, Part.LYRICS, Part.PROGRESS, Part.TIME, Part.BLOCK)
    private val PARTS = mapOf(
        R.layout.widget_player_small to emptySet(),
        R.layout.widget_player_wide to setOf(Part.WORDS, Part.COVER, Part.STEPS, Part.PROGRESS),
        R.layout.widget_player_compact to setOf(Part.WORDS, Part.COVER, Part.STEPS, Part.LIKE, Part.SHUFFLE, Part.LYRICS, Part.BLOCK),
        R.layout.widget_player_medium to FULL,
        R.layout.widget_player_tall to FULL,
        R.layout.widget_player_large to FULL,
        R.layout.widget_cover to setOf(Part.WORDS, Part.STEPS, Part.LIKE, Part.SHUFFLE, Part.LYRICS, Part.PROGRESS, Part.TIME, Part.MARK),
    )

    // The room each size needs (dp, as the launcher reports it). Samsung's
    // says a widget is bigger than it draws it, and shrinks what it is given
    // to fit: these are the sizes it says.
    private val SIZES = linkedMapOf(
        SizeF(100f, 40f) to R.layout.widget_player_small,
        SizeF(220f, 40f) to R.layout.widget_player_wide,
        SizeF(220f, 110f) to R.layout.widget_player_compact,
        SizeF(220f, 160f) to R.layout.widget_player_medium,
        SizeF(220f, 250f) to R.layout.widget_player_tall,
        SizeF(220f, 330f) to R.layout.widget_player_large,
    )

    private val SOFT_WHITE = Color.argb(200, 255, 255, 255)
    private val QUIET_WHITE = Color.argb(130, 255, 255, 255)
    private val TRACK_WHITE = Color.argb(70, 255, 255, 255)
    private val INK = Color.rgb(24, 24, 27)
    private const val PICK_REQUEST = 40
    private val SLOTS = intArrayOf(R.id.pick_0, R.id.pick_1, R.id.pick_2, R.id.pick_3, R.id.pick_4, R.id.pick_5, R.id.pick_6, R.id.pick_7)
    private val SLOT_ARTS = intArrayOf(
        R.id.pick_0_art, R.id.pick_1_art, R.id.pick_2_art, R.id.pick_3_art,
        R.id.pick_4_art, R.id.pick_5_art, R.id.pick_6_art, R.id.pick_7_art,
    )
    private val SLOT_LABELS = intArrayOf(
        R.id.pick_0_label, R.id.pick_1_label, R.id.pick_2_label, R.id.pick_3_label,
        R.id.pick_4_label, R.id.pick_5_label, R.id.pick_6_label, R.id.pick_7_label,
    )
}
