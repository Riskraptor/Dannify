package app.dannify

import org.json.JSONArray
import org.json.JSONObject

/**
 * Replies typed into a room's notification, kept on the phone's storage from
 * the moment they are typed until the page says what became of them, so one
 * outlives the process being killed on its way. Nothing else reads them, and
 * each goes when the page says it reached the room or never can.
 *
 * Exactly once is everybody's part: the id here stays with a reply however
 * often it is handed over; the page takes each id once while it lives; and the
 * relay, given it as the message's `ref`, says a message it already has went
 * instead of passing it on again.
 */
class ReplyQueue(
    private val store: Store,
    private val now: () -> Long = System::currentTimeMillis,
    private val newId: () -> String = { freshId(System.currentTimeMillis()) },
) {
    /** Where they are kept (SharedPreferences on a phone, a variable in a test). */
    interface Store {
        fun read(): String?
        fun write(json: String)
    }

    data class Reply(val id: String, val text: String, val re: String, val room: String, val at: Long)

    /** Kept before anything else happens to it. */
    @Synchronized
    fun add(text: String, re: String, room: String): Reply {
        val reply = Reply(newId(), text, re, room, now())
        write((read() + reply).takeLast(KEEP))
        return reply
    }

    /** Those still waiting to be told about, oldest first. */
    @Synchronized
    fun all(): List<Reply> = read()

    /** The page has told what became of it. False when it was not here (told twice). */
    @Synchronized
    fun done(id: String): Boolean {
        val before = read()
        val after = before.filter { it.id != id }
        if (after.size == before.size) return false
        write(after)
        return true
    }

    /** What the page reads ([all], as JSON). */
    fun json(): String = encode(all())

    private fun read(): List<Reply> {
        val text = runCatching { store.read() }.getOrNull() ?: return emptyList()
        return runCatching { decode(text) }.getOrDefault(emptyList())
    }

    private fun write(replies: List<Reply>) = store.write(encode(replies))

    companion object {
        // More than this and the oldest go: nobody types that many unanswered.
        internal const val KEEP = 20
        private const val LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789"

        /** An id the relay takes as a message's `ref`: letters and figures, 24 at most. */
        internal fun freshId(at: Long): String {
            val tail = (1..8).map { LETTERS[java.util.concurrent.ThreadLocalRandom.current().nextInt(LETTERS.length)] }.joinToString("")
            return "r${at.toString(36)}$tail".take(24)
        }

        internal fun encode(replies: List<Reply>): String {
            val list = JSONArray()
            for (r in replies) {
                list.put(JSONObject().put("id", r.id).put("text", r.text).put("re", r.re).put("room", r.room).put("at", r.at))
            }
            return list.toString()
        }

        internal fun decode(text: String): List<Reply> {
            val list = JSONArray(text)
            return (0 until list.length()).mapNotNull { i ->
                val o = list.optJSONObject(i) ?: return@mapNotNull null
                val id = o.optString("id")
                val said = o.optString("text")
                if (id.isEmpty() || said.isEmpty()) null else Reply(id, said, o.optString("re"), o.optString("room"), o.optLong("at"))
            }
        }
    }
}
