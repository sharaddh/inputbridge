# InputBridge 0.4 requirements

The [setup guide](../README.md) describes the supported source configurations. The original product brief records earlier design goals. The behaviors below are the acceptance criteria for this implementation.

| Area | Expected behavior |
| --- | --- |
| Desktop | Windows 11 with Tk and low-level hooks, or Linux with Tk on X11 or XWayland and a focused control window. |
| Phone | Android 8 or later. The user grants camera and applicable local network permissions, selects the IME for text and enables accessibility for touch and navigation. |
| Pairing | One phone per desktop. Show a code only for an active listener. Expire or replace unused codes. Reject a mismatched desktop certificate. Allow disconnect and revocation independently. |
| Switching | Start locally. Check readiness for keyboard only, mouse only or both. Activate only after the phone confirms that route. Pause and emergency return release input. |
| Keyboard | Carry desktop text, modifier state and supported editing shortcuts to the current Android editor. Handle Home, Recents and Back through accessibility. Never sync clipboard contents. |
| Pointer | Keep the latest absolute movement and preserve ordered, self-contained button and wheel events. Respect both rate limits, current display geometry and calibration. |
| Failure | Drop obsolete movement. Release control after queue overflow, lost capabilities, failed activation or missed confirmations. Reconnection must never replay previous input or restore an active route automatically. |
| Privacy | Keep credentials out of logs and ordinary settings. Store only protected enrollment data. Use a visible foreground service for the phone connection. |
| Diagnostics | Distinguish connectivity from input readiness. Report measured acknowledgment and frame timings. Keep status messages bounded. |

Android uses touch gestures. Native mouse hover, continuous native dragging, privileged input injection and guaranteed latency are outside the supported behavior. Platform-reserved chords may remain local. See the [test plan](TEST_PLAN.md) for release checks.
