"""Compatibility entry point for the former host-admission wrapper.

Memory checks, reservations and shared capacity locking have been removed.
Only normal command timeout, cancellation and owned-process cleanup remain.
"""
from run_owned_command import *

if __name__ == "__main__":
    raise SystemExit(main())
