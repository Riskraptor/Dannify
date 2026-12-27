package app.dannify

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A reply typed into a room's notification reaches the page whole, whatever it says. */
class MessageNoticeTest {
    private val prefix = "window.dispatchEvent(new CustomEvent('dannify:room-reply',{detail:"
    private val suffix = "}))"

    private fun detailOf(script: String): JSONObject {
        assertTrue(script, script.startsWith(prefix) && script.endsWith(suffix))
        return JSONObject(script.removePrefix(prefix).removeSuffix(suffix))
    }

    @Test
    fun theReplyAndWhatItAnswersArePassed() {
        val detail = detailOf(MessageNotice.replyScript("on my way", "m42"))
        assertEquals("on my way", detail.getString("text"))
        assertEquals("m42", detail.getString("re"))
    }

    @Test
    fun nothingTypedCanBreakOutOfTheScript() {
        val nasty = listOf(
            "it's \"fine\"",
            "a\\b\\\\c",
            "line one\nline two\r\n\ttabbed",
            "'));alert(1);//",
            "\"}));alert(1);//",
            "</script><script>alert(1)</script>",
            "emoji 🎶🔥 and ünïcödé",
            "separators   and  ",
            "nul \u0000 end",
        )
        for (text in nasty) {
            val script = MessageNotice.replyScript(text, "x'\"y")
            assertEquals(text, detailOf(script).getString("text"))
            assertEquals("x'\"y", detailOf(script).getString("re"))
            // Only the event's own quotes are bare: the typed words are inside a JSON string.
            assertTrue(script, !script.contains(" ") && !script.contains(" ") && !script.contains("\n"))
        }
    }

    @Test
    fun aReplySaysWhichRoomItAnswers() {
        val detail = detailOf(MessageNotice.replyScript("on my way", "m42", "ABC234"))
        assertEquals("ABC234", detail.getString("room"))
    }

    @Test
    fun aReplySaysWhichOneItIsSoItIsTakenOnce() {
        val detail = detailOf(MessageNotice.replyScript("on my way", "m42", "ABC234", "rabc123"))
        assertEquals("rabc123", detail.getString("id"))
        assertEquals("", detailOf(MessageNotice.replyScript("on my way", "m42")).getString("id"))
    }

    @Test
    fun anotherRoomIsAnotherConversation() {
        assertTrue(MessageNotice.anotherRoom("ABC234", "XYZ567"))
        assertEquals(false, MessageNotice.anotherRoom("ABC234", "ABC234"))
        // Nothing up yet, or a page that does not say: nothing to tell apart.
        assertEquals(false, MessageNotice.anotherRoom("", "ABC234"))
        assertEquals(false, MessageNotice.anotherRoom("ABC234", ""))
    }

    @Test
    fun theNewestMessagesAreKept() {
        val all = (1..20).map { MessageNotice.Said("m$it", "Ana", "a1", "word $it", it.toLong(), mine = false) }
        val kept = MessageNotice.kept(all)
        assertEquals(12, kept.size)
        assertEquals("m9", kept.first().id)
        assertEquals("m20", kept.last().id)
    }

    @Test
    fun tagsAreKeptToSafeCharacters() {
        assertEquals("room-chat", MessageNotice.kindOf("room-chat"))
        assertEquals("roomchat", MessageNotice.kindOf("room/chat?"))
    }
}
