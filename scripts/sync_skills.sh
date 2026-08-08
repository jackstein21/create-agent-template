#!/usr/bin/env bash
# Keep the vendored langchain-ai/langchain-skills agent skills in sync.
#
# Layout (see README "Agent skills"):
#   .agents/skills/<skill>/   real files, committed to git
#   .claude/skills/<skill>    symlink -> ../../.agents/skills/<skill>, committed
#   skills-lock.json          what `npx skills` recorded at install time
#
# Subcommands:
#   check    (default) diff the vendored tree against upstream main
#   update   pull the latest upstream skills into .agents/skills
#   restore  rebuild .agents/skills from skills-lock.json
#   link     recreate the .claude/skills symlinks
set -euo pipefail

REPO="langchain-ai/langchain-skills"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# `npx skills` only ever writes .agents/skills; Claude Code reads .claude/skills.
# Every mutating subcommand ends here so the two stay consistent.
link_claude() {
  mkdir -p .claude/skills
  local skill name
  for skill in .agents/skills/*/; do
    name="$(basename "$skill")"
    ln -sfn "../../.agents/skills/$name" ".claude/skills/$name"
  done
  # Drop symlinks whose target no longer exists (skill removed upstream).
  for skill in .claude/skills/*; do
    [ -e "$skill" ] || rm -f "$skill"
  done
  echo "linked $(ls -1 .agents/skills | wc -l | tr -d ' ') skills into .claude/skills"
}

check() {
  local tmp sha
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' RETURN

  sha="$(git ls-remote "https://github.com/$REPO" main | cut -f1)"
  echo "upstream $REPO@main = ${sha:0:12}"

  curl -sL "https://github.com/$REPO/archive/refs/heads/main.tar.gz" | tar -xz -C "$tmp"

  if diff -rq "$tmp"/*/config/skills .agents/skills; then
    echo "in sync — vendored skills are byte-identical to upstream"
  else
    echo
    echo "drift detected (above). Run: scripts/sync_skills.sh update"
    return 1
  fi
}

case "${1:-check}" in
  check)   check ;;
  update)  npx -y skills@latest update --project --yes; link_claude ;;
  restore) npx -y skills@latest experimental_install; link_claude ;;
  link)    link_claude ;;
  *) echo "usage: $0 [check|update|restore|link]" >&2; exit 2 ;;
esac
