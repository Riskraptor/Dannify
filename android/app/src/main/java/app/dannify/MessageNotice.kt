package app.dannify

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.Person
import androidx.core.app.RemoteInput
import org.json.JSONObject

/**
 * A message for whoever uses Dannify, posted when the page asks
 * (desktop/bridge.js appNotify): a word in a listening room, say. On a
 * channel of its own, so it can be turned off apart from the updates.
 * Tapped, it opens Dannify where the tag says ("room-chat": the room's chat).
 *
 * A room's chat is shown the way a messaging app shows one: the room is the
 * conversation, each message under the name of whoever wrote it, the newest
 * few kept together in one notification while it is still up. It can be
 * answered from the notification itself (Reply): the answer is kept on the
 * phone's storage ([ReplyQueue]), goes to the page (dannify:room-reply), which
 * sends it into the room, and shows in the notification as sent. It stays kept
 * until the page says the room has it or never will, so a process killed on the
 * way loses nothing: the page, started again, asks for what is waiting.
 *
 * What the page passes (android_notify_message), all but text optional:
 *  - title, text, tag: as for any message ("room-chat", "room-mention");
 *  - id: the message's id, which a reply answers (its `re`);
 *  - from, fromId: who wrote it (name, and member id: one person each);
 *  - room: the room's name, the conversation's title;
 *  - roomId: which room it is: another room is another conversation, and a
 *    reply goes only to the room its notification was about;
 *  - at: when it was written (ms since 1970); me: this person's own name.
 * A room's message with an id is shown as a conversation; anything else as
 * before, one notification per tag, the newest.
 */
object MessageNotice {
    private const val CHANNEL = "messages"
    private const val ID_BASE = 3000
    private const val REQUEST_BASE = 60
    private const val REPLY_REQUEST = 700
    /** The conversation's own tag: one room at a time on a device. */
    private const val ROOM = "room-chat"
    const val KEY_REPLY = "dannify-reply"
    const val ACTION_REPLY = "app.dannify.ROOM_REPLY"
    const val EXTRA_RE = "re"
    const val EXTRA_ROOM = "room"
    private const val REPLY_PREFS = "dannify-room-replies"
    private const val REPLY_KEPT = "waiting"
    // Who says a word of the app's own in the conversation.
    private const val NOTE = "dannify"
    // The messages one notification keeps (Android shows the last few).
    private const val KEEP = 12

    /** One message in the room's notification. */
    data class Said(val id: String, val from: String, val fromKey: String, val text: String, val at: Long, val mine: Boolean)

    // The room's notification as it stands (any thread: under the lock).
    private val said = ArrayDeque<Said>()
    private var roomName = ""
    private var roomId = ""
    private var meName = ""

    private val replies by lazy {
        ReplyQueue(object : ReplyQueue.Store {
            private val prefs get() = app().getSharedPreferences(REPLY_PREFS, Context.MODE_PRIVATE)
            override fun read() = prefs.getString(REPLY_KEPT, null)
            // Written now: a process may be killed the moment this returns.
            override fun write(json: String) {
                prefs.edit().putString(REPLY_KEPT, json).commit()
            }
        })
    }

    /** Posted, or not (notifications are off): any thread. */
    fun post(m: JSONObject): Boolean {
        val title = m.optString("title")
        val text = m.optString("text")
        val tag = m.optString("tag")
        if (title.isEmpty() && text.isEmpty()) return false
        if (!UpdateNotice.allowed()) return false
        val id = m.optString("id")
        if (id.isNotEmpty() && tag.startsWith("room") && text.isNotEmpty()) {
            val from = m.optString("from").ifEmpty { title }
            val message = Said(
                id = id,
                from = from,
                fromKey = m.optString("fromId").ifEmpty { from },
                text = text,
                at = m.optLong("at").takeIf { it > 0 } ?: System.currentTimeMillis(),
                mine = false,
            )
            return synchronized(this) {
                val nowIn = m.optString("roomId")
                if (!stillShown() || anotherRoom(roomId, nowIn)) said.clear()
                roomId = nowIn
                m.optString("room").takeIf { it.isNotEmpty() }?.let { roomName = it }
                m.optString("me").takeIf { it.isNotEmpty() }?.let { meName = it }
                add(message)
                showRoom(alert = true)
            }
        }
        return plain(title, text, tag)
    }

