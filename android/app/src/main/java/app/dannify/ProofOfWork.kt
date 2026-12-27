package app.dannify

import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference

/**
 * The puzzle LRCLIB sets before it takes lyrics (Backend/dannify/lyrics_publish.py):
 * a number whose SHA-256, written after the challenge's prefix, sorts below
 * its target. About sixteen million tries on average. Python, on one core,
 * took a minute and more on a slower phone and could run out of time; here
 * every core searches. Python calls [solve] by name.
 *
 * The prefix and a number fit in one SHA-256 block, so the hash is worked
 * here rather than asked of the phone's MessageDigest: that one crosses into
 * native code twice a try, which cost more than the hashing, and four cores
 * of it were slower than Python's one. The rounds that see only the prefix
 * are the same for every number and are worked once.
 */
object ProofOfWork {
    /** The number that answers it, or -1 when [timeoutMs] runs out first. */
    @JvmStatic
    fun solve(prefix: String, targetHex: String, timeoutMs: Long): Long {
        val target = hex(targetHex)
        require(target.size == 32) { "the target is 32 bytes" }
        val pre = prefix.toByteArray(Charsets.UTF_8)
        val deadline = System.nanoTime() + timeoutMs * 1_000_000
        val workers = Runtime.getRuntime().availableProcessors().coerceIn(1, 8)
        val found = AtomicLong(-1)
        val done = AtomicBoolean(false)
        val failed = AtomicReference<Throwable>()

        // Each one tries every workers-th number from its own: none is tried
        // twice.
        val threads = (0 until workers).map { first ->
            Thread({
                try {
                    val search: Tries = if (pre.size <= MAX_PREFIX) Block(pre, target) else Digest(pre, target)
                    var n = first.toLong()
                    var tries = 0
                    while (!done.get()) {
                        if (search.answers(n)) {
                            if (found.compareAndSet(-1, n)) done.set(true)
                            return@Thread
                        }
                        n += workers
                        if ((++tries and 0xFFFF) == 0 && System.nanoTime() > deadline) done.set(true)
                    }
                } catch (e: Throwable) {
                    // Not thrown on the thread: that would end the app.
                    failed.compareAndSet(null, e)
                    done.set(true)
                }
            }, "dannify-pow-$first").apply { priority = Thread.NORM_PRIORITY - 1 }
        }
        threads.forEach(Thread::start)
        threads.forEach(Thread::join)
        if (found.get() < 0) failed.get()?.let { throw it }
        return found.get()
    }

    // A block holds 55 bytes of message; a number takes up to 19 digits.
    private const val MAX_PREFIX = 55 - 19

    private val IV = words("6a09e667 bb67ae85 3c6ef372 a54ff53a 510e527f 9b05688c 1f83d9ab 5be0cd19")
    private val K = words(
        "428a2f98 71374491 b5c0fbcf e9b5dba5 3956c25b 59f111f1 923f82a4 ab1c5ed5 " +
            "d807aa98 12835b01 243185be 550c7dc3 72be5d74 80deb1fe 9bdc06a7 c19bf174 " +
            "e49b69c1 efbe4786 0fc19dc6 240ca1cc 2de92c6f 4a7484aa 5cb0a9dc 76f988da " +
            "983e5152 a831c66d b00327c8 bf597fc7 c6e00bf3 d5a79147 06ca6351 14292967 " +
            "27b70a85 2e1b2138 4d2c6dfc 53380d13 650a7354 766a0abb 81c2c92e 92722c85 " +
            "a2bfe8a1 a81a664b c24b8b70 c76c51a3 d192e819 d6990624 f40e3585 106aa070 " +
            "19a4c116 1e376c08 2748774c 34b0bcb5 391c0cb3 4ed8aa4a 5b9cca4f 682e6ff3 " +
            "748f82ee 78a5636f 84c87814 8cc70208 90befffa a4506ceb bef9a3f7 c67178f2",
    )

    private interface Tries {
        fun answers(n: Long): Boolean
    }

    /** SHA-256 of prefix + number as one block, one search thread's own. */
    private class Block(private val pre: ByteArray, target: ByteArray) : Tries {
        private val goal = IntArray(8) { word(target, it * 4) }
        private val block = pre.copyOf(64)
        private val w = IntArray(64)
        private val out = IntArray(8)
        // Whole words of the prefix, and the state after their rounds.
        private val fixed = pre.size / 4
        private val mid = IV.copyOf()
        private var length = -1

        init {
            for (i in 0 until fixed) w[i] = word(block, i * 4)
            for (i in 0 until fixed) round(mid, i)
        }

