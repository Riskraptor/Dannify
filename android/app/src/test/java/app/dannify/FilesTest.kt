package app.dannify

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Files to and from a room's chat: what may be fetched, how it is named, what the picker is asked for. */
class FilesTest {
    @Test
    fun onlyTheRoomServersFilesAreFetched() {
        assertTrue(FileSave.allowed("https://dannify-relay.onrender.com/m/abc123"))
        assertTrue(FileSave.allowed("https://dannify-relay.onrender.com:443/m/abc123?x=1"))
        assertFalse(FileSave.allowed("http://dannify-relay.onrender.com/m/abc123"))
        assertFalse(FileSave.allowed("https://dannify-relay.onrender.com.evil.example/m/abc"))
        assertFalse(FileSave.allowed("https://evil.example/m/abc"))
        assertFalse(FileSave.allowed("https://user@dannify-relay.onrender.com/m/abc"))
        assertFalse(FileSave.allowed("https://dannify-relay.onrender.com:8443/m/abc"))
        assertFalse(FileSave.allowed("https://dannify-relay.onrender.com/stats"))
        assertFalse(FileSave.allowed("file:///sdcard/x"))
        assertFalse(FileSave.allowed("content://media/1"))
        assertFalse(FileSave.allowed(""))
        assertFalse(FileSave.allowed("not a url at all"))
    }

    @Test
    fun aNameIsOnlyAName() {
        assertEquals("photo.jpg", FileSave.safeName("photo.jpg"))
        assertEquals("passwd", FileSave.safeName("../../etc/passwd"))
        assertEquals("x.png", FileSave.safeName("C:\\dir\\x.png"))
        assertEquals("ab.txt", FileSave.safeName("a<>:\"|?*b.txt"))
        assertEquals("Dannify file", FileSave.safeName(".."))
        assertEquals("Dannify file", FileSave.safeName(""))
        assertEquals("tab", FileSave.safeName("t\u0000a\nb"))
        assertEquals(120, FileSave.safeName("x".repeat(500)).length)
    }

    @Test
    fun aTypeIsOnlyAType() {
        assertEquals("image/png", FileSave.cleanMime("image/png"))
        assertEquals("text/plain", FileSave.cleanMime("Text/Plain; charset=utf-8"))
        assertEquals("", FileSave.cleanMime("image"))
        assertEquals("", FileSave.cleanMime("image/png\nx"))
        assertTrue(FileSave.isPicture("image/webp"))
        assertFalse(FileSave.isPicture("application/pdf"))
    }

    @Test
    fun thePickerIsAskedForWhatTheInputAccepts() {
        assertEquals("image/*", FilePick.typeFor(arrayOf("image/*")))
        assertEquals("*/*", FilePick.typeFor(arrayOf("*/*")))
        assertEquals("*/*", FilePick.typeFor(arrayOf("")))
        assertEquals("*/*", FilePick.typeFor(null))
        assertEquals("image/*", FilePick.typeFor(arrayOf("image/png", "image/jpeg")))
        assertEquals("image/*", FilePick.typeFor(arrayOf("image/png,image/webp")))
        assertEquals("*/*", FilePick.typeFor(arrayOf("image/png", "application/pdf")))
        assertEquals("*/*", FilePick.typeFor(arrayOf(".pdf")))
    }
}
