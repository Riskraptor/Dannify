package app.dannify

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The owner's pause, as the notification and the widgets read it (OwnerHold). */
class OwnerHoldTest {
    private val streamed = MediaLink.Snapshot(hasTrack = true, title = "Midnight Train", local = false)
    private val saved = streamed.copy(local = true)
    private val nothing = MediaLink.Snapshot()

    @Test
    fun readsThePauseWithItsWordsAndItsEnd() {
        val hold = OwnerHold.parse(
            """{"pause": {"id": "p1", "text": {"en": "Back soon", "sw": "Tutarudi"}, "until": 1900000000.5}, "off": {}}"""
        )
        assertTrue(hold.paused)
        assertEquals("p1", hold.id)
        assertEquals(mapOf("en" to "Back soon", "sw" to "Tutarudi"), hold.text)
        assertEquals(1900000000L, hold.until)
        assertFalse(hold.streamingOff)
    }

    @Test
    fun nothingPausedIsNothingHeld() {
        val hold = OwnerHold.parse("""{"pause": null, "off": {}}""")
        assertFalse(hold.paused)
        assertFalse(OwnerHold.blocksAt(hold, streamed, 1_800_000_000))
    }

    @Test
    fun aPauseHoldsEverySongUntilItEnds() {
        val hold = OwnerHold.parse("""{"pause": {"id": "p", "text": {}, "until": 2000}, "off": {}}""")
        assertTrue(OwnerHold.blocksAt(hold, streamed, 1000))
        assertTrue(OwnerHold.blocksAt(hold, saved, 1000))
        // Nothing playing yet: the widget still says so.
        assertTrue(OwnerHold.blocksAt(hold, nothing, 1000))
        assertFalse(OwnerHold.blocksAt(hold, streamed, 2000))
    }

    @Test
    fun aPauseWithNoEndHolds() {
        val hold = OwnerHold.parse("""{"pause": {"id": "p", "text": {}}, "off": {}}""")
        assertTrue(OwnerHold.blocksAt(hold, streamed, Long.MAX_VALUE / 2))
    }

    @Test
    fun songsFromTheInternetOffStopOnlyThose() {
        val hold = OwnerHold.parse("""{"pause": null, "off": {"streaming": {"text": {"en": "Back tonight"}}, "downloads": {"text": {}}}}""")
        assertTrue(hold.streamingOff)
        assertEquals("Back tonight", hold.offText["en"])
        assertTrue(OwnerHold.blocksAt(hold, streamed, 1000))
        assertFalse(OwnerHold.blocksAt(hold, saved, 1000))
        assertFalse(OwnerHold.blocksAt(hold, nothing, 1000))
    }

    @Test
    fun otherPartsSwitchedOffDoNotStopTheMusic() {
        val hold = OwnerHold.parse("""{"pause": null, "off": {"downloads": {"text": {}}, "rooms": {"text": {}}}}""")
        assertFalse(OwnerHold.blocksAt(hold, streamed, 1000))
    }
}
