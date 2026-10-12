#!/bin/bash
# Sets up the Monid CLI in Claude Code cloud sessions.
set -euo pipefail

# Only needed in the ephemeral cloud container; local machines manage their own setup.
if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

# Install the CLI version matching .claude/skills/monid/SKILL.md.
SKILL_VERSION=$(sed -n 's/^version: //p' "$CLAUDE_PROJECT_DIR/.claude/skills/monid/SKILL.md")
if [ "$(NO_COLOR=1 monid --version 2>/dev/null | awk '{print $2}')" != "$SKILL_VERSION" ]; then
  npm install -g "@monid-ai/cli@$SKILL_VERSION" >/dev/null 2>&1
fi

# Node's fetch ignores HTTPS_PROXY unless told otherwise; the CLI needs the agent proxy.
if [ -n "${CLAUDE_ENV_FILE:-}" ]; then
  {
    echo "export NODE_USE_ENV_PROXY=1"
    echo "export NODE_EXTRA_CA_CERTS=/root/.ccr/ca-bundle.crt"
    echo "export NODE_NO_WARNINGS=1"
    echo "export NO_COLOR=1"
  } >> "$CLAUDE_ENV_FILE"
fi

# The real API key lives in the environment's network secrets and is injected by the
# proxy on requests to monid.ai. The CLI refuses to run without a local key, so register
# a placeholder that the proxy overrides.
if ! NO_COLOR=1 monid keys list 2>/dev/null | grep -q proxy; then
  NO_COLOR=1 monid keys add -k monid_live_injectedbyproxy -l proxy >/dev/null
fi
