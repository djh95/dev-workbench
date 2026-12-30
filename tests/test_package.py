"""确认 F1 分层空包可以导入。"""

from __future__ import annotations

import dev_workbench
import dev_workbench.app
import dev_workbench.cli
import dev_workbench.domain
import dev_workbench.infra
import dev_workbench.pages
import dev_workbench.services


def test_layer_packages_import() -> None:
    assert dev_workbench.__doc__
    assert dev_workbench.app.__doc__
    assert dev_workbench.pages.__doc__
    assert dev_workbench.cli.__doc__
    assert dev_workbench.services.__doc__
    assert dev_workbench.domain.__doc__
    assert dev_workbench.infra.__doc__
