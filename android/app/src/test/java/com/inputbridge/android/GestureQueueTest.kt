package com.inputbridge.android

import android.os.Looper
import com.inputbridge.android.input.GestureQueue
import com.inputbridge.android.input.Pixel
import com.inputbridge.android.input.PointerMetrics
import com.inputbridge.android.input.UsableArea
import com.inputbridge.android.net.Route
import com.inputbridge.android.service.InputAccessibilityService
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.time.Duration

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class GestureQueueTest {
    private val controller = Robolectric.buildService(InputAccessibilityService::class.java)
    private val service = controller.get()
    private val shadow = shadowOf(service)
    private val gestures get() = shadow.gesturesDispatched
    private val metrics = PointerMetrics()
    private val route = Route(1, mouse = true)
    private var current = route
    private val queue = GestureQueue(service, metrics) { current === it }
    private val point = Pixel(75, 90)
    private val area = UsableArea(0, 0, 300, 600)

    @Before fun setup() {
        controller.create()
        shadow.setCanDispatchGestures(true)
    }

    @After fun close() {
        queue.clear()
        controller.destroy()
    }

    private fun complete(index: Int) {
        val item = gestures[index]
        item.callback().onCompleted(item.description())
        shadowOf(Looper.getMainLooper()).idle()
    }

    @Test fun doubleClickKeepsBothTapsAndDoesNotCancelTheFirst() {
        repeat(2) { queue.tap(route, Long.MAX_VALUE, point) }
        assertEquals(1, gestures.size)
        complete(0)
        assertEquals(2, gestures.size)
        complete(1)
        assertEquals(2L, metrics.snapshot()["gestures"])
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(1))
        assertEquals(0L, metrics.snapshot()["stale"])
    }

    @Test fun queuedEventsRespectTheOriginalDeadlineAndRouteIdentity() {
        queue.tap(route, Long.MAX_VALUE, point)
        queue.tap(route, System.nanoTime() - 1, point)
        queue.swipe(route, Long.MAX_VALUE, point, Pixel(250, 500), 90L)
        complete(0)
        assertEquals(2, gestures.size)
        assertEquals(90L, gestures.last().description().getStroke(0).duration)
        queue.tap(route, Long.MAX_VALUE, point)
        current = route.copy()
        complete(1)
        assertEquals(2, gestures.size)
        assertEquals(2L, metrics.snapshot()["stale"])
    }

    @Test fun adjacentWheelTicksMergeAndDirectionChangesSurvive() {
        queue.tap(route, Long.MAX_VALUE, point)
        for (tick in listOf(120, 120, -120)) {
            queue.wheel(route, Long.MAX_VALUE, point, tick, false, area, 1f)
        }
        queue.wheel(route, Long.MAX_VALUE, point, -120, true, area, 1f)
        repeat(4) { complete(it) }
        assertEquals(4, gestures.size)
        assertEquals(4L, metrics.snapshot()["gestures"])
    }

    @Test fun oldCompletionCannotAdvanceANewRoute() {
        queue.tap(route, Long.MAX_VALUE, point)
        queue.clear()
        current = Route(2, mouse = true)
        repeat(2) { queue.tap(current, Long.MAX_VALUE, point) }
        complete(0)
        assertEquals(2, gestures.size)
        complete(1)
        assertEquals(3, gestures.size)
        complete(2)
        assertEquals(2L, metrics.snapshot()["gestures"])
    }
}
