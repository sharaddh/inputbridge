package com.inputbridge.android

import com.inputbridge.android.net.FrameReader
import com.inputbridge.android.net.InputTiming
import com.inputbridge.android.protocol.Protocol
import com.inputbridge.android.qr.QrPayload
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.EOFException
import java.net.SocketTimeoutException

class ConnectionTest {
    private val key = ByteArray(32) { it.toByte() }
    private val session = "b".repeat(32)

    @Test fun rejectNetworkBacklogWithoutAssumingClockSynchronization() {
        val clock = InputTiming()
        val sent = 972_000_000_000L
        val received = 15_000_000_000L
        clock.observe(sent, received)
        val key = JSONObject().put("tSendMonoNs", sent + 100_000_000)
            .put("tCaptureMonoNs", sent + 90_000_000)
        // The same captured input has the same local deadline regardless of
        // whether Wi-Fi used 6 or 210 ms of the available time.
        val deadline = received + 90_000_000 + InputTiming.MAX_AGE_NS
        assertEquals(deadline, clock.deadlineNs(key, received + 106_000_000))
        assertEquals(deadline, clock.deadlineNs(key, received + 310_000_000))
        assertNull(clock.deadlineNs(key, received + 345_000_000))
        assertEquals(deadline, clock.deadlineNs(key, received + 110_000_000))
        assertNull(clock.deadlineNs(key.put("tCaptureMonoNs", sent - 200_000_000), received + 110_000_000))
    }

    @Test fun qrRequiresPrivateCanonicalIPv4AndCurrentFormat() {
        val obj = JSONObject().put("v", 3).put("k", "A".repeat(64))
        for (host in listOf("172.16.0.1", "172.31.1.2", "10.1.1.1", "192.168.0.5", "169.254.1.1")) {
            val code = QrPayload.parse(obj.put("a", "$host:27123").toString())
            assertEquals(host, code.host)
            assertEquals(27123, code.port)
            assertEquals(32, code.pin.size)
            assertEquals(16, code.key.size)
            assertFalse(code.enrolled)
        }
        for (address in listOf("localhost:80", "10.0.0.1:0", "8.8.8.8:80", "010.0.0.1:83",
            "127.0.0.1:80", "172.32.0.1:27123", "10.0.0.1:65536", "10.0.0.256:3")) {
            assertThrows(IllegalArgumentException::class.java) { QrPayload.parse(obj.put("a", address).toString()) }
        }
        assertThrows(IllegalArgumentException::class.java) {
            QrPayload.parse(obj.put("a", "192.168.1.1:27123").put("v", 1).toString())
        }
    }

    @Test fun utf8FrameSurvivesTimeoutsAndCombinedReads() {
        val stream = object : ByteArrayInputStream("déjà\nnext\n".toByteArray()) {
            var reads = 0
            override fun read(bytes: ByteArray, offset: Int, count: Int): Int {
                reads++
                if (reads == 2) throw SocketTimeoutException()
                return super.read(bytes, offset, if (reads == 1) 2 else count)
            }
        }
        val reader = FrameReader(stream)
        assertNull(reader.read())
        assertNull(reader.read())
        assertEquals("déjà", reader.read())
        assertEquals("next", reader.read())
        assertThrows(EOFException::class.java) { reader.read() }
    }

    @Test fun oversizedAndEmptyFramesAreRejected() {
        val reader = FrameReader(ByteArrayInputStream(ByteArray(Protocol.MAX_MESSAGE_BYTES) { 42 }))
        assertThrows(IllegalArgumentException::class.java) { repeat(8) { reader.read() } }
        assertThrows(IllegalArgumentException::class.java) {
            FrameReader(ByteArrayInputStream(byteArrayOf(10))).read()
        }
    }

    @Test fun invalidEncodingAndStringClockValuesAreRejected() {
        val frame = FrameReader(ByteArrayInputStream(byteArrayOf(0xC3.toByte(), 0x28, 10)))
        assertThrows(java.nio.charset.CharacterCodingException::class.java) { frame.read() }
        val badTime = JSONObject().put("tSendMonoNs", "20").put("tCaptureMonoNs", 15)
        assertThrows(IllegalArgumentException::class.java) { InputTiming().deadlineNs(badTime, 30L) }
    }

    @Test fun authenticatedFramesAreBoundToTheSessionAndSequence() {
        val payload = JSONObject().put("text", "Test / नमस्ते")
        val line = Protocol.encodeLine(Protocol.makeMessage("input", payload, session, 1, key))
        assertFalse(line.contains("नमस्ते"))
        val decoded = Protocol.decodeLine(line, key)
        assertTrue(Protocol.verify(decoded, key, session))
        assertFalse(Protocol.verify(decoded, key, "f".repeat(32)))
        val seq = Protocol.SequenceTracker()
        seq.reset(session)
        assertTrue(seq.check(decoded))
        assertFalse(seq.check(decoded))
        assertEquals(payload.getString("text"), decoded.getJSONObject("payload").getString("text"))
        assertThrows(java.security.GeneralSecurityException::class.java) { Protocol.decodeLine(line, ByteArray(32)) }
    }
}
