package app.dannify

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.app.StatusBarManager
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.os.Build
import android.os.Bundle
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.util.SizeF
import android.widget.RemoteViews
import org.json.JSONObject

/**
 * Name that song from outside the app: a home screen widget, a Quick Settings
 * tile and the icon's long press (Shortcuts.kt) all open Dannify listening
 * at once (the page's "listen" route, desktop/integration.js). The microphone
 * is the page's, only while its sheet says it is listening (Mic.kt).
 */
object Listen {
    const val ROUTE = "listen"
    private const val WIDGET_REQUEST = 26
    private const val TILE_REQUEST = 27

    fun intent(context: Context): Intent =
        Intent(context, MainActivity::class.java)
            .setAction(MainActivity.ACTION_ROUTE)
            .putExtra(MainActivity.EXTRA_ROUTE, ROUTE)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)

    fun widgetTap(context: Context): PendingIntent =
        MainActivity.routeIntent(context, ROUTE, WIDGET_REQUEST)

    fun tileTap(context: Context): PendingIntent =
        PendingIntent.getActivity(
            context, TILE_REQUEST, intent(context),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

    /** What the Listen sheet can offer to put within a tap: {tile, widget},
     *  each true when this phone can be asked for it (and the widget is not
     *  on the home screen already). */
    fun offers(): String {
        val c = DannifyApp.instance
        val widgets = AppWidgetManager.getInstance(c)
        val widget = Build.VERSION.SDK_INT >= 26 &&
            runCatching { widgets.isRequestPinAppWidgetSupported }.getOrDefault(false) &&
            widgets.getAppWidgetIds(ComponentName(c, ListenWidget::class.java)).isEmpty()
        return JSONObject()
            .put("tile", Build.VERSION.SDK_INT >= 33)
            .put("widget", widget)
            .toString()
    }

    /** Android's own question, "Add this tile to Quick Settings?". Answers
     *  'added', 'already', 'no' (the person said no) or 'failed'. */
    fun askTile(done: (String) -> Unit) {
        if (Build.VERSION.SDK_INT < 33) return done("failed")
        val c = WebHost.activity ?: DannifyApp.instance
        val bar = c.getSystemService(StatusBarManager::class.java) ?: return done("failed")
        runCatching {
            bar.requestAddTileService(
                ComponentName(c, ListenTile::class.java),
                c.getString(R.string.widget_listen_label),
                Icon.createWithResource(c, R.drawable.ic_tile_listen),
                c.mainExecutor,
            ) { result ->
                done(
                    when (result) {
                        StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_ADDED -> "added"
                        StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_ALREADY_ADDED -> "already"
                        StatusBarManager.TILE_ADD_REQUEST_RESULT_TILE_NOT_ADDED -> "no"
                        else -> "failed"
                    },
                )
            }
        }.onFailure { done("failed") }
    }

    /** The home screen's own question, "Add this widget?". True once asked. */
    fun askWidget(): Boolean {
        if (Build.VERSION.SDK_INT < 26) return false
        val c = DannifyApp.instance
        val widgets = AppWidgetManager.getInstance(c)
        return runCatching {
            widgets.isRequestPinAppWidgetSupported &&
                widgets.requestPinAppWidget(ComponentName(c, ListenWidget::class.java), null, null)
        }.getOrDefault(false)
    }
}

/** The home screen's Name that song: the button alone at one cell, with its
 *  words from two. */
class ListenWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        for (id in ids) manager.updateAppWidget(id, views(context))
    }

    override fun onAppWidgetOptionsChanged(context: Context, manager: AppWidgetManager, id: Int, options: Bundle?) {
        manager.updateAppWidget(id, views(context))
    }

    private fun views(c: Context): RemoteViews {
        fun make(layout: Int) = RemoteViews(c.packageName, layout).apply {
            setOnClickPendingIntent(R.id.tap, Listen.widgetTap(c))
        }
        // Android 12 and later pick the drawing that fits as it is resized.
        if (Build.VERSION.SDK_INT >= 31) {
            return RemoteViews(
                mapOf(
                    SizeF(50f, 50f) to make(R.layout.widget_listen_small),
                    SizeF(110f, 110f) to make(R.layout.widget_listen),
                ),
            )
        }
        return make(R.layout.widget_listen)
    }
}

/** The Quick Settings tile: Name that song, from any app, even locked (it
 *  asks to unlock first: the answer is shown in Dannify). */
class ListenTile : TileService() {
    override fun onStartListening() {
        val tile = qsTile ?: return
        tile.state = Tile.STATE_INACTIVE
        tile.label = getString(R.string.widget_listen_label)
        if (Build.VERSION.SDK_INT >= 29) tile.subtitle = null
        tile.updateTile()
    }

    override fun onClick() {
        if (isLocked) unlockAndRun { open() } else open()
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")
    private fun open() {
        if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(Listen.tileTap(this))
        else @Suppress("DEPRECATION") startActivityAndCollapse(Listen.intent(this))
    }
}
