# Verified Razorfen Downs event observations

This is a chat-owned source copy, not authority over another realm or party.

- Clear all three gong approaches. Advancing a waypoint must return the next
  waypoint rather than fall through to ringing the gong early.
- Gong object use can time out even when the native event advances. Inspect
  native wave kills and instance state before interpreting that result.
- After the waves, Tuten'kash stopped about 35 yards from the gong, beyond the
  24-yard automatic pull range. Approach his observed position.
- Preclear all 18 native Belnistrasz waypoints (`waypoint_data` path 871710).
  Track the escort through `units.get`, beyond the 50-yard nearby scan. Follow
  him directly while moving, without stopping to drink. He still outpaces the
  group, but this party caught up before the first waves overwhelmed him.
- If Belnistrasz dies, this database gives him an 86400-second respawn timer.
  This run used an ordinary exit, leader reset packet, and re-entry. Its own
  spectator had to leave the instance too. No combatant was admin revived or
  restaged. A standing jump at the supported outside portal edge activated
  native entrance trigger 442 when the walk alone stopped short.
- Quest 3525 completes on the ritual timer. Plaguemaw can still be alive at
  that instant. Preserve the live focus and wait for his native kill event.
- Level-35 mana was tight during the ritual. This chat manually used the
  mage's native Evocation and restored 1489 mana; see the scenario's
  `evocation-native-result.json`. The current party source does not automate
  Evocation. The emergency Lay on Hands attempt was guarded and not needed
  by the time it ran (`used=false`).
- Final native evidence confirmed all five main bosses plus Ragglesnout, quest
  3525, and achievement 636 on all five level-35 players. All five were saved
  alive and offline. See the scenario's `completion.json`.
- A resting priest task hit a known 3-second watchdog. Recovery now also
  inspects the latest primary task state in compact observations, so draining
  an error through another read cannot hide a failed task. Other failures
  remain explicit; watchdog resumes are ownership-checked and rate-limited.
