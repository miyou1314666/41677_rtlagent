# Reuse the exact platform image supplied for the current cloud instance.
# Override BASE_IMAGE explicitly when validating a different platform image.
ARG BASE_IMAGE=10.5.10.12:1808/radeon-cloud-global/fpgachina-rtlhls@sha256:a7cf627e11708e8a6dcd9de689ff934f7b450b79369ebc7bb0217e8b54d81e56
FROM ${BASE_IMAGE}

USER root
SHELL ["/bin/bash", "-eo", "pipefail", "-c"]
WORKDIR /opt/agent

# Preserve the image's ROCm/EDA paths; use its Python for both installation
# and execution so pyslang and the ROCm Python libraries share an interpreter.
ENV PATH="/opt/python/bin:${PATH}" \
    FODEX_PYTHON=/opt/python/bin/python \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Fail during the build if an override image does not supply the native stack.
# Do not run GPU inference or invoke Vivado while building.
RUN python3 -c 'import os, sys; assert sys.version_info >= (3, 11), "Python >=3.11 required"; assert os.path.samefile(sys.executable, os.environ["FODEX_PYTHON"]), "python3 must use the platform interpreter"' \
    && test -x /opt/llamacpp/llama-server \
    && test -d "${XILINX_VIVADO:?Base image must export XILINX_VIVADO}/bin" \
    && for tool in curl flock setsid find; do command -v "$tool" >/dev/null || exit 1; done

COPY requirements.txt ./
RUN python3 -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python3 -c 'import pyslang; assert pyslang.__version__ == "12.0.0"'

# Competition source and runtime knowledge only; no contributor workflows,
# developer adapters, tests, historical runs or downloaded model weights.
COPY agent/ agent/
COPY skill/ skill/
COPY serve/ serve/
COPY model/MODEL.md model/MODEL.md
COPY run.sh run_baseline.sh baseline.py manifest.json REPORT.md ./

# Install the exact validated HIP artifact offline, without initializing a GPU.
RUN python3 -B -m serve.operators.build

ENV LLM_BACKEND=openai \
    FODEX_VIVADO_BACKEND=native \
    FODEX_REQUIRED_VIVADO_VERSION=2026.1 \
    FODEX_TARGET_PART=xczu3eg-sbva484-1-e \
    AGENT_TMP=/var/tmp/fodex \
    EDA_TMP=/var/tmp/eda \
    TMPDIR=/var/tmp/fodex/tmp \
    FODEX_EXPERIENCE_REVIEW_ROOT=/var/tmp/fodex/experience-review

RUN chmod +x run.sh run_baseline.sh serve/start.sh serve/llamacpp.sh serve/run_api.sh \
    && mkdir -p "$AGENT_TMP" "$EDA_TMP" "$TMPDIR" "$FODEX_EXPERIENCE_REVIEW_ROOT" \
    && python3 -B -m agent.main --help >/dev/null \
    && python3 -B -m serve.api --help >/dev/null \
    && ./serve/llamacpp.sh --check >/dev/null

# The GGUF at manifest.model.local_path must be mounted before startup.
# Resident processes start only via serve/start.sh, separately from run.sh.
EXPOSE 7860
ENTRYPOINT []
CMD ["/bin/bash"]
