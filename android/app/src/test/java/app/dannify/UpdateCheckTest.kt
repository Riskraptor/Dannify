package app.dannify

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Which release is newer than the one installed (UpdateCheck). */
class UpdateCheckTest {
    @Test
    fun aLaterReleaseIsNewer() {
        assertTrue(UpdateCheck.newer("4.18.0", "4.17.0"))
        assertTrue(UpdateCheck.newer("4.18.0.1", "4.18.0"))
        assertTrue(UpdateCheck.newer("4.18.0", "4.9.9"))
    }

    @Test
    fun theSameOrAnOlderOneIsNot() {
        assertFalse(UpdateCheck.newer("4.17.0", "4.17.0"))
        assertFalse(UpdateCheck.newer("4.16.2", "4.17.0"))
        assertFalse(UpdateCheck.newer("", "4.17.0"))
    }

    @Test
    fun aDebugBuildsOwnSuffixIsNotCounted() {
        assertFalse(UpdateCheck.newer("4.17.0", "4.17.0-dev"))
        assertTrue(UpdateCheck.newer("4.18.0", "4.17.0-dev"))
    }

    @Test
    fun githubsDescriptionIsRead() {
        val github = JSONObject(
            """{"tag_name": "v5.2.0", "assets": [{"name": "android-Dannify-5.2.0-arm64.apk"}, {"name": "latest.json"}]}"""
        )
        assertEquals("5.2.0", UpdateCheck.versionOf(github))
        assertTrue(UpdateCheck.filesOf(github).contains("android-Dannify-5.2.0-arm64.apk"))
    }

    @Test
    fun theWebsitesDescriptionIsReadToo() {
        val site = JSONObject(
            """{"version": "5.2.0", "files": [{"platform": "android", "arch": "arm64", "name": "android-Dannify-5.2.0-arm64.apk"}]}"""
        )
        assertEquals("5.2.0", UpdateCheck.versionOf(site))
        assertEquals(setOf("android-Dannify-5.2.0-arm64.apk"), UpdateCheck.filesOf(site))
    }

    @Test
    fun aDescriptionWithNeitherSaysNothing() {
        val none = JSONObject("""{"name": "Dannify"}""")
        assertEquals("", UpdateCheck.versionOf(none))
        assertTrue(UpdateCheck.filesOf(none).isEmpty())
    }
}
