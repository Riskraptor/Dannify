package app.dannify

import android.content.ClipboardManager
import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.webkit.JavascriptInterface
import com.chaquo.python.Python
import org.json.JSONArray
import org.json.JSONObject
import kotlin.concurrent.thread
import kotlin.system.exitProcess

/**
 * What the interface asks of the app (frontend/src/desktop/bridge.js): the
 * same calls the desktop window answers, under the same names, so the
 * interface needs to know very little about which one it is in.
 *
 * Quick answers come back at once ([call]); slow ones (signing in,
 * installing an update) come back later through window.__dannifyAndroidReply
 * ([callAsync]). Calls about a desktop window (its size, the tray) have
 * nothing to do on a phone and answer null.
 */
object WebBridge {
    private val main = Handler(Looper.getMainLooper())

    /** A link shared to the app before the page was there to open it. */
    @Volatile var pendingLink: String? = null

    /** A place in the app asked for from outside it, waiting for the page. */
    @Volatile var pendingRoute: String? = null

    @JavascriptInterface
    fun call(name: String, argsJson: String): String {
        val args = try { JSONArray(argsJson) } catch (_: Exception) { JSONArray() }
        return try {
            when (name) {
                "win_state" -> JSONObject().put("platform", "android").toString()
                "android_take_link" -> {
                    val link = pendingLink
                    pendingLink = null
                    if (link == null) "null" else JSONObject.quote(link)
                }
                "android_take_route" -> {
                    val route = pendingRoute
                    pendingRoute = null
                    if (route == null) "null" else JSONObject.quote(route)
                }
                "taskbar_playback" -> {
                    args.optJSONObject(0)?.let { MediaLink.update(it) }
                    "null"
                }
                // Songs being saved: {active, percent, text}, or null once done.
                "android_downloads" -> {
                    Downloads.update(args.optJSONObject(0))
                    "null"
                }
                // The app's update being fetched: {percent, text}, or null once
                // it is fetched or given up. Kept going with the app put away.
                "android_update_progress" -> {
                    Downloads.updateProgress(args.optJSONObject(0))
                    "null"
                }
                // In a listening room: {title, text}, or null once out of it.
                // The room's connection is kept with the app put away, and the
                // page woken now and then (dannify:room-wake).
                "android_room" -> {
                    val state = args.optJSONObject(0)
                    Ongoing.room(state)
                    if (state == null) MessageNotice.roomLeft()
                    "null"
                }
                // An update: its notification's words, found, or on its way in.
                "android_update_words" -> {
                    args.optJSONObject(0)?.let { UpdateNotice.keepWords(it) }
                    // A paused widget and notification say it in these words.
                    main.post {
                        PlayerWidgets.refresh()
                        MediaLink.redraw()
                    }
                    "null"
                }
                "android_update_found" -> {
                    val version = args.optString(0)
                    main.post { UpdateNotice.found(version) }
                    "null"
                }
                "android_update_clear" -> {
                    main.post { UpdateNotice.clear() }
                    "null"
                }
                "android_notify_state" -> JSONObject.quote(UpdateNotice.state())
                // A message of the page's (a word in a listening room):
                // {title, text, tag}, and for a room's chat also {id, from,
                // fromId, room, at, me} (MessageNotice.kt); true when posted.
                "android_notify_message" -> {
                    MessageNotice.post(args.optJSONObject(0) ?: JSONObject()).toString()
                }
                // Replies from the notification: those waiting, kept since they
                // were typed; one the room has; one the page could not send.
                "android_room_replies" -> MessageNotice.repliesWaiting()
                "android_room_reply_sent" -> {
                    MessageNotice.replySent(args.optString(0))
                    "null"
                }
                "android_room_reply_failed" -> {
                    MessageNotice.replyFailed(args.optString(0))
                    "null"
                }
                // Whether Dannify may install its updates, and why the last
                // install did not happen: {permission, error}.
                "android_install_state" -> Installer.describe()
                // The owner changed something, as the page heard it: the
                // notification and the widgets ask the backend again.
                "android_owner_changed" -> {
                    OwnerHold.refresh()
                    "null"
                }
                // A picture or file from a room's chat, saved on the phone:
                // (url, name, mime). True once it is on its way; false when it
                // is not the room server's. The page hears dannify:file-saved.
                "android_save_file" -> FileSave.save(args.optString(0), args.optString(1), args.optString(2)).toString()
                // "Keep this phone ready" for the person's other devices to
                // play on it: {on}. Kept by a quiet foreground service, which
                // starts the next time Dannify is on screen if asked out of sight.
                "android_devices_ready" -> {
                    Ongoing.devicesReady(args.optJSONObject(0)?.optBoolean("on") == true)
                    "null"
                }
                "android_notify_settings" -> {
                    main.post { UpdateNotice.openSettings() }
                    "null"
                }
                // Name that song's microphone (Mic.kt): where it stands, the
                // page's listening screen showing or not, Android's settings.
                "android_mic_state" -> JSONObject.quote(Mic.state())
                "android_mic_listening" -> {
                    Mic.listening(args.optBoolean(0))
                    "null"
                }
                "android_mic_settings" -> {
                    main.post { Mic.openSettings() }
                    "null"
                }
                // Name that song a tap away (ListenWidget.kt): what can be
                // offered, and the home screen's own question for the widget.
                "android_listen_offers" -> Listen.offers()
                // The phone's media volume, for the sound sheet's slider
                // (PhoneVolume.kt): read, set, followed while it is open.
                "android_volume_state" -> PhoneVolume.state()
                "android_volume_set" -> {
                    PhoneVolume.set(args.optInt(0))
                    "null"
                }
                "android_volume_watch" -> {
                    val on = args.optBoolean(0)
                    main.post { PhoneVolume.watch(on) }
                    "null"
                }
                "android_listen_widget" -> {
                    main.post { Listen.askWidget() }
                    "null"
                }
                "shell_open_external" -> {
                    val url = args.optString(0)
                    if (url.startsWith("https://") || url.startsWith("http://")) {
                        main.post { WebHost.openOutside(Uri.parse(url)) }
                        "true"
                    } else {
                        "false"
                    }
                }
                "clipboard_read" -> JSONObject.quote(clipboardText())
                "android_screen" -> Screen.current()
                "android_wallpaper_colours" -> Screen.wallpaperColours()
                "android_is_tv" -> Screen.isTv.toString()
                // The home screen player's shortcuts (WidgetPicks.kt).
                "android_widget_picks" -> {
                    WidgetPicks.update(args.optJSONArray(0) ?: JSONArray())
                    "null"
                }
                "android_page_ready" -> {
                    main.post { MainActivity.pageReady() }
                    "null"
                }
                "android_haptic" -> {
                    val kind = args.optString(0)
                    main.post { Screen.haptic(kind) }
                    "null"
                }
                "android_share_image" -> {
                    val name = args.optString(0)
                    val data = args.optString(1)
                    main.post { runCatching { Share.image(name, data) }.onFailure { Log.w("Dannify", "sharing a picture failed", it) } }
                    "true"
                }
                "android_share_text" -> {
                    val body = args.optString(0)
                    main.post { runCatching { Share.text(body) }.onFailure { Log.w("Dannify", "sharing text failed", it) } }
                    "true"
                }
                "android_keep_screen_on" -> {
                    val on = args.optBoolean(0)
                    main.post { Screen.keepOn(on) }
                    "null"
                }
                "android_can_go_back" -> {
                    val can = args.optBoolean(0, true)
                    main.post { MainActivity.canGoBack(can) }
                    "null"
                }
                "android_bars_over" -> {
                    val under = args.optString(0)
                    main.post { MainActivity.barsUnder(if (under.isEmpty()) null else under == "dark") }
                    "null"
                }
                "app_set_theme" -> {
                    val theme = args.optString(0)
                    main.post { MainActivity.themeChanged(theme) }
                    "null"
                }
                "app_quit" -> {
                    main.post { quit() }
                    "null"
                }
                "app_restart" -> {
                    main.post { restart() }
                    "true"
                }
                else -> "null"
            }
        } catch (e: Exception) {
            Log.w("Dannify", "the interface's $name failed", e)
            "null"
        }
    }

