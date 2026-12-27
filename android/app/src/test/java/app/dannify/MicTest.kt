package app.dannify

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Name that song's microphone: the app's own page only, and "said no" told
 *  apart from "said no for good". */
class MicTest {
    private val page = "http://127.0.0.1:41234/?k=abc"

    @Test
    fun theAppsOwnPageMayHaveIt() {
        assertTrue(WebHost.sameOrigin("http://127.0.0.1:41234/", page))
        assertTrue(WebHost.sameOrigin("http://127.0.0.1:41234", page))
    }

    @Test
    fun noOtherPageMay() {
        assertFalse(WebHost.sameOrigin("http://127.0.0.1:9999/", page))
        assertFalse(WebHost.sameOrigin("https://127.0.0.1:41234/", page))
        assertFalse(WebHost.sameOrigin("http://127.0.0.1.evil.example:41234/", page))
        assertFalse(WebHost.sameOrigin("https://example.com/", page))
        assertFalse(WebHost.sameOrigin("http://localhost:41234/", page))
        assertFalse(WebHost.sameOrigin(null, page))
        assertFalse(WebHost.sameOrigin("http://127.0.0.1:41234/", null))
        assertFalse(WebHost.sameOrigin("not a uri at all %%", page))
    }

    @Test
    fun aNoIsToldApartFromANoForGood() {
        assertEquals("ask", Mic.refusal(asked = false, rationale = false))
        assertEquals("ask", Mic.refusal(asked = true, rationale = null))
        assertEquals("denied", Mic.refusal(asked = true, rationale = true))
        assertEquals("blocked", Mic.refusal(asked = true, rationale = false))
    }
}
