#!/usr/bin/env bash
# Fill missing platform runtime paths from the notebook environment only.
fodex_load_platform_env() {
    local source_file="${1:-/proc/1/environ}" entry key value
    [[ -r "$source_file" ]] || return 0
    while IFS= read -r -d '' entry; do
        [[ "$entry" == *=* ]] || continue
        key="${entry%%=*}"
        value="${entry#*=}"
        case "$key" in
            LD_LIBRARY_PATH|ROCM_PATH|ROCM_HOME|HIP_PATH)
                if [[ ! -v "$key" ]]; then
                    printf -v "$key" '%s' "$value"
                    export "$key"
                fi
                ;;
        esac
    done < "$source_file"
}
