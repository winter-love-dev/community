# Aoper Community

Aoper reads [list.json](list.json) when you open Community. Use the app to browse extensions, review permissions and install a compatible version.

## Official extensions

| Source | Contents | Build from the linked directory |
| --- | --- | --- |
| [Extensions](official/extensions/) | Claude and Codex runners, AWC preset and Rust recipes | `python3 tools/pack.py` |
| [Automation](official/automation/) | Operator, templates and source connectors | `python3 operator/build.py dist` |
| [Themes](official/themes/) | Santa theme and previews | `python3 tools/build.py` |

Automation and Themes each include its Apache 2.0 license.

Listed releases are published and signed under this repository.

## Release screenshots

List optional screenshots in the release metadata in display order. Attach each file to the same release as the package. Keep personal media out of the package and remove private information and metadata from screenshots before uploading them.

```json
{"images": [{"file": "panel.png", "alt": "A compact review log with two entries"}]}
```

Use at most six static PNG or JPEG files. Each file must be at most 2 MiB and each side at most 4096 pixels. Describe what each picture shows in one nonempty line of plain text, up to 200 characters. A blank description fails review with `image_alt`. The scanner verifies the actual files and derives sizes, dimensions and hashes. A failed update keeps the last passing release. Omit images or set the list to [] on a new version to publish without screenshots.

### Prepare a public copy

Install the dependencies in `tools/requirements.txt`. Work on a static PNG or JPEG up to 16 MiB and 4096 pixels per side. Use a new output name in a separate folder. This example hides a rectangle and notes that the pictured wallpaper is personal.

```sh
python3 tools/screenshot.py private.png detail.png \
  --alt "A two-column workspace in dark mode" \
  --hide 0,0,600,48 --excluded "wallpaper" --confirm-rights
```

Review the entire image and confirm you have the right to share everything that remains visible. Use `--hide` once per rectangle with left, top, right and bottom coordinates in the displayed orientation. The first pixel is `0,0`. The right and bottom edges are excluded. Cover names, account details, messages, window titles and paths. There is no automatic detection. Use `--excluded` to list any personal media that recipients will not receive. Use `--lang ko` for the Korean disclosure. Keep the caption free of personal details.

The tool flattens transparent pixels onto white, covers each rectangle in solid black and writes a new RGB PNG without the input metadata. Existing files are never overwritten. If the result exceeds 2 MiB, use a smaller capture. Inspect the public copy and its caption, then add the printed `images` entry to `aop-extension.json`. Attach only the public copy to the matching release. The tool never uploads it. The scanner refuses embedded text, EXIF, XMP, ICC profiles, private image chunks, embedded thumbnails and extra bytes after the picture. Prepare a clean PNG if the scanner reports `image_metadata`. Its checks cannot verify consent or identify private details in visible pixels.

## Data extensions

An extension of the kind `data` holds no code. Its `offers.json` names each thing it gives, with a form and a release number. The bot writes what the checker read into the `gives` field of the release. Raise the release number of a thing whenever its content changes. A new version that changes the content under the same number, or lowers it, is not listed and the last passing version stays.

## Change a listed extension without a release

The bot reads `aop-extension.json` again at every scan, from the default branch of the repository that holds the entry. The same file in any other repository changes nothing. A field that cannot be read keeps its last value, and its name appears in the entry's `listing_problem`.

```json
{
  "name": "Night", "description": "A dark, calm theme", "search": ["dark", "calm"],
  "listing": "ended", "notice": "Use night-two instead",
  "held": ["1.2.0"], "stopped": [{"version": "1.1.0", "reason": "Reads files it should not"}],
  "feedback_open": false, "handoff_to": "kim/night"
}
```

| Field | Effect |
| --- | --- |
| `listing` | `listed`, `hidden` (found by its repository address only), `ended` (shown, no new install), `withdrawn` (not shown, no new install or update) or `deleted` |
| `notice` | One line shown with the state, up to 300 characters |
| `held` | Versions no new install picks |
| `stopped` | Versions with a security fault. Each PC turns that version off and shows the reason |
| `feedback_open` | `false` locks the feedback issue |
| `handoff_to` | The repository to give the entry to |
| `name`, `description`, `search`, `images` | The words and pictures of the entry. `name` up to 80 characters, `description` up to 300, at most ten search words of 30 characters |

No state turns off an installed extension. Only `stopped` and a report do. Every state but `deleted` can be undone. A deleted ID is never listed again.

