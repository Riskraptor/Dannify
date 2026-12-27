package app.dannify

import android.content.Context
import android.content.Intent
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat

/**
 * What a long press on the app's icon offers: straight to Search, naming a
 * song by its sound, Liked Songs, the songs downloaded to the phone, or Your
 * stats. In the phone's language (Android's
 * resources), set again at each start so a new language follows.
 */
object Shortcuts {
    fun publish(context: Context) {
        val list = listOf(
            make(context, "search", R.string.shortcut_search, R.string.shortcut_search_long, R.drawable.ic_shortcut_search, "/search"),
            // Name that song: Dannify opens listening (ListenWidget.kt).
            make(context, "listen", R.string.shortcut_listen, R.string.widget_listen_label, R.drawable.ic_shortcut_listen, Listen.ROUTE),
            make(context, "liked", R.string.shortcut_liked, R.string.shortcut_liked, R.drawable.ic_shortcut_liked, "/liked"),
            make(context, "downloads", R.string.shortcut_downloads, R.string.shortcut_downloads, R.drawable.ic_shortcut_downloads, "/library"),
            make(context, "stats", R.string.shortcut_stats, R.string.shortcut_stats, R.drawable.ic_shortcut_stats, "/stats"),
        )
        // A launcher that keeps none, or a full set: the app carries on.
        runCatching { ShortcutManagerCompat.setDynamicShortcuts(context, list) }
    }

    private fun make(context: Context, id: String, short: Int, long: Int, icon: Int, route: String) =
        ShortcutInfoCompat.Builder(context, id)
            .setShortLabel(context.getString(short))
            .setLongLabel(context.getString(long))
            .setIcon(IconCompat.createWithResource(context, icon))
            .setIntent(
                Intent(context, MainActivity::class.java)
                    .setAction(MainActivity.ACTION_ROUTE)
                    .putExtra(MainActivity.EXTRA_ROUTE, route)
            )
            .build()
}