    @JavascriptInterface
    fun callAsync(id: String, name: String, argsJson: String) {
        val args = try { JSONArray(argsJson) } catch (_: Exception) { JSONArray() }
        when (name) {
            "account_sign_in" -> main.post {
                SignInActivity.start { cookies ->
                    if (cookies == null) {
                        reply(id, JSONObject().put("signed_in", false).put("error", "").toString())
                    } else {
                        // Kept the way the desktop keeps them (account.sign_in).
                        thread(name = "dannify-sign-in") {
                            val answer = Python.getInstance()
                                .getModule("dannify.shell.android.host")
                                .callAttr("sign_in", cookies.toString())
                                .toString()
                            reply(id, answer)
                        }
                    }
                }
            }
            "account_clear_session" -> main.post {
                SignInActivity.clearSession { reply(id, it.toString()) }
            }
            "app_install_update" -> {
                val path = args.optString(0)
                main.post {
                    UpdateNotice.clear()
                    Installer.install(path) { ok -> reply(id, ok.toString()) }
                }
            }
            "android_notify_ask" -> main.post {
                UpdateNotice.ask { yes -> reply(id, yes.toString()) }
            }
            // Android's page where Dannify is allowed to install its updates;
            // answered when the person is back from it.
            "android_install_allow" -> main.post {
                Installer.askPermission { yes -> reply(id, yes.toString()) }
            }
            // Android's question about the microphone; what it is afterwards.
            "android_mic_ask" -> main.post {
                Mic.ask { state -> reply(id, JSONObject.quote(state)) }
            }
            // Android's question, "Add this tile to Quick Settings?".
            "android_listen_tile" -> main.post {
                Listen.askTile { result -> reply(id, JSONObject.quote(result)) }
            }
            else -> reply(id, "null")
        }
    }

    private fun reply(id: String, json: String) {
        WebHost.evaluate("window.__dannifyAndroidReply && window.__dannifyAndroidReply(${JSONObject.quote(id)}, $json)")
    }

    private fun clipboardText(): String {
        val clipboard = DannifyApp.instance.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val clip = clipboard.primaryClip ?: return ""
        if (clip.itemCount == 0) return ""
        return clip.getItemAt(0).coerceToText(DannifyApp.instance)?.toString() ?: ""
    }

    /** Quit for real: the music stops, the notification goes, the app ends. */
    fun quit() {
        MediaLink.stop()
        WebHost.activity?.finishAndRemoveTask()
        main.postDelayed({ exitProcess(0) }, 300)
    }

    /** Start again in a fresh process (a new language, a repaired library). */
    fun restart() {
        val app = DannifyApp.instance
        val intent = app.packageManager.getLaunchIntentForPackage(app.packageName) ?: return
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK or android.content.Intent.FLAG_ACTIVITY_CLEAR_TASK)
        MediaLink.stop()
        app.startActivity(intent)
        main.postDelayed({ exitProcess(0) }, 300)
    }
}
