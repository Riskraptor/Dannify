package app.dannify

import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A reply typed into a notification outlives the process, and goes once. */
class ReplyQueueTest {
    private class Disk(var text: String? = null) : ReplyQueue.Store {
        var writes = 0
        override fun read() = text
        override fun write(json: String) {
            writes += 1
            text = json
        }
    }

    private fun queue(disk: Disk): ReplyQueue {
        var n = 0
        return ReplyQueue(disk, { 1000L + n }, { "r${++n}" })
    }

    @Test
    fun aReplyIsOnDiskBeforeAnythingElseHappensToIt() {
        val disk = Disk()
        queue(disk).add("on my way", "m42", "ABC234")
        assertEquals(1, disk.writes)
        assertTrue(disk.text!!.contains("on my way"))
    }

    @Test
    fun aReplyOutlivesTheProcess() {
        val disk = Disk()
        queue(disk).add("on my way", "m42", "ABC234")
        // The process killed: all that is left is what was written.
        val kept = ReplyQueue(disk).all().single()
        assertEquals("on my way", kept.text)
        assertEquals("m42", kept.re)
        assertEquals("ABC234", kept.room)
        assertEquals("r1", kept.id)
    }

    @Test
    fun theIdStaysWithTheReplyHoweverOftenItIsHandedOver() {
        val disk = Disk()
        val q = queue(disk)
        val typed = q.add("hello", "", "")
        assertEquals(typed.id, q.all().single().id)
        assertEquals(typed.id, ReplyQueue(disk).all().single().id)
        assertEquals(typed.id, JSONArray(q.json()).getJSONObject(0).getString("id"))
    }

    @Test
    fun oneTheRoomHasIsGoneForGoodAndTellingTwiceChangesNothing() {
        val disk = Disk()
        val q = queue(disk)
        val first = q.add("one", "", "")
        val second = q.add("two", "", "")
        assertTrue(q.done(first.id))
        assertFalse(q.done(first.id))
        assertEquals(listOf(second.id), q.all().map { it.id })
        // Started again after that: only what is still waiting is handed over.
        assertEquals(listOf(second.id), ReplyQueue(disk).all().map { it.id })
    }

    @Test
    fun theyStayInTheOrderTheyWereTyped() {
        val q = queue(Disk())
        for (word in listOf("first", "second", "third")) q.add(word, "", "")
        assertEquals(listOf("first", "second", "third"), q.all().map { it.text })
    }

    @Test
    fun onlySoManyAreKeptAndTheNewestStay() {
        val q = queue(Disk())
        for (i in 1..(ReplyQueue.KEEP + 5)) q.add("word $i", "", "")
        val kept = q.all()
        assertEquals(ReplyQueue.KEEP, kept.size)
        assertEquals("word 6", kept.first().text)
        assertEquals("word ${ReplyQueue.KEEP + 5}", kept.last().text)
    }

    @Test
    fun whateverWasTypedComesBackWhole() {
        val nasty = "it's \"fine\"\n\\ </script> 🎶 ünï  "
        val disk = Disk()
        queue(disk).add(nasty, "x'\"y", "ABC234")
        assertEquals(nasty, ReplyQueue(disk).all().single().text)
        assertEquals("x'\"y", ReplyQueue(disk).all().single().re)
    }

    @Test
    fun anUnreadableFileLosesNothingWorseThanItself() {
        for (bad in listOf("not json", "{}", "[1, 2, {\"id\": \"\", \"text\": \"x\"}, {\"id\": \"a\"}]", "")) {
            val disk = Disk(bad)
            val q = queue(disk)
            assertEquals(bad, emptyList<ReplyQueue.Reply>(), q.all())
            assertEquals(bad, "r1", q.add("still works", "", "").id)
            assertEquals(bad, 1, q.all().size)
        }
    }

    @Test
    fun nothingKeptIsNothingToSend() {
        val q = queue(Disk(null))
        assertEquals(emptyList<ReplyQueue.Reply>(), q.all())
        assertEquals("[]", q.json())
        assertFalse(q.done("r1"))
    }

    @Test
    fun anIdIsOneTheRelayTakesAsAMark() {
        val shape = Regex("^[A-Za-z0-9_-]{1,24}$")
        val seen = HashSet<String>()
        for (i in 0 until 500) {
            val id = ReplyQueue.freshId(1_800_000_000_000L + i)
            assertTrue(id, shape.matches(id))
            seen.add(id)
        }
        assertEquals(500, seen.size)
    }
}
