package app.dannify

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Shader
import android.os.Handler
import android.os.Looper
import org.json.JSONArray
import java.io.File
import kotlin.concurrent.thread

/**
 * The home screen player's shortcuts (PlayerWidget.kt): what the page says to
 * offer (model/widgetPicks.js), the songs played last and the artists played
 * most, with their pictures. Kept on the phone's storage, so a widget drawn
 * after a restart, with no page yet, still has them; a tap opens the app at
 * "pick:<id>" and the page does the rest.
 */
object WidgetPicks {
    const val SLOTS = 8

    data class Pick(val id: String, val title: String, val cover: String, val round: Boolean)

    private val main = Handler(Looper.getMainLooper())
    private val app get() = DannifyApp.instance
    private val listFile get() = File(app.filesDir, "widget-picks.json")
    private val artDir get() = File(app.filesDir, "widget-picks").apply { mkdirs() }
    private var picks: List<Pick>? = null
    // The pictures drawn so far, by pick and picture (main thread only).
    private val arts = HashMap<String, Bitmap>()

    /** What to offer now (main thread). */
    fun list(): List<Pick> = picks ?: read().also { picks = it }

    /** The page's shortcuts (any thread). */
    fun update(json: JSONArray) {
        val fresh = parse(json)
        main.post {
            if (fresh == list()) return@post
            picks = fresh
            runCatching { listFile.writeText(json.toString()) }
            fetch(fresh)
            PlayerWidgets.picksChanged()
        }
    }

    /** A shortcut's picture, shaped (main thread); null until it has come. */
    fun art(pick: Pick): Bitmap? {
        val key = keyOf(pick)
        arts[key]?.let { return it }
        val kept = File(artDir, "$key.png")
        if (!kept.isFile) return null
        return runCatching { BitmapFactory.decodeFile(kept.path) }.getOrNull()?.also { arts[key] = it }
    }

    private fun read(): List<Pick> =
        runCatching { parse(JSONArray(listFile.readText())) }.getOrDefault(emptyList())

    private fun parse(json: JSONArray): List<Pick> =
        (0 until json.length()).mapNotNull { i ->
            val o = json.optJSONObject(i) ?: return@mapNotNull null
            val id = o.optString("id")
            val title = o.optString("title")
            if (id.isEmpty() || title.isEmpty()) null
            else Pick(id, title, o.optString("cover"), o.optBoolean("round"))
        }.take(SLOTS)

    // The pictures not yet had, fetched off the main thread and kept; those of
    // shortcuts gone are let go.
    private fun fetch(list: List<Pick>) {
        val dir = artDir
        val wanted = list.filter { it.cover.isNotEmpty() && arts[keyOf(it)] == null && !File(dir, "${keyOf(it)}.png").isFile }
        val keep = list.map { "${keyOf(it)}.png" }.toSet()
        thread(name = "dannify-widget-picks") {
            var came = false
            for (pick in wanted) {
                val raw = ArtworkLoader.load(pick.cover, 240) ?: continue
                val shaped = shape(raw, pick.round)
                val key = keyOf(pick)
                runCatching { File(dir, "$key.png").outputStream().use { shaped.compress(Bitmap.CompressFormat.PNG, 100, it) } }
                main.post { arts[key] = shaped }
                came = true
            }
            dir.listFiles()?.forEach { if (it.name !in keep) it.delete() }
            if (came) main.post { PlayerWidgets.picksChanged() }
        }
    }

    // Square from the middle, then a circle for an artist and soft corners
    // for anything else, drawn smooth (a clip would leave the edge jagged).
    private fun shape(src: Bitmap, round: Boolean): Bitmap {
        val side = minOf(src.width, src.height)
        val square = Bitmap.createBitmap(src, (src.width - side) / 2, (src.height - side) / 2, side, side)
        val scaled = Bitmap.createScaledBitmap(square, SIZE, SIZE, true)
        val out = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG).apply {
            shader = BitmapShader(scaled, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP)
        }
        val canvas = Canvas(out)
        if (round) canvas.drawCircle(SIZE / 2f, SIZE / 2f, SIZE / 2f, paint)
        else canvas.drawRoundRect(RectF(0f, 0f, SIZE.toFloat(), SIZE.toFloat()), CORNER, CORNER, paint)
        return out
    }

    private fun keyOf(pick: Pick): String = Integer.toHexString((pick.id + "|" + pick.cover).hashCode())

    private const val SIZE = 168
    private const val CORNER = 22f
}
