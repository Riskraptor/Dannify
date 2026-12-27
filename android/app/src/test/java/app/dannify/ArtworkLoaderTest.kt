package app.dannify

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The backend's key goes with a cover request to the backend only. */
class ArtworkLoaderTest {
    private val base = "http://127.0.0.1:41234"

    @Test
    fun theBackendsOwnCoverCarriesTheKey() {
        assertTrue(ArtworkLoader.isBackend("$base/cover?file=a%2Fb.dnf", base))
    }

    @Test
    fun anythingElseOnThePhoneOrTheWebDoesNot() {
        assertFalse(ArtworkLoader.isBackend("http://127.0.0.1:9999/cover?file=x", base))
        assertFalse(ArtworkLoader.isBackend("http://127.0.0.1:412345/cover", base))
        assertFalse(ArtworkLoader.isBackend("http://127.0.0.1:41234.evil.example/cover", base))
        assertFalse(ArtworkLoader.isBackend("https://i.ytimg.com/vi/x/hq.jpg", base))
        assertFalse(ArtworkLoader.isBackend("$base/cover", null))
    }
}
