package com.inputbridge.android

import com.inputbridge.android.ime.Navigation
import com.inputbridge.android.input.LatestPoint
import com.inputbridge.android.input.Pixel
import com.inputbridge.android.input.PointerSample
import com.inputbridge.android.input.UsableArea
import com.inputbridge.android.net.Route
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class InputTest {
    @Test fun aMoveBurstSchedulesOneFrameAtTheLatestPosition() {
        val points = LatestPoint()
        for (i in 1..10000) {
            assertEquals(i == 1, points.offer(PointerSample(i / 10000f, 0f, i.toLong())))
        }
        assertEquals(PointerSample(1f, 0f, 10000), points.take())
        assertNull(points.take())
        assertTrue(points.offer(PointerSample(0f, 1f, 10001)))
    }

    @Test fun displayEdgesAndOffsetArePixelAccurate() {
        val area = UsableArea(24, 80, 1104, 2340)
        assertEquals(Pixel(24, 80), area.point(0f, 0f))
        assertEquals(Pixel(1103, 2339), area.point(1f, 1f))
        assertEquals(Pixel(564, 1210), area.point(0.5f, 0.5f))
        assertEquals(Pixel(558, 1220), area.point(0.5f, 0.5f, -6, 10))
        assertEquals(Pixel(24, 2339), area.point(-2f, 2f, -200, 200))
        val single = UsableArea(9, 18, 10, 19)
        assertEquals(Pixel(9, 18), single.point(1f, 0.2f, -100, 50))
        assertNull(single.scroll(Pixel(9, 18), 120, false, 1f))
    }

    @Test fun wheelKeepsDirectionAndStaysWithinTheUsableAreaAtAllEdges() {
        val area = UsableArea(12, 24, 334, 704)
        for (x in listOf(12, 333)) for (y in listOf(24, 703)) {
            for (horizontal in listOf(true, false)) for (delta in listOf(-360, -1, 1, 360)) {
                val (start, end) = area.scroll(Pixel(x, y), delta, horizontal, 1.5f)!!
                for (p in listOf(start, end)) {
                    assertTrue(p.x in 12..333 && p.y in 24..703)
                    assertTrue(if (horizontal) p.y == y else p.x == x)
                }
                val distance = if (horizontal) end.x - start.x else end.y - start.y
                assertTrue(distance * delta > 0)
            }
        }
    }

    @Test fun navigationHasPriorityOverFocusedText() {
        fun nav(vk: Int, alt: Boolean = false, win: Boolean = false, editing: Boolean = true) =
            Navigation.forKey(JSONObject().put("vk", vk).put("alt", alt).put("win", win), editing)
        assertEquals(Navigation.RECENTS, nav(9, alt = true))
        assertEquals(Navigation.RECENTS, nav(9, win = true))
        assertEquals(Navigation.HOME, nav(91))
        assertEquals(Navigation.HOME, nav(92))
        assertEquals(Navigation.HOME, nav(68, win = true))
        assertEquals(Navigation.HOME, nav(36, editing = false))
        assertEquals(Navigation.BACK, nav(27))
        assertEquals(Navigation.BACK, nav(37, alt = true))
        assertEquals(Navigation.NOTIFICATIONS, nav(78, win = true))
        assertEquals(Navigation.QUICK_SETTINGS, nav(65, win = true))
        for ((key, action) in listOf(37 to Navigation.LEFT, 38 to Navigation.UP,
            39 to Navigation.RIGHT, 40 to Navigation.DOWN, 13 to Navigation.SELECT)) {
            assertEquals(action, nav(key, editing = false))
            assertNull(nav(key, editing = true))
            assertNull(Navigation.forKey(JSONObject().put("vk", key).put("ctrl", true), false))
        }
        assertNull(nav(9))
        assertNull(nav(36))
        assertNull(nav(67))
        assertNull(nav(86))
    }

    @Test fun inputRequiresTheActiveDeviceAndMatchingRoute() {
        val route = Route(7, mouse = true)
        val point = JSONObject().put("routeId", 7).put("kind", "pointer")
            .put("action", "move").put("x", 1.0).put("y", 0.0)
        assertTrue(route.permits(point))
        assertFalse(Route(7, keyboard = true).permits(point))
        assertFalse(route.permits(point.put("x", 2)))
        assertFalse(route.permits(point.put("x", "0.2")))
        assertFalse(route.permits(point.put("x", 0).put("routeId", 7.2)))
        assertFalse(route.permits(point.put("routeId", 7).put("action", "wheel")))
        assertFalse(route.permits(point.put("x", 0).put("routeId", 8)))
        val key = JSONObject().put("routeId", 7).put("kind", "key").put("vk", 65).put("action", "down")
        assertFalse(route.permits(key))
        assertTrue(Route(7, keyboard = true).permits(key))
        assertFalse(Route(7, keyboard = true).permits(key.put("ctrl", "true")))
        assertFalse(route.permits(point.put("routeId", 7).put("delta", 120).put("horizontal", 1)))
        assertFalse(Route().permits(key))
    }

    @Test fun routeFlagsMustMatchMode() {
        val obj = JSONObject().put("mode", "PHONE_MOUSE").put("routeId", 5)
            .put("keyboard", false).put("mouse", true)
        assertEquals(Route(5, mouse = true), Route.requested(obj))
        assertThrows(IllegalArgumentException::class.java) { Route.requested(obj.put("keyboard", true)) }
        assertThrows(IllegalArgumentException::class.java) { Route.requested(obj.put("mode", "UNKNOWN")) }
    }
}
