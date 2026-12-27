package app.dannify

import app.dannify.Ongoing.Kind
import app.dannify.Ongoing.Part
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the notification of songs, an update or a room says. */
class OngoingTest {
    private val room = Part("Friday night", "4 here", -1)
    private val songs = Part("Downloading 3 · 40%", "", 40)
    private val update = Part("Dannify 5.0.1 · 12%", "", 12)

    private val ready = Part("Ready to play from your other devices", "", -1)

    @Test
    fun anUpdateComesFirstThenSongsThenTheRoomThenBeingReady() {
        assertEquals(listOf(Kind.UPDATE, Kind.SONGS, Kind.ROOM, Kind.DEVICE), Kind.entries.toList())
        val all = mapOf(Kind.DEVICE to ready, Kind.ROOM to room, Kind.SONGS to songs, Kind.UPDATE to update)
        assertEquals(Kind.UPDATE to update, Ongoing.pick(all))
        assertEquals(Kind.SONGS to songs, Ongoing.pick(all - Kind.UPDATE))
        assertEquals(Kind.ROOM to room, Ongoing.pick(mapOf(Kind.DEVICE to ready, Kind.ROOM to room)))
        assertEquals(Kind.DEVICE to ready, Ongoing.pick(mapOf(Kind.DEVICE to ready)))
        assertNull(Ongoing.pick(emptyMap()))
    }

    @Test
    fun itStartsOnlyOnScreenOrWithTheMusicAlreadyInFront() {
        // Being kept ready (or anything else) is asked for on screen: started at once.
        assertTrue(Ongoing.mayStart(onScreen = true, spent = false, playing = false))
        assertTrue(Ongoing.mayStart(onScreen = true, spent = true, playing = false))
        // Out of sight: never, unless the music holds the foreground already
        // and the day's time is not used up.
        assertFalse(Ongoing.mayStart(onScreen = false, spent = false, playing = false))
        assertTrue(Ongoing.mayStart(onScreen = false, spent = false, playing = true))
        assertFalse(Ongoing.mayStart(onScreen = false, spent = true, playing = true))
    }

    @Test
    fun thePagesLineIsTheTitleWhenItGivesNoOther() {
        assertEquals(
            Part("Downloading 3 · 40%", "", 40),
            Ongoing.progress(JSONObject().put("active", 3).put("percent", 40.4).put("text", "Downloading 3 · 40%")),
        )
        assertEquals(
            Part("Dannify 5.0.1", "12 MB of 34 MB", 35),
            Ongoing.progress(JSONObject().put("title", "Dannify 5.0.1").put("text", "12 MB of 34 MB").put("percent", 35)),
        )
    }

    @Test
    fun aPercentOutsideTheBarIsKeptInsideIt() {
        assertEquals(100, Ongoing.progress(JSONObject().put("percent", 140)).percent)
        assertEquals(-1, Ongoing.progress(JSONObject().put("percent", -3)).percent)
        assertEquals(-1, Ongoing.progress(JSONObject().put("text", "Starting")).percent)
        assertEquals(-1, Ongoing.progress(JSONObject().put("percent", "soon")).percent)
    }

    @Test
    fun theWakeUpIsTheEventThePageListensFor() {
        assertEquals("window.dispatchEvent(new Event('dannify:room-wake'))", Ongoing.WAKE_SCRIPT)
    }
}
