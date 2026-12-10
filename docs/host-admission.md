# Bounded commands without memory admission

Memory reservations, physical-RAM/commit/paging gates and the shared capacity
slot were removed at the user's request on 2026-12-06. Run authorized commands
directly; no coordinator memory slot or special exception is required.

For an optional real-time timeout and cleanup of only a command's newly owned
process tree:

```powershell
python scripts/run_owned_command.py --run-timeout 60 -- python.exe -c "print('running')"
```

Commands run independently, including from separate checkouts. Each command has
its own anonymous Windows Job Object, logs, cancellation and timeout. It never
waits for another caller's memory reservation or samples host pressure.
`--state-dir` chooses a log directory; it does not create a shared slot.

`scripts/host_admission.py` remains a compatibility entry point. Old memory and
slot flags are accepted and ignored. Existing historical logs are retained.
Normal realm/controller ownership, source correctness, cancellation and owned
cleanup still apply. The wrapper does not adopt or stop existing game worlds.

```powershell
python -m unittest discover -s scripts -p test_host_admission.py -v
```