To give an entry away, set `handoff_to`. The new repository needs the topic, an `aop-extension.json` with the same ID and a signed release that passes the checks, and its publisher must be registered. The entry moves at the first scan that finds all of this. The wish lapses after 14 days. Remove the field and set it again to renew it. Earlier files and download counts stay with the entry.

## Publisher registration and renewal

A maintainer must confirm the publisher account and repository ownership independently. A key proves control of that key alone. For an existing account the maintainer also needs the current key holder's approval. A lost key requires separate identity recovery. The proposal tool never approves a publisher or changes the live catalog.

Use a trusted checkout. Put the proposed Ed25519 public key on one line in `new.pub` without a comment. Keep private keys on the signers' own machines. Pick a new empty directory for the proofs. Replace `sample` with the lowercase account name.

```sh
mkdir proofs
python3 tools/publisher.py sample new.pub > request
```

Inspect the request. It binds the account, the current and proposed public keys and the digest of the input list. The new key holder signs exactly those bytes. For renewal, the current key holder signs the same request on their machine.

```sh
ssh-keygen -Y sign -n aoper-publisher -f "$NEW_KEY" < request > proofs/new.sig
ssh-keygen -Y sign -n aoper-publisher -f "$CURRENT_KEY" < request > proofs/old.sig
```

First registration keeps one public key as a string. On renewal the proposal lists the new key first and marks the previous key as revoked. The scanner accepts signatures from any active key. The publisher uses the first active key. Revoked keys remain in the history and cannot register again.

Skip the second signature for first registration. For renewal, sign each existing release again with the new key. Use its approved SHA-256 value as `DIGEST`. Review the release identity, version, compatibility, digest, size and permissions before signing. Leave the release files unchanged.

```sh
python3 tools/publisher.py sample new.pub --release "$DIGEST" > release-input
ssh-keygen -Y sign -n aop-extension -f "$NEW_KEY" < release-input > "proofs/$DIGEST.sig"
```

Give the maintainer only the proposed public key and detached signatures. The maintainer checks the proofs on the same revision and creates a fresh output directory with the following commands.

```sh
python3 tools/publisher.py sample new.pub --proofs proofs --out proposal
python3 tools/bot.py validate --root proposal --out proposal
```

Review both JSON files together. Only the approved account key and its existing signatures should change. Apply both files in the same reviewed change. If the list changes first, start over with a new request. Missing, mismatched and stale proofs must be resolved before merging. Sign future release assets with the accepted key.

### Check release attachments after renewal

An existing release may still have a detached signature made with an earlier key. The bot checks the attached `.aopx.sig` against the current key. It reports `signature_missing` for a missing attachment and `bad_signature` for one that fails verification. Download the original package from its listed URL. From a trusted checkout of the renewed catalog, export the matching signature to a separate directory for review.

```sh
review=$(mktemp -d)
python3 tools/restore_signature.py "$TAG" "$PACKAGE" --out "$review"
```

The tool accepts one current holder's listed release matching the tag and filename. It verifies the catalog signature, package size, SHA-256 and signed manifest fields. It writes only a new `.aopx.sig` file and cannot upload, replace or approve anything. Keep the original attachment for comparison. After any approved repair, download both files again and rerun the full scan. A signature cannot repair missing build instructions or an unreproducible tag.

## Catalog checks

The [catalog bot](tools/bot.py) checks releases and maintains the list. [listing.py](tools/listing.py) holds the rules for the author fields above. There is no hosted CI. Run these checks from the repository root before pushing a change to `tools/`, `tests/`, `official/` or a root JSON file. They need Python 3 and `ssh-keygen`.

```sh
python3 -m pip install --only-binary=:all: -r tools/requirements.txt
python3 -m unittest discover tests
python3 tools/bot.py validate --out .
```

### Transport adapter releases

The bot refuses `transport_adapter` releases with `connection_trials` until it can receive independently verified transport and room trial records from the host for the exact package hash and each supported host version and platform. An author signature, a passing package scan and test results in the author's files cannot replace these records. This check also applies to handoffs and catalog publication. It leaves the bundled SSH transport unchanged.

### Compare maker declaration examples

Run the 43 pairs of declaration examples locally. The bot reads JSON on standard input. Each pair changes one field and must produce an acceptance and a numbered refusal. A missing pair, a duplicate key or a different outcome fails the run.

```sh
python3 -B tools/bot.py maker-cases < tests/data/maker_cases.json
```

To compare both checkers, run the following from the app checkout with a trusted community checkout next to it.