    // Any other message: one notification per tag, the newest.
    private fun plain(title: String, text: String, tag: String): Boolean {
        val app = DannifyApp.instance
        val kind = kindOf(tag)
        val slot = (kind.hashCode() and 0x7fff) % 1000
        channel()
        val notice = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_dannify)
            .setColor(0xFF1ED760.toInt())
            .setContentTitle(title.take(200))
            .setContentText(text.take(500))
            .setStyle(NotificationCompat.BigTextStyle().bigText(text.take(500)))
            .setContentIntent(MainActivity.routeIntent(app, "notify:$kind", REQUEST_BASE + slot))
            .setAutoCancel(true)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .build()
        return runCatching {
            app.getSystemService(NotificationManager::class.java).notify(kind, ID_BASE, notice)
            true
        }.getOrDefault(false)
    }

    /**
     * A reply typed into the notification (main thread): kept first, then to the
     * page, which sends it into the room, and into the notification as sent.
     * With no page (the app had closed), it waits, and the notification says
     * opening Dannify sends it.
     */
    fun replied(text: String, re: String, room: String = "") {
        synchronized(this) {
            val reply = text.trim()
            if (reply.isEmpty()) {
                // Android shows the notification as sending until it is posted again.
                showRoom(alert = false)
                return
            }
            val kept = replies.add(reply.take(MAX_TEXT), re, room)
            add(Said("", "", "", reply.take(MAX_TEXT), System.currentTimeMillis(), mine = true))
            if (WebHost.page != null && Backend.ready != null) {
                WebHost.evaluate(replyScript(kept.text, re, room, kept.id))
                Log.i("Dannify", "room: a reply from the notification, handed to the page")
            } else {
                Log.w("Dannify", "room: a reply from the notification, kept until there is a page to send it")
                add(Said("", app().getString(R.string.app_name), NOTE, Words.get("replyNotSent", R.string.reply_not_sent), System.currentTimeMillis(), mine = false))
            }
            showRoom(alert = false)
        }
    }

    /** What waits to be sent, as JSON, for a page that started: any thread. */
    fun repliesWaiting(): String = replies.json()

    /** The room has this one: it goes for good, and a word that it was waiting
     *  goes from the notification. Any thread. */
    fun replySent(id: String) {
        synchronized(this) {
            if (!replies.done(id)) return
            if (said.removeAll { it.fromKey == NOTE } && stillShown()) showRoom(alert = false)
        }
    }

    /** This one can never go: the room has gone, or its chat is off. Said in
     *  the room's notification if it is up, in one of its own if not (a process
     *  that started again has none). Any thread. */
    fun replyFailed(id: String) {
        synchronized(this) {
            if (!replies.done(id)) return
            val words = Words.get("replyFailed", R.string.reply_failed)
            said.removeAll { it.fromKey == NOTE }
            if (said.isEmpty() || !stillShown()) {
                plain(app().getString(R.string.app_name), words, "room-reply")
                return
            }
            add(Said("", app().getString(R.string.app_name), NOTE, words, System.currentTimeMillis(), mine = false))
            showRoom(alert = false)
        }
    }

    /** This device is no longer in a room: its conversation goes, and with it
     *  the reply box, which had nowhere left to send to. Any thread. */
    fun roomLeft() {
        synchronized(this) {
            said.clear()
            roomId = ""
            runCatching { app().getSystemService(NotificationManager::class.java).cancel(ROOM, ID_BASE) }
        }
    }

    /** Whether a message from *now* belongs to a different room from the
     *  conversation up, *shown*. Older pages name no room: the same one. */
    internal fun anotherRoom(shown: String, now: String) = shown.isNotEmpty() && now.isNotEmpty() && shown != now

    private const val MAX_TEXT = 1000

    /** The event the page hears a reply by: {text, re, room, id}, safely quoted. */
    internal fun replyScript(text: String, re: String, room: String = "", id: String = ""): String {
        val detail = JSONObject().put("text", text).put("re", re).put("room", room).put("id", id).toString()
            // Allowed in JSON, not in every JavaScript before 2019.
            .replace(" ", "\\u2028")
            .replace(" ", "\\u2029")
        return "window.dispatchEvent(new CustomEvent('dannify:room-reply',{detail:$detail}))"
    }

    /** The last [KEEP] of *all*, oldest first. */
    internal fun kept(all: List<Said>): List<Said> = all.takeLast(KEEP)

    private fun add(s: Said) {
        said.addLast(s)
        while (said.size > KEEP) said.removeFirst()
    }

    // The room's conversation, posted (under the lock).
    private fun showRoom(alert: Boolean): Boolean {
        val app = app()
        channel()
        val user = Person.Builder()
            .setName(meName.ifEmpty { Words.get("you", R.string.you) })
            .setKey("me")
            .build()
        val style = NotificationCompat.MessagingStyle(user)
            .setConversationTitle(roomName.ifEmpty { Words.get("roomChannel", R.string.room_channel) })
            .setGroupConversation(true)
        for (s in kept(said.toList())) {
            val sender = if (s.mine) null else Person.Builder().setName(s.from).setKey(s.fromKey).build()
            style.addMessage(NotificationCompat.MessagingStyle.Message(s.text.take(MAX_TEXT), s.at, sender))
        }
        // A reply answers the newest message from someone else.
        val re = said.lastOrNull { !it.mine && it.id.isNotEmpty() }?.id ?: ""
        val notice = NotificationCompat.Builder(app, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_dannify)
            .setColor(0xFF1ED760.toInt())
            .setStyle(style)
            .setContentIntent(MainActivity.routeIntent(app, "notify:$ROOM", REQUEST_BASE + 999))
            .addAction(replyAction(app, re, roomId))
            .setAutoCancel(true)
            .setOnlyAlertOnce(!alert)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .build()
        return runCatching {
            app.getSystemService(NotificationManager::class.java).notify(ROOM, ID_BASE, notice)
            true
        }.getOrDefault(false)
    }

    private fun replyAction(app: Context, re: String, room: String): NotificationCompat.Action {
        val input = RemoteInput.Builder(KEY_REPLY)
            .setLabel(Words.get("replyHint", R.string.reply_hint))
            .build()
        // Mutable: Android puts the typed words into it. Explicit, to this app alone.
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
        val intent = Intent(app, RoomReply::class.java).setAction(ACTION_REPLY).putExtra(EXTRA_RE, re).putExtra(EXTRA_ROOM, room)
        val pending = PendingIntent.getBroadcast(app, REPLY_REQUEST, intent, flags)
        return NotificationCompat.Action.Builder(R.drawable.ic_stat_dannify, Words.get("reply", R.string.reply), pending)
            .addRemoteInput(input)
            .setSemanticAction(NotificationCompat.Action.SEMANTIC_ACTION_REPLY)
            .setShowsUserInterface(false)
            .setAllowGeneratedReplies(true)
            .build()
    }

    // Whether the room's notification is still up: once it is tapped or
    // swiped away, the next message starts a fresh one.
    private fun stillShown(): Boolean = runCatching {
        app().getSystemService(NotificationManager::class.java).activeNotifications.any { it.tag == ROOM && it.id == ID_BASE }
    }.getOrDefault(false)

    private fun channel() = UpdateNotice.channel(CHANNEL, Words.get("messagesChannel", R.string.messages_channel), NotificationManager.IMPORTANCE_DEFAULT)

    internal fun kindOf(tag: String) = tag.filter { it.isLetterOrDigit() || it == '-' || it == '_' }.take(40)

    private fun app() = DannifyApp.instance
}

/** A reply typed into a room's notification (MessageNotice). */
class RoomReply : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != MessageNotice.ACTION_REPLY) return
        val text = RemoteInput.getResultsFromIntent(intent)?.getCharSequence(MessageNotice.KEY_REPLY)?.toString() ?: ""
        MessageNotice.replied(text, intent.getStringExtra(MessageNotice.EXTRA_RE) ?: "", intent.getStringExtra(MessageNotice.EXTRA_ROOM) ?: "")
    }
}
