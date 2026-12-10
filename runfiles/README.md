# Run files and local experiments

`runfiles.go` is the shared run-layout library. Some subdirectories retain
run-specific controllers, standalone Go programs, SDK overlays and evidence.
They are not all ordinary Go packages: a directory can contain several
independent `main` programs or replacement files for different SDK packages.

Those directories use a small `go.mod` as a package-discovery boundary. Do not
add them to the root `go.work`: wildcard builds and tests should discover the
shared library without treating archived tools or overlays as production code.
The root and `azsdk/` remain the two released modules.

Run individual tools from the repository root, with the intended file selected:

```powershell
./var/local/tools/go/bin/go.exe run ./runfiles/razorfen-l35-2361/check_lua.go
```

Go overlay commands also run from the repository root and continue to refer to
the retained replacement files. The module boundaries do not change overlay
contents, saved evidence, running executables or game state. These run-local
programs and overlays require their own focused validation; the normal checks
do not qualify them for runtime adoption.

Put new generated reports, screenshots, binaries and copied SDK trees under
`var/`, keeping reusable source and small intentional fixtures in the repository.
Existing run evidence stays in place. Native executables and libraries are
ignored wherever a private run builds them.
