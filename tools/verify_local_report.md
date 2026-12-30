# Check a local Linux receipt

Use a trusted Aoper checkout and its matching local host. Keep the release, receipt and any scenario file outside the checkout. The tool never updates the catalog, grants approval or submits a file.

For a list panel with a reviewed scenario, choose the paths yourself and run both commands on Linux.

```sh
AOPW=/trusted/aoper-wip/aopw
AOP=/trusted/bin/aop
"$AOPW" extension verify panel --file release.aopx --aop "$AOP" \
  --trials trials.json --json > receipt.json
python3 -B tools/verify_local_report.py --package release.aopx --report receipt.json \
  --host "$AOP" --trials trials.json --aopw "$AOPW"
```

For panel lifecycle checks, omit both `--trials` arguments. For other kinds, also change `panel` to `package` in the first command. This checks installation, restart and removal. It does not run an external runner or contact its service.

The checker binds the exact files, host, Linux support, permission denials and scenario coverage. It reruns the trusted verifier with private copies of the package and scenario. The receipt must match the new run except for elapsed times. The verifier requires Linux user and network namespaces. Only a successful comparison exits 0. Keep the screen and store checks listed in `not_run` separate.

To inspect an unsigned receipt without executing a program from the Aoper checkout, replace `--aopw "$AOPW"` with `--inspect-only`. Matching files give `files_match: true`, `rerun: false` and exit 4. Anyone can write such a receipt. Only a fresh independent run can confirm its observations.