```sh
python3 -B awc/aopw/verify_community.py --community ../community --compare-pairs
```

[The checker](tools/maker_cases.py) uses the store's version, licence, listing, host name, shortcut, image description and public command compatibility checks on the relevant fields. Other questions cover supplied declarations or the shape of reported results. For example, question 4 checks that pictures are named. The release scanner still checks actual image files. Matching these examples establishes no signature, runtime behaviour, platform support or publishing approval. Neither command publishes anything.

### Compare a signed scan with AWC observations

For new signed scans, `state.json` keeps the release SHA-256 and the seven verdicts in order. It omits scanner diagnostics on success. The signed package format and existing list entries are unchanged. Older scan summaries remain useful as history. Run a fresh isolated scan to collect missing evidence.

A reviewer can compare a scan with the v1 panel plan and the results from a trusted Linux or macOS host. Generate `plan.json` locally with `aopw extension describe … --json`. Use the host trial output for `observed.json` and obtain the expected daemon digest independently. The fixed review-page example uses `awc/aopw/verify_review_page.py`. The example covers just that package. Keep the inputs under reviewer control. A publisher-supplied file cannot establish that the host ran the tests.

```sh
python3 tools/awc_review.py out plan.json observed.json \
  --tag review-page-v1.0.0 --host-sha256 "$DAEMON_SHA256"
```

Use the exact release tag from the scan. The command checks the signature against this checkout's publisher keys, matches the release identity and strict verdicts, then compares every declared trial with the observed outcome. Missing, stale, repeated or skipped results stop the comparison. It prints a summary and makes no changes to the list or publication policy.

For an update, keep the prior release in the trusted scan. The reviewer checks the signature of the
most recent earlier version for that platform. The locally generated `profile.lifecycle` must include
all five unrun steps. Each trusted host records `lifecycle` rows with `name`, `id`, `kind`, `version` and
`sha256` from its installed packages. The steps, in order, are `install_previous`, `update`, `rollback`,
`restart` and `update_again`. The restart must still show the previous file. The last update must
show the candidate again. For a first release on a platform the comparison covers only that file.
A count of zero in `transitions_by_platform` gives no evidence of an update or rollback.



## Run a scan

Nothing scans on a schedule. New releases, recalls, takeovers and download counts reach the list only when a maintainer runs a scan and pushes the result.

The scan builds other authors' sources. Run it on a disposable Linux machine with `gh`, `git`, Rust, ClamAV with a current database and `osv-scanner` installed. Those builds can read whatever the machine holds, so keep no write access on it: do not sign in with `gh auth login`, and use a read-only token as `READ_TOKEN`. Set `AOP_REPO` to the repository that supplies the released Linux checker. Its latest stable release must have a version tag, one `aop-linux-x86_64.tar.gz` with a release SHA-256 digest, and one regular `aop` file at the archive root. The scan cannot start without that release.

```sh
work=$(mktemp -d)
version=$(GH_TOKEN=$READ_TOKEN AOP_REPO=owner/repository python3 tools/checker_release.py "$work/aop")
export AOP_RUN_DIR="$work/run" AOP_DATA_DIR="$work/data"
env -u READ_TOKEN "$work/aop" daemon --sandbox &
"$work/aop" extension list   # repeat until the daemon answers
GITHUB_TOKEN=$READ_TOKEN python3 tools/bot.py scan --out out \
  --aop-latest "$version" --aop "$work/aop" --list-repo winter-love-dev/community
python3 tools/bot.py validate --out out
kill %1
```

Nothing is published yet. Copy `out/` to your own checkout, review it there, then publish:

1. For each row in `out/new_issues.json`, open an issue with its title, body and the `feedback` label. Put the issue address in the `feedback` field of the entry with the same `id` in `out/list.json`.
2. Run `python3 tools/bot.py validate --out out` again.
3. Copy `out/list.json`, `out/state.json` and `out/downloads.jsonl` to the repository root, commit the three files together and push.
4. Post each row in `out/comments.json` as a comment on the issue it names.
5. For each row in `out/locks.json`, lock the feedback issue when `locked` is `true` and unlock it when it is `false`.

If the list on `main` changed after the scan started, scan again instead of merging the files.

Each published scan adds one line to `downloads.jsonl`. The `at` field is the scan time in Unix seconds. The `totals` object maps extension IDs to cumulative file downloads, including updates. An absent ID means there was no complete reading. The list keeps the last known count in that case. Do not treat a missing reading as zero or infer traffic before the first sample.

