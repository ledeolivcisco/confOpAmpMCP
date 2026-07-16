import pytest

from opampserver.storage.repository import Repository


@pytest.fixture
async def repo(tmp_path):
    r = Repository(str(tmp_path / "test.sqlite3"))
    await r.connect()
    yield r
    await r.close()


@pytest.fixture
def templates_path(tmp_path):
    path = tmp_path / "templates.yaml"
    path.write_text(
        """
default:
  files:
    "config.yaml":
      content_type: "text/yaml"
      body: |
        receivers:
          otlp: {}
        service:
          pipelines: {}

groups:
  - match:
      service.name: "special-agent"
    files:
      "config.yaml":
        content_type: "text/yaml"
        body: |
          receivers:
            otlp:
              protocols:
                grpc: {}
"""
    )
    return str(path)
