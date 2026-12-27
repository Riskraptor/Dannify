package app.dannify

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the notification shows is one word from the page: it cannot be playing
 *  and waiting and paused in any mix the page did not say. */
class PlayStateTest {
    private fun snapshot(word: String) = MediaLink.Snapshot(hasTrack = true, state = MediaLink.PlayState.of(word), positionMs = 1000, at = 500)

    @Test
    fun theWordsThePageSays() {
        assertEquals(MediaLink.PlayState.PLAYING, MediaLink.PlayState.of("playing"))
        assertEquals(MediaLink.PlayState.BUFFERING, MediaLink.PlayState.of("buffering"))
        assertEquals(MediaLink.PlayState.PAUSED, MediaLink.PlayState.of("paused"))
    }

    @Test
    fun aWordItDoesNotKnowOrNoneIsPaused() {
        assertEquals(MediaLink.PlayState.PAUSED, MediaLink.PlayState.of(""))
        assertEquals(MediaLink.PlayState.PAUSED, MediaLink.PlayState.of("something new"))
    }

    @Test
    fun waitingForTheSoundIsStillAskedToPlay() {
        val s = snapshot("buffering")
        assertTrue(s.playing) // the service and its locks are held, and Pause is on offer
        assertTrue(s.buffering)
    }

    @Test
    fun pausedIsNeitherPlayingNorWaiting() {
        val s = snapshot("paused")
        assertFalse(s.playing)
        assertFalse(s.buffering)
    }

    @Test
    fun playingIsNotWaiting() {
        val s = snapshot("playing")
        assertTrue(s.playing)
        assertFalse(s.buffering)
    }

    @Test
    fun theClockOnlyRunsWhileTheSoundDoes() {
        assertEquals(3000, snapshot("playing").positionAt(2500))
        assertEquals(1000, snapshot("buffering").positionAt(2500))
        assertEquals(1000, snapshot("paused").positionAt(2500))
    }
}
