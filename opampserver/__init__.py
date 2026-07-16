import os
import sys

# The generated protobuf modules (opampserver/proto/opamp/v1/*_pb2.py) use absolute
# imports like `from opamp.v1 import anyvalue_pb2` because protoc has no notion of our
# package layout. Put opampserver/proto on sys.path so those imports resolve, and
# elsewhere in this codebase import them as `from opamp.v1 import opamp_pb2`.
_PROTO_DIR = os.path.join(os.path.dirname(__file__), "proto")
if _PROTO_DIR not in sys.path:
    sys.path.insert(0, _PROTO_DIR)
