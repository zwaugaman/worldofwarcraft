# LEEROY local development

## Quiet, independent collaboration

The user finds cross-chat messages disruptive. Use shared files by default:
update the existing claim, current status or delivery record where another
owner can read it. Do not send routine progress, readiness, availability,
completion, hash, acknowledgment, correction or relay messages to other chats.
Do not broadcast this policy. Previously granted messaging permission is not
a request to keep sending updates.

Work independently within the already authorized scope. The coordinator is an
optional lookup and exception handler, not an approval checkpoint. Reuse prior
ownership agreements and published test/build evidence. Avoid acknowledgment
loops, repeated reviews and a new coordination receipt for every update.

Use a cross-chat message only for an immediate concrete blocker or ownership
conflict that shared records cannot resolve, and only with existing messaging
authorization. Send one concise request to the actual owner; do not relay it
through several chats or chase routine replies. Notify the human only when
their action is needed or they explicitly requested a completion notification.

## No memory reservations or admission gates

The user removed memory reservation scaffolding on 2026-12-06. Run authorized
work directly: do not require free-RAM, commit or paging thresholds, memory
reservations, a coordinator capacity slot, or a special memory-policy exception.
Do not stop a job because a host-memory floor was crossed. Existing memory
refusal reports are historical evidence, not instructions for future runs.

Keep normal timeouts, cancellation, per-realm/controller ownership locks and
cleanup of newly owned processes. Preserve other chats' actors, worlds and
saves. Those ownership rules do not reserve host capacity or require central
permission for independent work.

This checkout contains the shared Windows LEEROY/AzerothCore installation used
by multiple chats. Read [LOCAL-WINDOWS.md](LOCAL-WINDOWS.md) for runtime commands
and [docs/workstreams.md](docs/workstreams.md) before changing shared components.

For live simulation speed, startup, or controller timing, read
[docs/simulation-speed.md](docs/simulation-speed.md). Every local chat can use
the shared launcher from any folder; the user-wide `leeroy-simulation` skill
points to it. Speeds range from `0.1` to `10` and are selected at startup.

Use the realm assigned to the task or a unique new instance. Preserve other
chats' running worlds, saved actors and controllers. Omitting `--instance`
targets the original `default` realm. Change speed by normally stopping and
restarting only the owned realm; retain its database and clock file together.

Use the launchers' shared binary discovery rather than stale direct `bin/`
paths. Lua gameplay deadlines follow game time; RPC, readiness, I/O retries
and watchdogs require bounded real time. Starting a world does not attach an
autonomous controller. Keep native game windows closed unless requested.
