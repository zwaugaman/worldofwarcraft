# Memory use with concurrent local worlds

The launcher avoids retaining a second complete JSON report during atomic
writes. It encodes directly into an unpublished temporary file, closes it, and
then replaces the destination. Formatting, Unicode handling, the final newline
and replacement retries are preserved. Encoding or replacement failure keeps
the previous complete report and removes the temporary file.

A retained real raid report of 4,234,918 bytes produced byte-identical output
with these serialization allocation peaks:

| Writer | Peak Python allocations during serialization |
| --- | ---: |
| Previous full-document encoding | 12,566,279 bytes |
| Streamed encoding | 75,331 bytes |

That is a 99.4% reduction in the measured serialization peak. This excludes the
already-loaded report, native allocations and the rest of the server. It is not
a 99.4% reduction in total realm RAM. Measurements used separate sequential
Python processes, the same source document, and matching output hashes. The
memory tracer changes timing; streaming trades extra small writes for a much
lower allocation peak. Existing raid supervisors continue independently of
report publication.

Future launcher-owned MySQL starts also pass `--performance-schema=OFF`,
including fresh database initialization. SQL profiling/instrumentation is not
needed by the local launcher and game queries. This does disable optional
Performance Schema diagnostics on those new processes. The 128 MiB InnoDB
buffer pool and the per-instance database paths, ports and data are retained.

A read-only observation of the existing MySQL 8.4.13 server found 269,067,904
bytes (256.6 MiB) attributed to `memory/performance_schema/%`. That quantifies
the instrumentation present in that server, rather than a measured before/after
saving for every realm. The installed binary accepted the future configuration
with `--validate-config`; no new database service was started for validation.
MySQL explains the [Performance Schema startup setting](https://dev.mysql.com/doc/refman/8.4/en/performance-schema-startup-configuration.html)
and the [limits of configuration validation](https://dev.mysql.com/doc/refman/8.4/en/server-configuration-validation.html).

These changes do not restart existing MySQL, SDK, viewer or world processes.
Running databases keep their startup configuration. Their existing owners
choose when to perform a normal saved restart. Saved actors and clock files
are not rewritten as a way to reduce memory. A fresh full runtime MySQL A/B
comparison has not been run under the current host pressure; no immediate
system-wide RAM saving is claimed for the startup option.

Choose `-Mode headless` when a viewer is unnecessary, or `-Mode server` when
attaching separate clients. Those modes already omit the corresponding
processes. Memory reservations and host-pressure admission checks were removed
at the user's request. These measurements are diagnostic information and do
not gate builds, tests or owned-world startup.

The retained source snapshots, matched-report measurements, native configuration
validation and focused test results are under
`var/local/instance-checks/memory-reduction-20261206/`.
