package app.dannify

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

/** Only an update the backend fetched is ever handed to Android's installer. */
class InstallerTest {
    @get:Rule val folder = TemporaryFolder()

    @Test
    fun anApkInTheUpdatesFolderIsTaken() {
        val updates = folder.newFolder("data", "updates")
        val apk = File(updates, "android-Dannify-4.18.0-arm64.apk").apply { writeText("x") }
        assertEquals(apk.canonicalFile, Installer.vetted(apk.path, updates))
    }

    @Test
    fun anythingElseIsNot() {
        val updates = folder.newFolder("data", "updates")
        val elsewhere = folder.newFolder("elsewhere")
        val outside = File(elsewhere, "other.apk").apply { writeText("x") }
        val notApk = File(updates, "notes.txt").apply { writeText("x") }
        val deeper = File(folder.newFolder("data", "updates", "inner"), "a.apk").apply { writeText("x") }
        assertNull(Installer.vetted(outside.path, updates))
        assertNull(Installer.vetted(notApk.path, updates))
        assertNull(Installer.vetted(deeper.path, updates))
        assertNull(Installer.vetted(File(updates, "../../elsewhere/other.apk").path, updates))
        assertNull(Installer.vetted(File(updates, "missing.apk").path, updates))
        assertNull(Installer.vetted("", updates))
    }
}
