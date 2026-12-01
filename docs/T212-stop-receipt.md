# T212: durable stop-attempt receipts (offline building block)

Added a stop-only reservation wrapper for a future external watchdog. It creates a new private owned leaf, fsyncs the immutable job/target/deadline binding, and fsyncs an uncertain-attempt receipt before transport. A completed request gets a separate sanitized result. Any existing leaf, including an interrupted/partial attempt, blocks automatic replay. No token, response body or exception text is stored.

The deadline is monotonic and is valid only in the creating process's current clock epoch. This module does not resume timers after reboot, schedule an agent, obtain secrets, launch a service, verify machine state or authorize a run. A dead watchdog cannot send the stop; another monitor still needs to detect that failure. HTTP 204 remains acknowledgement only, and provider_run_allowed/machine_stopped_verified stay false.

Offline tests inspect files before a dummy transport, simulate transport failure and process interruption, check one-attempt behavior, fixed notebook binding and private permissions. No real API/provider/cloud call was made. Active-machine interruption and end-to-end watchdog service integration remain open.
