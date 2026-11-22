#!/usr/bin/env zsh
set -eu

repo_root="${0:A:h:h}"
test_root="$(mktemp -d /tmp/dcodex-test.XXXXXXXX)"
trap 'rm -rf -- "$test_root"' EXIT

codex_home="$test_root/codex"
fake_bin="$test_root/bin"
mkdir -p -- "$codex_home" "$fake_bin"

cat > "$codex_home/config.toml" <<'EOF'
  # model_provider = "custom" # keep provider comment
model = "gpt-5.5" # keep me
[profile]
name = "token"
EOF
cp -- "$codex_home/config.toml" "$test_root/config.before"

cat > "$fake_bin/codex" <<'EOF'
#!/usr/bin/env zsh
for arg in "$@"; do
    print -r -- "$arg"
done > "$DCODEX_ARGS"
EOF
chmod +x "$fake_bin/codex"

function launch() {
    DCODEX_ARGS="$test_root/args" CODEX_HOME="$codex_home" PATH="$fake_bin:$PATH" \
        zsh -c 'source "$1/function.zsh"; shift; "$@"' _ "$repo_root" "$@" --foo bar
}

token_config="$codex_home/token.config.toml"
expected=$'  model_provider = "custom" # keep provider comment\nmodel = "gpt-5.5" # keep me\n[profile]\nname = "token"'
launch dcodex
[[ -f "$token_config" ]]
[[ "$(<"$token_config")" == "$expected" ]]
[[ "$(<"$codex_home/config.toml")" == "$(<"$test_root/config.before")" ]]
[[ "$(<"$test_root/args")" == $'--profile\ntoken\n-c\nmodel="deepseek-flash"\n--foo\nbar' ]]

print -r -- '# hook trust marker' >> "$token_config"
touch -d '2030-01-01 00:00:00' "$token_config"
before=$(stat -c %y -- "$token_config")
launch dcodex
launch tcodex
[[ "$(stat -c %y -- "$token_config")" == "$before" ]]
[[ "$(<"$test_root/args")" == $'--profile\ntoken\n--foo\nbar' ]]

sed -i 's/^  model_provider/  #model_provider/' "$token_config"
touch -d '2030-01-01 00:00:00' "$token_config"
launch tcodex
[[ "$(<"$token_config")" == "$expected"$'\n# hook trust marker' ]]

print -r -- 'refreshed = true' >> "$codex_home/config.toml"
touch -d '2040-01-01 00:00:00' "$codex_home/config.toml"
launch tcodex
[[ "$(<"$token_config")" == "$expected"$'\nrefreshed = true' ]]

cat > "$token_config" <<'EOF'
# model_provider = "custom"
model_provider = "custom"
EOF
touch -d '2050-01-01 00:00:00' "$token_config"
before=$(stat -c %y -- "$token_config")
launch dcodex
[[ "$(stat -c %y -- "$token_config")" == "$before" ]]

cat > "$token_config" <<'EOF'
developer_instructions = """
# model_provider = "custom"
[Output format]
"""
# model_provider = 'custom'
# model_provider = "custom" # alternate spelling
EOF
touch -d '2050-01-01 00:00:00' "$token_config"
launch tcodex
[[ "$(<"$token_config")" == $'developer_instructions = """\n# model_provider = "custom"\n[Output format]\n"""\nmodel_provider = \'custom\'\n# model_provider = "custom" # alternate spelling' ]]
