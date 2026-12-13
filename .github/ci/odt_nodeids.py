"""Record exact pytest IDs without parsing terminal output or JUnit names."""
import json
from pathlib import Path

import pytest


def pytest_addoption(parser):
    parser.addoption('--odt-nodeids', type=Path, required=False)


def pytest_configure(config):
    path = config.getoption('--odt-nodeids')
    if path is not None and not hasattr(config, 'workerinput'):
        config.pluginmanager.register(Nodeids(path))


class Nodeids:
    def __init__(self, path):
        self.path = path
        self.workers = {}

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        self.workers[node.gateway.id] = list(ids)

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_logreport(self, report):
        if report.when == 'teardown':
            report.user_properties = [
                (key, value) for key, value in report.user_properties
                if key != 'odt_nodeid'
            ] + [('odt_nodeid', report.nodeid)]

    def pytest_sessionfinish(self, session):
        ids = [item.nodeid for item in session.items]
        if self.workers:
            ids = next(iter(self.workers.values()))
        out = {'ids': ids, 'workers': self.workers}
        self.path.write_text(json.dumps(out, ensure_ascii=False) + '\n', encoding='utf-8')
