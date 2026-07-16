#!/usr/bin/env bash
# Regenerates opampserver/proto/opamp/v1/*_pb2.py from the vendored opamp-spec .proto files.
#
# The .proto sources are vendored under opampserver/proto/opamp_spec/proto/opamp/v1/
# at a pinned commit of open-telemetry/opamp-spec (see PINNED_COMMIT below). To pull a
# newer spec version, update PINNED_COMMIT, re-run the curl commands in this file's
# history, then re-run this script.
set -euo pipefail

PINNED_COMMIT="382327c8d2826a41cb17f881ed67c60c782b0997"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROTO_SRC_ROOT="${ROOT_DIR}/opampserver/proto/opamp_spec/proto"
OUT_DIR="${ROOT_DIR}/opampserver/proto"

echo "Generating Python protobuf stubs from opamp-spec@${PINNED_COMMIT}"

python -m grpc_tools.protoc \
    -I "${PROTO_SRC_ROOT}" \
    --python_out="${OUT_DIR}" \
    --pyi_out="${OUT_DIR}" \
    "${PROTO_SRC_ROOT}/opamp/v1/anyvalue.proto" \
    "${PROTO_SRC_ROOT}/opamp/v1/opamp.proto"

# Ensure generated packages are importable.
touch "${OUT_DIR}/opamp/__init__.py" "${OUT_DIR}/opamp/v1/__init__.py"

echo "Done. Generated: ${OUT_DIR}/opamp/v1/opamp_pb2.py, ${OUT_DIR}/opamp/v1/anyvalue_pb2.py"