        override fun answers(n: Long): Boolean {
            val end = pre.size + digits(n, block, pre.size)
            if (end != length) {
                // A number one digit longer: the padding and the length move.
                length = end
                block.fill(0, end, 64)
                block[end] = 0x80.toByte()
                val bits = end * 8
                block[62] = (bits ushr 8).toByte()
                block[63] = bits.toByte()
            }
            for (i in fixed until 16) w[i] = word(block, i * 4)
            for (i in 16 until 64) {
                val a = w[i - 15]
                val b = w[i - 2]
                val s0 = Integer.rotateRight(a, 7) xor Integer.rotateRight(a, 18) xor (a ushr 3)
                val s1 = Integer.rotateRight(b, 17) xor Integer.rotateRight(b, 19) xor (b ushr 10)
                w[i] = w[i - 16] + s0 + w[i - 7] + s1
            }
            var a = mid[0]
            var b = mid[1]
            var c = mid[2]
            var d = mid[3]
            var e = mid[4]
            var f = mid[5]
            var g = mid[6]
            var h = mid[7]
            for (i in fixed until 64) {
                val t1 = h + (Integer.rotateRight(e, 6) xor Integer.rotateRight(e, 11) xor Integer.rotateRight(e, 25)) +
                    ((e and f) xor (e.inv() and g)) + K[i] + w[i]
                val t2 = (Integer.rotateRight(a, 2) xor Integer.rotateRight(a, 13) xor Integer.rotateRight(a, 22)) +
                    ((a and b) xor (a and c) xor (b and c))
                h = g
                g = f
                f = e
                e = d + t1
                d = c
                c = b
                b = a
                a = t1 + t2
            }
            // Word by word, as unsigned numbers: the first that differs decides.
            out[0] = a
            out[1] = b
            out[2] = c
            out[3] = d
            out[4] = e
            out[5] = f
            out[6] = g
            out[7] = h
            for (i in 0 until 8) {
                val cmp = Integer.compareUnsigned(out[i] + IV[i], goal[i])
                if (cmp != 0) return cmp < 0
            }
            return false
        }

        private fun round(s: IntArray, i: Int) {
            val (a, b, c, d) = s
            val e = s[4]
            val f = s[5]
            val g = s[6]
            val h = s[7]
            val t1 = h + (Integer.rotateRight(e, 6) xor Integer.rotateRight(e, 11) xor Integer.rotateRight(e, 25)) +
                ((e and f) xor (e.inv() and g)) + K[i] + w[i]
            val t2 = (Integer.rotateRight(a, 2) xor Integer.rotateRight(a, 13) xor Integer.rotateRight(a, 22)) +
                ((a and b) xor (a and c) xor (b and c))
            s[7] = g
            s[6] = f
            s[5] = e
            s[4] = d + t1
            s[3] = c
            s[2] = b
            s[1] = a
            s[0] = t1 + t2
        }
    }

    /** A prefix too long for one block: the phone's own SHA-256. */
    private class Digest(private val pre: ByteArray, private val target: ByteArray) : Tries {
        private val md = MessageDigest.getInstance("SHA-256")
        private val message = pre.copyOf(pre.size + 20)
        private val digest = ByteArray(32)

        override fun answers(n: Long): Boolean {
            md.update(message, 0, pre.size + digits(n, message, pre.size))
            md.digest(digest, 0, 32)
            for (i in digest.indices) {
                val a = digest[i].toInt() and 0xFF
                val b = target[i].toInt() and 0xFF
                if (a != b) return a < b
            }
            return false
        }
    }

    /** [n] in decimal into [buf] from [at]; how many digits it took. */
    private fun digits(n: Long, buf: ByteArray, at: Int): Int {
        var len = 1
        var rest = n / 10
        while (rest > 0) {
            len++
            rest /= 10
        }
        var v = n
        for (i in at + len - 1 downTo at) {
            buf[i] = ('0'.code + (v % 10).toInt()).toByte()
            v /= 10
        }
        return len
    }

    private fun word(b: ByteArray, at: Int): Int =
        (b[at].toInt() and 0xFF shl 24) or (b[at + 1].toInt() and 0xFF shl 16) or
            (b[at + 2].toInt() and 0xFF shl 8) or (b[at + 3].toInt() and 0xFF)

    private fun words(s: String) = s.split(' ').map { it.toLong(16).toInt() }.toIntArray()

    private fun hex(s: String): ByteArray {
        val t = s.trim()
        return ByteArray(t.length / 2) { i -> t.substring(i * 2, i * 2 + 2).toInt(16).toByte() }
    }
}
