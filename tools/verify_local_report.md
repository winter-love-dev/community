# Check a local Linux or macOS receipt

Use a trusted Aoper checkout and its matching local host. Keep the release, receipt and any scenario file outside the checkout. The tool never updates the catalog, grants approval or submits a file.

Use Python 3.11 or later. For a list panel with a reviewed scenario, choose the paths yourself and run both commands on the same Linux or macOS machine.

```sh
AOPW=/trusted/aoper-wip/aopw
AOP=/trusted/bin/aop
"$AOPW" extension verify panel --file release.aopx --aop "$AOP" \
  --trials trials.json --json > receipt.json
python3 -B tools/verify_local_report.py --package release.aopx --report receipt.json \
  --host "$AOP" --trials trials.json --aopw "$AOPW"
```

For panel lifecycle checks, omit both `--trials` arguments. For other kinds, also change `panel` to `package` in the first command. This checks installation, restart and removal. It does not run an external runner or contact its service.

The checker binds the exact files, host, platform, permission denials and scenario coverage. It reruns the trusted verifier with private copies of the package and scenario. The receipt must match the new run except for elapsed times. The verifier runs with a temporary home and `PATH=/usr/bin:/bin`. On macOS the checkout's Python launcher reuses the checker's interpreter. Linux requires user and network namespaces. If the host cannot apply its isolation rules, the check fails.

When the manifest lists targets, include `linux` for Linux and `macos` for a Mac. The Mac receipt records `system` as `Darwin`, `arch` as `arm64` or `x86_64`, and `os_release` as the numeric kernel release from `uname -r`. Generate a fresh receipt after upgrading the kernel or switching architectures. Only a successful comparison exits 0. Keep the screen and store checks listed in `not_run` separate.

To inspect an unsigned receipt without executing a program from the Aoper checkout, replace `--aopw "$AOPW"` with `--inspect-only`. Matching files give `files_match: true`, `rerun: false` and exit 4. Anyone can write such a receipt. Only a fresh independent run can confirm its observations.