Only paths in the trusted `catalog_sources` configuration can add official build roots. Community packages keep `aop-extension.json` at the repository root.

### Two release formats

Packages without a top-level `format` still use the original signature and the range from `aop_min` up to, but excluding, `aop_below`. For format 2 put `"format": 2` next to `manifest`. Include `api`, `needs`, `licence` and `policy` in the manifest and omit `aop_below`. Use an empty list for no required features. The strict checker decides which API, features, licences and policy edition are current. The bot compares its answer with the downloaded file and copies those fields into each release. A newer app stays in range until a failed recheck records `broken_from`.

Use the `aop-extension` SSH namespace for both formats. Sign the compact UTF-8 JSON array with no trailing newline. For format 2 the order is

```text
["aop-extension/v2",repo,id,kind,version,format,api,needs,aop_min,sha256,size,permissions,licence,policy]
```

New IDs must start with a lowercase letter. Use lowercase letters, digits and single hyphens, up to 40 characters. The strict checker reserves built-in names. The bot also checks names that look alike across repositories, including names already added during the scan.

### GitHub identity

Each entry records GitHub's numeric `owner_id` and `repo_id`. The scanner checks both the repository number and the current name. A failed lookup or a different account or repository stops automatic changes to that entry and records the reason in `last_failed`. A rename with both numbers intact updates the name. Earlier signed releases keep the repository name they were signed for in `earlier`. A new holder needs the existing handover process.

### Public names and package information

The strict checker lists public settings, points, commands, automations and places in `names`. Keep these names throughout a major version. A command cannot change from reading to changing data under the same name. The scanner checks the version order even when GitHub returns a newer release first. It copies the checked package's `about.json` into the format 2 release as `about` when present. A repository's current description cannot replace the tagged package's declaration.

## Keep copies of accepted releases

The default scan archive is
`~/.local/share/aoper-community/archive`. Set `--archive /path/to/archive` to
stage copies outside this checkout. Before discarding the scan machine,
verify the hashes and copy the new directories into private, persistent
storage. Keep earlier backups out of reach of the build process.
Each signed release that passes the strict checks gets a directory named by
the package SHA-256. It holds the package, its catalog signature, a Git
source archive of the checked tag and a receipt with both hashes and the
commit. A failed write or a conflicting copy stops that release from being
listed. Keep the signing machine and its keys separate from the build process.

## Sign the published list

Use a trusted full checkout on the owner's PC after the list commit has
reached `main`. Keep the private keys there. Never give a signing key to the
scan job. From the repository root, review the proposed serial, blocks,
immutable list URL and SHA-256, then sign and inspect the change.

```sh
git pull --ff-only origin main
python3 tools/head.py prepare
python3 tools/head.py sign
git status --short
cat head.json
git add -- head.json
git commit -s -m "Sign the published community list" -- head.json
git push origin HEAD:main
python3 tools/head.py verify
```

The default signing key is `~/.ssh/aoper-list`. The command signs the compact
UTF-8 text with `ssh-keygen -Y sign -n aop-list`, checks the signature against
its public key file and writes only `head.json`. Use `--public PATH` twice
to trust both the primary and spare public keys during rotation.
If main advances before the push, fetch the new state and generate a fresh
head against it. Never force a push or reset the serial. Enable the app's
trusted keys only after the first head is reachable and verified.

For a detached signature, use a shell that preserves bytes. The following
commands run on the owner's PC. Keep the temporary files outside this repo.

```sh
work=$(mktemp -d)
python3 tools/head.py prepare > "$work/input"
ssh-keygen -Y sign -n aop-list -f ~/.ssh/aoper-list < "$work/input" > "$work/input.sig"
python3 tools/head.py seal --signature "$work/input.sig"
```

For an urgent block, add `--add-blocks /path/to/blocks.json` to both
`prepare` and `sign` (or `seal`). The file is an array such as
`[{"id":"sample","reason":"Security report"}]`. To target one release,
include both `version` and `sha256` in the same row. This keeps the previous
list, earlier blocks and forwarding address and only raises the serial and
appends the new blocks. A normal update can set `--moved https://…/head.json`
to announce the next address. Use the same signing keys at the destination.

### Reviewing a panel on multiple systems

For an unsigned local receipt, follow [Check a local Linux or macOS receipt](tools/verify_local_report.md). A signed review also requires the scan and host observations described below.

