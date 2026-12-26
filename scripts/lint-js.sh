# The JS half of scripts/pre-commit, sourced by it (not run on its own): uses its HOST, REPO_ROOT,
# REPO_NAME, STAGED and TEMPLATES, and an `exit 1` here blocks the commit.
# shellcheck shell=bash disable=SC2154

# JS lint (extract inline scripts from templates)
# eslint's config imports @eslint/js + globals from exec-fn's node_modules, so
# both come from one exec-fn tree: HOST, or, when HOST is a tooling copy, the
# exec-fn checkout that owns this repo. The second case is a linked worktree of a
# submodule: git names no superproject there, so the shim runs the tooling copy,
# and eslint was skipped (2026-12-26). A clone on its own still skips, with a note.
# The config is passed by path: found by walking up, its web/ patterns missed a
# worktree nested in the app, and nothing was found for one outside exec-fn.
JS_HOST="$HOST"
if [ ! -d "$HOST/node_modules" ]; then
  GIT_COMMON="$(git rev-parse --path-format=absolute --git-common-dir)"
  case "$GIT_COMMON" in
    */.git/modules/*) JS_HOST="${GIT_COMMON%%/.git/modules/*}" ;;
  esac
fi
# Prefer exec-fn's own eslint: a distro /usr/bin/eslint (Ubuntu ships 6.x) predates flat
# config and dies on eslint.config.mjs with "couldn't find a configuration file".
ESLINT="$JS_HOST/node_modules/.bin/eslint"
[ -x "$ESLINT" ] || ESLINT="$(command -v eslint || true)"
# spire's old long lines are held out here too, while it is above.
ESLINT_ARGS=(-c "$JS_HOST/eslint.config.mjs")
if [ "$REPO_NAME" = "spire" ] && [ ! -f "$REPO_ROOT/.line-length" ]; then
  ESLINT_ARGS+=(--rule 'max-len: off')
fi
if [ ! -d "$JS_HOST/node_modules" ]; then
  echo "NOTE: skipping eslint -- no node_modules beside the tooling ($HOST)."
elif [ -n "$ESLINT" ]; then
  JSTMP="$(mktemp -d "$REPO_ROOT/.eslint-tmp-XXXXXX")"
  trap 'rm -rf "$JSTMP"' EXIT
  python3 - "$TEMPLATES" "$JSTMP" <<'PYEOF'
import sys, re
from pathlib import Path
tmpl_dir, outdir = sys.argv[1], sys.argv[2]
for f in Path(tmpl_dir).glob("*.html"):
    src = f.read_text()
    blocks = re.findall(r'<script(?![^>]*\bsrc\b)[^>]*>(.*?)</script>', src, re.DOTALL)
    if blocks:
        (Path(outdir) / (f.name + '.js')).write_text('\n;\n'.join(blocks))
PYEOF
  if ls "$JSTMP"/*.js &>/dev/null; then
    if ! "$ESLINT" "${ESLINT_ARGS[@]}" "$JSTMP"/*.js 2>&1 \
        | sed "s|$JSTMP/||g; s|\.html\.js|.html|g"; then
      echo ""
      echo "JS errors found — commit blocked. Fix before committing."
      exit 1
    fi
  fi
  # Lint staged web/*.js too (mainly the per-function size cap). Staged-only =
  # a ratchet: untouched legacy isn't forced, but a file you touch must comply.
  WEB_JS=$(printf '%s\n' "$STAGED" | grep -E '^web/.*\.js$' | grep -vE '^web/vendor/' || true)
  if [ -n "$WEB_JS" ]; then
    if ! "$ESLINT" "${ESLINT_ARGS[@]}" $WEB_JS 2>&1; then
      echo ""
      echo "JS errors found in web/ — commit blocked. Fix before committing."
      exit 1
    fi
  fi
fi

# ── No code swallowed by a mid-line // comment in staged web/*.js
# (scripts/lint-swallowed.py; it broke /spire 3x). ──
SWALLOW_FILES=$(printf '%s\n' "$STAGED" | grep -E '^web/[^/]+\.js$' || true)
if [ -n "$SWALLOW_FILES" ]; then
  # shellcheck disable=SC2086
  if ! python3 "$HOST/scripts/lint-swallowed.py" $SWALLOW_FILES; then
    echo "Code after a mid-line // never runs - commit blocked."
    exit 1
  fi
fi
