#!/usr/bin/env bash
# Checks a release tag before anything is published: its name, that its commit is on main,
# and that GitHub could verify its signature with a key in the owner's account (SSH or GPG).
# Needs a full clone, and GH_TOKEN and GITHUB_REPOSITORY as GitHub Actions sets them.
set -euo pipefail

tag="${1:?usage: verify_release_tag.sh vX.Y.Z}"
fail() {
  echo "::error::$1"
  exit 1
}

[[ "${tag}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$ ]] || fail "${tag} is not a version like v2.4.0"

git fetch --quiet origin main
git merge-base --is-ancestor "${tag}^{commit}" FETCH_HEAD || fail "the commit of ${tag} is not on main"

read -r type object < <(gh api "repos/${GITHUB_REPOSITORY}/git/ref/tags/${tag}" --jq '.object.type + " " + .object.sha')
[[ "${type}" == "tag" ]] || fail "${tag} is not signed: make it with 'git tag -s ${tag}'"

read -r verified reason < <(gh api "repos/${GITHUB_REPOSITORY}/git/tags/${object}" \
  --jq '(.verification.verified | tostring) + " " + .verification.reason')
[[ "${verified}" == "true" ]] || fail "GitHub could not verify the signature of ${tag} (${reason})"

echo "signed_tag_verified=true"
echo "${tag} is on main and its signature is verified by GitHub"
