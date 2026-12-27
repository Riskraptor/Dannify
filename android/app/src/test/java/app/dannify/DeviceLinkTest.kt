package app.dannify

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A message from another device reaches the page as an event, and only as one. */
class DeviceLinkTest {
    private val prefix = "window.dispatchEvent(new CustomEvent('dannify:device',{detail:"
    private val suffix = "}))"

    private fun detailOf(script: String): JSONObject {
        assertTrue(script, script.startsWith(prefix) && script.endsWith(suffix))
        return JSONObject(script.removePrefix(prefix).removeSuffix(suffix))
    }

    @Test
    fun theMessageIsTheEventsDetail() {
        val json = """{"type":"device","ev":"frame","d":"0123456789abcdef","at":5,"msg":{"k":"cmd","c":"play","i":"x1"}}"""
        val detail = detailOf(DeviceLink.script(json)!!)
        assertEquals("frame", detail.getString("ev"))
        assertEquals("play", detail.getJSONObject("msg").getString("c"))
        assertEquals("x1", detail.getJSONObject("msg").getString("i"))
    }

    @Test
    fun nothingInAMessageIsRunAsScript() {
        val names = listOf(
            "it's \"fine\"", "'}));alert(1);//", "\"}));alert(1);//", "</script><script>alert(1)</script>",
            "a\\b", "line\nbreak", "separators    ", "🎶 ünïcödé",
        )
        for (name in names) {
            val json = JSONObject().put("type", "device").put("ev", "frame")
                .put("msg", JSONObject().put("k", "here").put("name", name)).toString()
            val script = DeviceLink.script(json)!!
            assertEquals(name, detailOf(script).getJSONObject("msg").getString("name"))
            assertTrue(script, !script.contains("\n") && !script.contains(" ") && !script.contains(" "))
        }
    }

    @Test
    fun onlyDeviceMessagesBecomeEvents() {
        assertNull(DeviceLink.script("""{"type":"progress","id":1}"""))
        assertNull(DeviceLink.script("""{"ev":"frame"}"""))
        assertNull(DeviceLink.script("not json"))
        assertNull(DeviceLink.script("""alert(1)"""))
        assertNull(DeviceLink.script(""))
    }

    @Test
    fun nothingIsRunWithoutAPage() {
        assertFalse(WebHost.showing(made = false, url = "http://127.0.0.1:1/"))
        assertFalse(WebHost.showing(made = true, url = null))
        assertFalse(WebHost.showing(made = true, url = ""))
        assertTrue(WebHost.showing(made = true, url = "http://127.0.0.1:1/"))
    }

    @Test
    fun `a screen going does not take the page from a newer one`() {
        val going = Any()
        val newer = Any()
        assertTrue(WebHost.holds(going, going))
        assertFalse(WebHost.holds(newer, going))
        assertFalse(WebHost.holds(null, going))
    }
}