Use the host digest supplied independently by the reviewer for each system.
The primary observation defaults to Linux. Set `--platform macos` or
`--platform windows` to change it. Repeat
`--also macos "$MAC_DAEMON_SHA256" observed-macos.json` for each additional
target in the package. The plan and scanned release must list the same
platforms. A missing observation, a repeated target or a mismatched host
fails the comparison. A legacy plan without a list covers only the selected
host. The comparison cannot certify where an untrusted observation came
from. Obtain observations directly from trusted runners.

For format 2, each observation must include the `understood` object read with
`extension.format.read` from that running daemon. Review checks its supported
format and API range, required features, licence and policy against the signed
release. Regenerate old observations with the current host verifier. Do not
fill in capabilities by hand or take them from the package.

### Rehearse a format 2 review

Use this opt-in check before enabling the new review policy. Keep the ordinary
comparison available while the released app and the 16 official entries are
being migrated. This command reads local files and does not publish anything.

```sh
python3 tools/awc_review.py out plan.json observed.json \
  --tag review-log-v1.1.0 --host-sha256 "$DAEMON_SHA256" \
  --host-version "$DAEMON_VERSION" --strict-reference store-reference.json \
  --package review-log-1.1.0.aopx
```

For a primary Mac observation, add `--platform macos` and use the Mac daemon's digest. The observation must record `host.system` as `Darwin` and `host.arch` as `arm64` or `x86_64`. Use a release whose trial declarations cover macOS. A Linux-only trial does not establish Mac coverage.

The last three options in the example are required together. Keep the original release file.
The reviewer checks its size and SHA-256 against the signed scan, compares
the manifest and `about.json` with that scan, and reads `panel.json` to
check which actions and storage locations the panel declares. It never
runs the package, its build command or its WebAssembly. The ordinary
comparison above remains available for older records and does not check
package bytes.

Each host observation must include a `scope` object. For the review log
on Linux it looks like this.

```json
{
  "commands": [],
  "permissions": [],
  "keeps": [{"name": "records", "place": "project"}],
  "trials": ["install", "keyboard", "narrow", "off", "other_project", "remove"]
}
```

Use sorted lists without duplicates. Include every open command, requested
permission, and stored item with its location. Include every declared trial
on that system, including any extra cases. When the manifest omits platforms,
supply one observation for each system in the trial rows. For a panel with
logic, the plan and observed results must include the valid and invalid
input cases for each intent and a refusal for each requested permission.
For `package_mismatch`, check the exact release bytes, scan, declarations
and generated plan. For `scope_mismatch`, regenerate the host observations
on the same release.

Generate the plan from the reviewed contract and package. Obtain the proposed
store copy independently as the JSON object with `en` and `ko` strings that the
store will display. Both must exactly match the generated `reference`. Making
a second copy of the plan only exercises the interface.

Pin the same daemon version on all tested systems and supply the binary digest
for each system separately. A trusted runner records the version reported by
the daemon in `host.version` and the digest of the original unfilled plan in
`plan_sha256`. Use Python's `sha256(json.dumps(plan, sort_keys=True,
separators=(",", ":"), allow_nan=False).encode()).hexdigest()`. Regenerate
observations after any change to the plan. The scope describes coverage.
A maker can supply matching declarations and results without running a trial.
Only observations collected independently on trusted hosts can establish
execution. The comparison grants no approval and changes no signed catalog.
`bot.py scan` does not read maker observations as approval evidence.

Within a major version keep open commands available, preserve the first
automation check and command lists, and keep alert destinations, reach and
end conditions stable. The store checks the English and Korean point guides against the package
read before invoking the host. This includes the English fallback, call
signatures, refusals, examples, changes, attachment and missing-tool cases.
The host supplies the published text. Point translations must describe the same names,
forms, availability, API version ranges and permissions. Only rows may be
open or closing. Within one package major version, an offered point may
widen its API range or drop permissions. It cannot withdraw supported
versions or introduce a new permission. Publish a separate closing release before removing
an open point. The checker examines both neighbouring versions when tags
arrive out of order.

### Retiring a public name

Keep the name and its meaning throughout the current major version. To remove
a name in a later major version, list a release that still provides it. Include
one line such as `Closing: command:open` per name in the first ten nonempty
lines of its release notes (200 characters per line). Use the exact public
name from the checker. For a point, publish its checked `closing` state.
Keep the warning in intervening releases. The 30-day period starts at first
listing, independent of tag dates. Removing a warning resets the period.
An edit to an already listed release cannot add or remove its warnings.
The bot checks the timeline in version order during scanning and publication.
