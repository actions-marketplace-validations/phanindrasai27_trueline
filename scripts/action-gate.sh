#!/usr/bin/env bash
# The body of the composite action, kept as a script so the repo's own tests can run it.
#
# Inputs come in as environment variables:
#   INPUT_FOLDER, INPUT_STATE, INPUT_TOLERANCE, INPUT_FULL, INPUT_FAIL_ON_REGRESSION
#   INPUT_EXCLUDE (one pattern per line)
#   INPUT_INSTALL  ("true" installs this action's package first)
#   INPUT_BOOTSTRAP ("true" builds a baseline from the base ref when it has none)
#
# An empty input is not passed on the command line at all, so the CLI falls back to
# .trueline/config.json and then to its own default. That is what lets a workflow be
# three lines: the settings live next to the corpus they describe.
# Writes verdict and exit-code to $GITHUB_OUTPUT when it is set, and to stdout always.
set -uo pipefail

folder="${INPUT_FOLDER:-}"
state="${INPUT_STATE:-.trueline}"
tolerance="${INPUT_TOLERANCE:-}"
full="${INPUT_FULL:-false}"
bootstrap="${INPUT_BOOTSTRAP:-true}"
fail_on_regression="${INPUT_FAIL_ON_REGRESSION:-true}"
install="${INPUT_INSTALL:-true}"
baseline_ref="${INPUT_BASELINE_REF:-}"
if [ "$baseline_ref" = "none" ]; then
  # The caller built its own baseline in this job, so there is no base branch to compare
  # against and none is looked for. This is for testing the action itself, not for gating a
  # pull request; a pull request with no base ref still fails closed below.
  echo "note: baseline-ref=none, so this run compares against the baseline in ${INPUT_STATE:-.trueline} only"
  baseline_ref=""
  no_base_ref=1
fi
# On a pull request the branch carries the corpus change. Compare against the base branch
# unless the caller says otherwise, or the gate reads a baseline that already contains it.
if [ -z "$baseline_ref" ] && [ -z "${no_base_ref:-}" ] && [ "${GITHUB_EVENT_NAME:-}" = "pull_request" ] && [ -n "${GITHUB_BASE_REF:-}" ]; then
  baseline_ref="origin/${GITHUB_BASE_REF}"
fi

if [ "$install" = "true" ]; then
  python -m pip install --quiet --disable-pip-version-check "${TRUELINE_PACKAGE:-.}"
fi

args=(--state "$state" gate)
[ -n "$folder" ] && args+=(--folder "$folder")
[ -n "$tolerance" ] && args+=(--tolerance "$tolerance")
if [ "$bootstrap" = "false" ]; then
  args+=(--no-bootstrap)
fi
# Keep globs, spaces and backslashes literal. The equals sign also lets a
# pattern start with a dash without being parsed as another CLI option.
while IFS= read -r pattern; do
  pattern=${pattern%$'\r'}
  if [ -n "$pattern" ]; then
    args+=("--exclude=$pattern")
  fi
done <<< "${INPUT_EXCLUDE:-}"

if [ "$full" = "true" ]; then
  args+=(--full)
fi
# Only read the baseline from the ref when it is actually there. A state directory that
# is generated inside the job (not committed on the base branch) has nothing to read, and
# saying so out loud beats either a hard error or a silent self-comparison.
if [ -n "$baseline_ref" ]; then
  # On a pull request the checkout is the branch under test. If the base ref is not there,
  # the only baseline available is the branch's own, and grading a branch against itself
  # passes a corpus that moved. That is the failure this action exists to prevent, so it
  # fails closed: fetch the ref, and if it still is not there, stop with an error.
  if ! git cat-file -e "${baseline_ref}^{commit}" 2>/dev/null; then
    # origin/<branch> is a remote-tracking ref: fetch it by its full name, and also try the
    # pull-request base ref, which is what a merge-commit checkout actually has
    git fetch --quiet --no-tags origin \
        "+refs/heads/${baseline_ref#origin/}:refs/remotes/${baseline_ref}" 2>/dev/null || true
    if ! git cat-file -e "${baseline_ref}^{commit}" 2>/dev/null && [ -n "${GITHUB_BASE_REF:-}" ]; then
        git fetch --quiet --no-tags origin \
            "+refs/heads/${GITHUB_BASE_REF}:refs/remotes/origin/${GITHUB_BASE_REF}" 2>/dev/null || true
    fi
  fi
  if ! git cat-file -e "${baseline_ref}^{commit}" 2>/dev/null; then
    echo "::error::the base ref ${baseline_ref} is not in this checkout, so there is nothing to compare against. Fetch it (actions/checkout with fetch-depth: 0) or pass baseline-ref explicitly."
    echo "verdict=error exit-code=3"
    [ -n "${GITHUB_OUTPUT:-}" ] && echo "verdict=error" >> "$GITHUB_OUTPUT" && echo "exit-code=3" >> "$GITHUB_OUTPUT"
    exit 3
  fi
  if ! git cat-file -e "${baseline_ref}:${state}/baseline.json" 2>/dev/null; then
    if [ "$bootstrap" = "false" ]; then
      echo "::error::${baseline_ref} has no ${state}/baseline.json, so there is nothing to compare against, and bootstrap is false. Commit the baseline on the branch you are merging into (\`trueline init\`, then commit ${state}/), or drop bootstrap: false."
      echo "verdict=error exit-code=3"
      [ -n "${GITHUB_OUTPUT:-}" ] && echo "verdict=error" >> "$GITHUB_OUTPUT" && echo "exit-code=3" >> "$GITHUB_OUTPUT"
      exit 3
    fi
    # Not an error on the first pull request in a repository: the gate builds the baseline
    # from the base ref's own corpus and grades the branch against it. Saying so here means
    # the job log explains where the baseline came from before the gate prints its verdict.
    echo "note: ${baseline_ref} has no ${state}/baseline.json, so this run builds one from ${baseline_ref}'s corpus. Commit ${state}/ on that branch and later runs read it instead."
  fi
  args+=(--baseline-ref "$baseline_ref")
fi

# The report is written from the same run, so the comment and the terminal cannot disagree.
report="${INPUT_REPORT:-}"
if [ -n "$report" ]; then
  args+=(--report "$report")
fi

trueline "${args[@]}"
code=$?

# 0 passed, 1 regressed, anything else is the tool failing to run: an error, not a verdict.
case "$code" in
  0) verdict=pass ;;
  1) verdict=fail ;;
  *) verdict=error ;;
esac
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  {
    echo "verdict=$verdict"
    echo "exit-code=$code"
    if [ -n "$report" ]; then echo "report=$report"; fi
  } >> "$GITHUB_OUTPUT"
fi
echo "verdict=$verdict exit-code=$code"
if [ "$verdict" = "error" ]; then
  echo "::error::trueline could not run (exit $code). This is not a retrieval regression." >&2
  exit "$code"
fi

if [ "$fail_on_regression" = "true" ] && [ "$code" -ne 0 ]; then
  exit "$code"
fi
exit 0
