#!/usr/bin/env bash
set -e

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

env_args=()
if [[ -f .env ]]; then
    env_args=(--env-file .env)
fi

pids=()
stop_services() {
    if ((${#pids[@]})); then
        kill "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap stop_services EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

OPENROUTER_MODEL="${OPENROUTER_MODEL:-deepseek/deepseek-v4.1-flash-1017}" \
    uv run "${env_args[@]}" uvicorn fraudlens.api.app:app --host 127.0.0.1 --port 8000 &
pids+=("$!")

FRAUDLENS_API_URL=http://127.0.0.1:8000 \
    uv run python -m streamlit run dashboard/app.py --server.address 127.0.0.1 \
    --server.port 8501 --server.headless true &
pids+=("$!")

wait -n "${pids[@]}"
