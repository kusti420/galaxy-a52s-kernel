set -eu
cd "$(dirname "$0")"
b=$HOME/agents/kdata231/compile
python3 -B compare.py "$b/5b11de3a1f356c45c4735f65d7888da8e1d97935/drivers612/conn/data/src" "$b/265acd66539be758b69326412bb325498002ae81/drivers612/conn/data/src"
